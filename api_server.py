import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sqlite3
import threading
import time
import uuid
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal

import requests
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from langchain.agents import create_agent
from langchain.tools import tool
from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field, field_validator

import search_agent_project as base_agent

logger = logging.getLogger("rolebridge.api")

MAX_JOBS_PER_BUCKET = 90
GLOBAL_SEARCH_CACHE_TTL_SECONDS = 1800
JSEARCH_RESULTS_PER_CALL = 10
MAX_CACHE_ROWS = 400
MAX_EXPANSION_STAGE = 2
BURST_WINDOW_SECONDS = 10.0
BURST_READ_LIMIT = 25
BURST_WRITE_LIMIT = 5
MAX_BURST_TRACKED_CLIENTS = 2000
MAX_IN_MEMORY_SESSIONS = 500
SESSION_TTL_SECONDS = 3600
LLM_RETRY_BACKOFF_SECONDS = 1.5
LLM_FALLBACK_MODEL = (os.getenv("LLM_FALLBACK_MODEL") or "").strip() or None


def _parse_positive_int_env(name: str, default: int) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        parsed = int(raw)
        return parsed if parsed > 0 else default
    except ValueError:
        return default


DAILY_SEARCH_LIMIT = _parse_positive_int_env("DAILY_SEARCH_LIMIT", 5)
DAILY_REFINE_LIMIT = _parse_positive_int_env("DAILY_REFINE_LIMIT", 15)
TRUST_PROXY = (os.getenv("TRUST_PROXY", "false").strip().lower() == "true")
OWNER_PASSKEY = (os.getenv("OWNER_PASSKEY") or "").strip()
COOKIE_SECURE = (os.getenv("COOKIE_SECURE", "false").strip().lower() == "true")
OWNER_SESSION_DAYS = _parse_positive_int_env("OWNER_SESSION_DAYS", 30)
OWNER_COOKIE_NAME = "rb_owner_session"
UNLOCK_MAX_FAILURES = 5
UNLOCK_LOCK_MINUTES = 15
FRONTEND_ORIGIN = (os.getenv("FRONTEND_ORIGIN") or "").strip()
ALLOWED_ORIGINS = [
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    *(
        [FRONTEND_ORIGIN]
        if FRONTEND_ORIGIN
        and FRONTEND_ORIGIN != "*"
        and FRONTEND_ORIGIN not in {"http://127.0.0.1:5173", "http://localhost:5173"}
        else []
    ),
]
QUOTA_DB_PATH = Path(
    (os.getenv("QUOTA_DB_PATH") or "").strip()
    or str(Path(__file__).resolve().parent / "usage_quota.db")
)

JobTypeLiteral = Literal["FULLTIME", "CONTRACTOR", "PARTTIME", "INTERN"]
DatePostedLiteral = Literal["today", "3days", "week", "month", "all"]
LocationModeLiteral = Literal["dual", "remote_only"]


class ApiError(Exception):
    """Structured error mapped to non-200 HTTP responses without leaking internals."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        quota: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.quota = quota
        self.headers = headers


@dataclass
class SessionState:
    """Isolated per-session runtime state for call budget, caching, and captured results."""

    session_id: str
    turn_call_count: int = 0
    query_cache: dict[tuple, list[dict[str, str]]] = field(default_factory=dict)
    seen_links: set[str] = field(default_factory=set)
    raw_pakistan_jobs: list[dict[str, str]] = field(default_factory=list)
    raw_remote_jobs: list[dict[str, str]] = field(default_factory=list)
    pakistan_jobs: list[dict[str, str]] = field(default_factory=list)
    remote_jobs: list[dict[str, str]] = field(default_factory=list)
    last_date_posted: str = "week"
    last_query: str = ""
    last_city: str = ""
    last_job_types: list[JobTypeLiteral] = field(default_factory=list)
    last_location_mode: LocationModeLiteral = "dual"
    effective_pk_date: DatePostedLiteral = "week"
    effective_remote_date: DatePostedLiteral = "week"
    expansion_stage: int = 0
    last_upstream_error: tuple[int, str, str] | None = None
    last_accessed: float = field(default_factory=time.monotonic)
    lock: threading.Lock = field(default_factory=threading.Lock)
    data_lock: threading.Lock = field(default_factory=threading.Lock)


_sessions_lock = threading.Lock()
_sessions: dict[str, SessionState] = {}
_quota_db_lock = threading.Lock()
_initialized_db_paths: set[str] = set()
_burst_lock = threading.Lock()
_burst_buckets: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()
_jsearch_circuit_lock = threading.Lock()
_server_jsearch_calls: deque[float] = deque()
_SERVER_JSEARCH_10MIN_LIMIT = _parse_positive_int_env("SERVER_JSEARCH_10MIN_LIMIT", 60)


def check_burst_limit(client_key: str, bucket: Literal["read", "write"] = "read") -> None:
    """Reject rapid flood loops in RAM before opening SQLite or calling external APIs."""
    now = time.monotonic()
    cutoff = now - BURST_WINDOW_SECONDS
    limit = BURST_READ_LIMIT if bucket == "read" else BURST_WRITE_LIMIT
    key = (client_key, bucket)

    with _burst_lock:
        dq = _burst_buckets.get(key)
        if dq is None:
            dq = deque()
            _burst_buckets[key] = dq
        else:
            _burst_buckets.move_to_end(key)

        while dq and dq[0] <= cutoff:
            dq.popleft()

        if len(dq) >= limit:
            retry_after = max(1, int(BURST_WINDOW_SECONDS - (now - dq[0])) + 1)
            raise ApiError(
                429,
                "BURST_RATE_LIMITED",
                "Too many rapid requests. Please slow down and try again in a few seconds.",
                headers={"Retry-After": str(retry_after)},
            )

        dq.append(now)
        while len(_burst_buckets) > MAX_BURST_TRACKED_CLIENTS:
            _burst_buckets.popitem(last=False)


def _check_and_record_jsearch_circuit() -> bool:
    """Enforce a server-wide 10-minute JSearch external call ceiling."""
    now = time.monotonic()
    cutoff = now - 600.0
    with _jsearch_circuit_lock:
        while _server_jsearch_calls and _server_jsearch_calls[0] <= cutoff:
            _server_jsearch_calls.popleft()
        if len(_server_jsearch_calls) >= _SERVER_JSEARCH_10MIN_LIMIT:
            return False
        _server_jsearch_calls.append(now)
        return True


def _connect_quota_db(db_path: Path = QUOTA_DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.execute("PRAGMA busy_timeout = 15000")
    return conn


def _init_quota_db(db_path: Path = QUOTA_DB_PATH) -> None:
    resolved = str(db_path.resolve())
    if resolved in _initialized_db_paths and db_path.exists():
        return
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with _connect_quota_db(db_path) as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS daily_usage (
                client_key TEXT NOT NULL,
                usage_date TEXT NOT NULL,
                search_count INTEGER NOT NULL DEFAULT 0,
                refine_count INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (client_key, usage_date)
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS owner_sessions (
                token_hash TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                user_agent TEXT NOT NULL DEFAULT ''
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS unlock_attempts (
                client_key TEXT PRIMARY KEY,
                failed_count INTEGER NOT NULL DEFAULT 0,
                locked_until TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS search_cache (
                cache_key TEXT PRIMARY KEY,
                jobs_json TEXT NOT NULL,
                expires_at REAL NOT NULL
            )
            """
        )
        conn.commit()
    _initialized_db_paths.add(resolved)


def _serialize_cache_key(cache_key: tuple[Any, ...]) -> str:
    raw = json.dumps(cache_key, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _read_global_cache(cache_key: tuple[Any, ...]) -> list[dict[str, str]] | None:
    hashed = _serialize_cache_key(cache_key)
    now_ts = time.time()
    with _quota_db_lock:
        _init_quota_db(QUOTA_DB_PATH)
        with _connect_quota_db(QUOTA_DB_PATH) as conn:
            row = conn.execute(
                "SELECT jobs_json, expires_at FROM search_cache WHERE cache_key = ?",
                (hashed,),
            ).fetchone()
            if row is None:
                return None
            if float(row[1]) <= now_ts:
                conn.execute("DELETE FROM search_cache WHERE cache_key = ?", (hashed,))
                conn.commit()
                return None
    try:
        parsed = json.loads(row[0])
        return parsed if isinstance(parsed, list) else None
    except json.JSONDecodeError:
        return None


def _write_global_cache(
    cache_key: tuple[Any, ...],
    jobs: list[dict[str, str]],
) -> None:
    if not jobs:
        return
    hashed = _serialize_cache_key(cache_key)
    expires_at = time.time() + GLOBAL_SEARCH_CACHE_TTL_SECONDS
    payload = json.dumps(jobs, ensure_ascii=False)
    with _quota_db_lock:
        _init_quota_db(QUOTA_DB_PATH)
        with _connect_quota_db(QUOTA_DB_PATH) as conn:
            conn.execute(
                """
                INSERT INTO search_cache (cache_key, jobs_json, expires_at)
                VALUES (?, ?, ?)
                ON CONFLICT(cache_key)
                DO UPDATE SET jobs_json = excluded.jobs_json, expires_at = excluded.expires_at
                """,
                (hashed, payload, expires_at),
            )
            conn.execute("DELETE FROM search_cache WHERE expires_at <= ?", (time.time(),))
            conn.execute(
                """
                DELETE FROM search_cache
                WHERE cache_key IN (
                    SELECT cache_key FROM search_cache
                    ORDER BY expires_at DESC
                    LIMIT -1 OFFSET ?
                )
                """,
                (MAX_CACHE_ROWS,),
            )
            conn.commit()


_init_quota_db()


def _utc_day_window() -> tuple[str, str, int]:
    now_utc = datetime.now(timezone.utc)
    usage_date = now_utc.strftime("%Y-%m-%d")
    next_midnight = datetime(
        now_utc.year, now_utc.month, now_utc.day, tzinfo=timezone.utc
    ) + timedelta(days=1)
    resets_at = next_midnight.isoformat().replace("+00:00", "Z")
    retry_after = max(1, int((next_midnight - now_utc).total_seconds()))
    return usage_date, resets_at, retry_after


def _get_client_key(request: Request) -> str:
    if TRUST_PROXY:
        forwarded_for = (request.headers.get("X-Forwarded-For") or "").strip()
        if forwarded_for:
            first_ip = forwarded_for.split(",")[0].strip()
            if first_ip:
                return first_ip
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _read_usage_counts(client_key: str, usage_date: str) -> tuple[int, int]:
    with _quota_db_lock:
        _init_quota_db(QUOTA_DB_PATH)
        with _connect_quota_db(QUOTA_DB_PATH) as conn:
            row = conn.execute(
                """
                SELECT search_count, refine_count
                FROM daily_usage
                WHERE client_key = ? AND usage_date = ?
                """,
                (client_key, usage_date),
            ).fetchone()
    if row is None:
        return 0, 0
    return int(row[0]), int(row[1])


def _increment_usage_count(
    client_key: str,
    usage_date: str,
    column: Literal["search_count", "refine_count"],
) -> tuple[int, int]:
    stmt = (
        """
        INSERT INTO daily_usage (client_key, usage_date, search_count)
        VALUES (?, ?, 1)
        ON CONFLICT(client_key, usage_date)
        DO UPDATE SET search_count = search_count + 1
        """
        if column == "search_count"
        else """
        INSERT INTO daily_usage (client_key, usage_date, refine_count)
        VALUES (?, ?, 1)
        ON CONFLICT(client_key, usage_date)
        DO UPDATE SET refine_count = refine_count + 1
        """
    )
    with _quota_db_lock:
        _init_quota_db(QUOTA_DB_PATH)
        with _connect_quota_db(QUOTA_DB_PATH) as conn:
            conn.execute(stmt, (client_key, usage_date))
            row = conn.execute(
                """
                SELECT search_count, refine_count
                FROM daily_usage
                WHERE client_key = ? AND usage_date = ?
                """,
                (client_key, usage_date),
            ).fetchone()
            conn.commit()
    if row is None:
        return 0, 0
    return int(row[0]), int(row[1])


def _build_quota_payload(limit: int, used: int, resets_at: str) -> dict[str, Any]:
    return {
        "unlimited": False,
        "limit": limit,
        "used": used,
        "remaining": max(0, limit - used),
        "resets_at": resets_at,
    }


def _owner_quota_payload() -> dict[str, Any]:
    return {
        "unlimited": True,
        "limit": None,
        "used": 0,
        "remaining": None,
        "resets_at": None,
    }


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _parse_iso_utc(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except ValueError:
        return None


def is_valid_owner(request: Request) -> bool:
    raw_token = (request.cookies.get(OWNER_COOKIE_NAME) or "").strip()
    if not raw_token:
        return False
    token_hash = _hash_token(raw_token)
    now_utc = datetime.now(timezone.utc)

    with _quota_db_lock:
        _init_quota_db(QUOTA_DB_PATH)
        with _connect_quota_db(QUOTA_DB_PATH) as conn:
            row = conn.execute(
                "SELECT expires_at FROM owner_sessions WHERE token_hash = ?",
                (token_hash,),
            ).fetchone()
            if row is None:
                return False
            expires_dt = _parse_iso_utc(row[0])
            if expires_dt is None or expires_dt <= now_utc:
                conn.execute(
                    "DELETE FROM owner_sessions WHERE token_hash = ?",
                    (token_hash,),
                )
                conn.commit()
                return False
    return True


def _rate_limit_headers(limit: int, remaining: int, retry_after: int | None = None) -> dict[str, str]:
    headers = {
        "X-RateLimit-Limit": str(limit),
        "X-RateLimit-Remaining": str(max(0, remaining)),
    }
    if retry_after is not None:
        headers["Retry-After"] = str(max(1, retry_after))
    return headers


def _prune_sessions_locked(now: float) -> None:
    """Evict expired sessions and cap total in-memory sessions (must hold _sessions_lock)."""
    expired_ids = [
        sid
        for sid, state in _sessions.items()
        if (now - state.last_accessed) > SESSION_TTL_SECONDS
    ]
    for sid in expired_ids:
        del _sessions[sid]

    if len(_sessions) >= MAX_IN_MEMORY_SESSIONS:
        overflow = len(_sessions) - MAX_IN_MEMORY_SESSIONS + 1
        oldest = sorted(_sessions.items(), key=lambda item: item[1].last_accessed)
        for sid, _ in oldest[:overflow]:
            del _sessions[sid]


def _get_or_create_session(session_id: str | None) -> SessionState:
    sid = (session_id or "").strip() or str(uuid.uuid4())
    now = time.monotonic()
    with _sessions_lock:
        if sid in _sessions:
            session = _sessions[sid]
            if (now - session.last_accessed) > SESSION_TTL_SECONDS:
                del _sessions[sid]
            else:
                session.last_accessed = now
                return session
        _prune_sessions_locked(now)
        session = SessionState(session_id=sid, last_accessed=now)
        _sessions[sid] = session
        return session


def _get_existing_session(session_id: str) -> SessionState:
    sid = session_id.strip()
    if not sid:
        raise ApiError(400, "INVALID_SESSION_ID", "session_id must not be empty.")
    now = time.monotonic()
    with _sessions_lock:
        session = _sessions.get(sid)
        if session is not None and (now - session.last_accessed) > SESSION_TTL_SECONDS:
            del _sessions[sid]
            session = None
        elif session is not None:
            session.last_accessed = now
    if session is None:
        raise ApiError(404, "SESSION_NOT_FOUND", "Search session not found or expired.")
    return session


def _dedup_key(job: dict[str, str]) -> str | tuple[str, str, str]:
    link = job.get("apply_link", "")
    if link and link != "Not specified":
        return link
    return (
        job.get("job_title", ""),
        job.get("company_name", ""),
        job.get("location", ""),
    )


def _append_unique_jobs(
    target: list[dict[str, str]],
    incoming: list[dict[str, str]],
    cap: int = MAX_JOBS_PER_BUCKET,
) -> None:
    existing_keys = {_dedup_key(job) for job in target}
    for job in incoming:
        if len(target) >= cap:
            break
        key = _dedup_key(job)
        if key in existing_keys:
            continue
        existing_keys.add(key)
        target.append(job)


def _clean_jsearch_payload(
    raw_jobs: list[dict],
    seen_links: set[str],
) -> list[dict[str, str]]:
    cleaned: list[dict[str, str]] = []
    for job in raw_jobs:
        raw_link = (job.get("job_apply_link") or "").strip()
        apply_link = (
            raw_link if raw_link.startswith(("http://", "https://")) else "Not specified"
        )

        if apply_link != "Not specified" and apply_link in seen_links:
            continue
        if apply_link != "Not specified":
            seen_links.add(apply_link)

        city = job.get("job_city") or ""
        state = job.get("job_state") or ""
        job_country = job.get("job_country") or ""
        location_parts = [p for p in (city, state, job_country) if p]
        location = (
            ", ".join(location_parts)
            if location_parts
            else (job.get("job_location") or "Not specified")
        )

        is_remote = job.get("job_is_remote")
        work_mode = (
            "Remote"
            if is_remote is True
            else "On-site / Hybrid"
            if is_remote is False
            else "Not specified"
        )

        emp_types = job.get("job_employment_types")
        job_type = (
            job.get("job_employment_type")
            or (", ".join(emp_types) if isinstance(emp_types, list) and emp_types else None)
            or "Not specified"
        )

        cleaned.append(
            {
                "job_title": job.get("job_title") or "Not specified",
                "company_name": job.get("employer_name") or "Not specified",
                "location": location,
                "work_mode": work_mode,
                "job_type": job_type,
                "salary": base_agent._format_salary(job),
                "posted_time": (
                    job.get("job_posted_at")
                    or job.get("job_posted_at_datetime_utc")
                    or "Not specified"
                ),
                "source": job.get("job_publisher") or "Not specified",
                "apply_link": apply_link,
            }
        )
    return cleaned


def _fetch_jsearch_for_session(
    session: SessionState,
    *,
    query: str,
    country: str | None = None,
    remote_only: bool = False,
    employment_type: JobTypeLiteral | None = None,
    date_posted: DatePostedLiteral = "week",
    num_results: int = JSEARCH_RESULTS_PER_CALL,
    page: int = 1,
) -> tuple[list[dict[str, str]], bool]:
    """
    Execute one JSearch query using session-isolated cache, global cache, budget, and deduplication.
    Returns (cleaned_jobs, made_successful_external_call).
    """
    if session.turn_call_count >= base_agent.MAX_CALLS_PER_TURN:
        return [], False

    clamped_results = max(1, min(num_results, base_agent.MAX_NUM_RESULTS))
    num_pages = max(1, min(3, (clamped_results + 9) // 10))
    clamped_page = max(1, min(page, 5))
    search_query = query.strip()

    if remote_only and "remote" not in search_query.lower():
        search_query = f"{search_query} remote"

    norm_country = country.lower().strip() if country else None
    if norm_country in {"none", "null", "n/a", ""}:
        norm_country = None
    elif norm_country in {"worldwide", "global", "anywhere"}:
        norm_country = "all"

    cache_key = (
        search_query.lower(),
        norm_country,
        remote_only,
        employment_type,
        date_posted,
        clamped_results,
        clamped_page,
    )
    is_pakistan_bucket = norm_country == "pk" and not remote_only

    with session.data_lock:
        if session.turn_call_count >= base_agent.MAX_CALLS_PER_TURN:
            return [], False
        if cache_key in session.query_cache:
            cached_jobs = session.query_cache[cache_key]
            if is_pakistan_bucket:
                _append_unique_jobs(session.raw_pakistan_jobs, cached_jobs)
                _append_unique_jobs(session.pakistan_jobs, cached_jobs)
            else:
                _append_unique_jobs(session.raw_remote_jobs, cached_jobs)
                _append_unique_jobs(session.remote_jobs, cached_jobs)
            return cached_jobs, False

    shared_cached = _read_global_cache(cache_key)
    if shared_cached is not None:
        with session.data_lock:
            session.query_cache[cache_key] = shared_cached
            if is_pakistan_bucket:
                _append_unique_jobs(session.raw_pakistan_jobs, shared_cached)
                _append_unique_jobs(session.pakistan_jobs, shared_cached)
            else:
                _append_unique_jobs(session.raw_remote_jobs, shared_cached)
                _append_unique_jobs(session.remote_jobs, shared_cached)
        return shared_cached, False

    with session.data_lock:
        if session.turn_call_count >= base_agent.MAX_CALLS_PER_TURN:
            return [], False
        session.turn_call_count += 1

    if not _check_and_record_jsearch_circuit():
        with session.data_lock:
            session.last_upstream_error = (
                429,
                "SERVER_BUDGET_REACHED",
                "High server demand right now. Please retry in a couple of minutes.",
            )
        return [], False

    headers = {"X-Api-Key": base_agent.JSEARCH_API_KEY}
    params: dict[str, str] = {
        "query": search_query,
        "date_posted": date_posted,
        "page": str(clamped_page),
        "num_pages": str(num_pages),
        "language": "en",
    }
    if norm_country:
        params["country"] = norm_country
    if remote_only:
        params["work_from_home"] = "true"
    if employment_type:
        params["employment_types"] = employment_type

    try:
        response = base_agent._request_with_retry(
            base_agent.JSEARCH_URL, headers=headers, params=params
        )
    except requests.Timeout:
        logger.warning(
            "Upstream error source=jsearch status=504 summary=Request timed out after retries"
        )
        with session.data_lock:
            session.last_upstream_error = (
                503,
                "UPSTREAM_ERROR",
                "Job search provider timed out. Please retry in a moment.",
            )
        return [], False
    except requests.RequestException as exc:
        logger.warning(
            "Upstream error source=jsearch status=502 summary=%s",
            type(exc).__name__,
        )
        with session.data_lock:
            session.last_upstream_error = (
                502,
                "UPSTREAM_ERROR",
                "Unable to reach the job search provider. Please retry shortly.",
            )
        return [], False

    if not response.ok:
        status_code = response.status_code
        logger.warning(
            "Upstream error source=jsearch status=%s summary=Non-OK HTTP response",
            status_code,
        )
        with session.data_lock:
            if status_code == 429:
                session.last_upstream_error = (
                    429,
                    "JSEARCH_RATE_LIMITED",
                    "Job search provider rate limit or quota reached. Please wait 1–2 minutes and retry.",
                )
            elif status_code >= 500:
                session.last_upstream_error = (
                    502,
                    "UPSTREAM_ERROR",
                    f"Job search provider error (HTTP {status_code}). Please retry shortly.",
                )
            else:
                session.last_upstream_error = (
                    502,
                    "UPSTREAM_ERROR",
                    f"Job search provider rejected the request (HTTP {status_code}).",
                )
        return [], False

    payload = response.json()
    raw_jobs = payload.get("data", [])[:clamped_results]
    cleaned_jobs = _clean_jsearch_payload(raw_jobs, set())
    _write_global_cache(cache_key, cleaned_jobs)
    with session.data_lock:
        for j in cleaned_jobs:
            lnk = j.get("apply_link", "")
            if lnk and lnk != "Not specified":
                session.seen_links.add(lnk)
        session.query_cache[cache_key] = cleaned_jobs

        if is_pakistan_bucket:
            _append_unique_jobs(session.raw_pakistan_jobs, cleaned_jobs)
            _append_unique_jobs(session.pakistan_jobs, cleaned_jobs)
        else:
            _append_unique_jobs(session.raw_remote_jobs, cleaned_jobs)
            _append_unique_jobs(session.remote_jobs, cleaned_jobs)

    return cleaned_jobs, True


REMOTE_EXPANSION_COUNTRIES: tuple[str, ...] = ("us", "gb", "ca", "de", "ae", "au")


def execute_session_search(
    session: SessionState,
    *,
    query: str,
    city: str | None = None,
    date_posted: DatePostedLiteral = "week",
    job_types: list[JobTypeLiteral] | None = None,
    location_mode: LocationModeLiteral = "dual",
) -> bool:
    """
    Fast first-chunk search (10 jobs PK + 10 jobs Remote) so initial results load in ~3-6s.
    Deeper pages/regions load on demand via `execute_session_load_more`.
    Returns True if any external JSearch call was executed.
    """
    with session.data_lock:
        session.turn_call_count = 0
        session.last_upstream_error = None
        session.raw_pakistan_jobs = []
        session.raw_remote_jobs = []
        session.pakistan_jobs = []
        session.remote_jobs = []
        session.last_date_posted = date_posted
        session.last_query = query
        session.last_city = (city or "").strip()
        session.last_job_types = list(job_types or [])
        session.last_location_mode = location_mode
        session.effective_pk_date = date_posted
        session.effective_remote_date = date_posted
        session.expansion_stage = 0

    pk_query = f"{query} {session.last_city}".strip() if session.last_city else query
    emp_type: JobTypeLiteral | None = (
        session.last_job_types[0] if len(session.last_job_types) == 1 else None
    )
    made_external_call = False

    def _run(q: str, c: str | None, remote: bool, dp: DatePostedLiteral, pg: int = 1) -> bool:
        nonlocal made_external_call
        with session.data_lock:
            if session.last_upstream_error or session.turn_call_count >= base_agent.MAX_CALLS_PER_TURN:
                return False
        _, called = _fetch_jsearch_for_session(
            session,
            query=q,
            country=c,
            remote_only=remote,
            employment_type=emp_type,
            date_posted=dp,
            num_results=JSEARCH_RESULTS_PER_CALL,
            page=pg,
        )
        if called:
            made_external_call = True
        return session.last_upstream_error is None

    if location_mode == "dual":
        if _run(pk_query, "pk", False, date_posted, 1):
            if date_posted == "today" and len(session.pakistan_jobs) == 0:
                session.effective_pk_date = "week"
                _run(pk_query, "pk", False, "week", 1)
            elif date_posted in {"today", "week"} and len(session.pakistan_jobs) < 3:
                session.effective_pk_date = "month"
                _run(pk_query, "pk", False, "month", 1)

    if not session.last_upstream_error and _run(query, "all", True, date_posted, 1):
        if date_posted == "today" and len(session.remote_jobs) < 3:
            session.effective_remote_date = "week"
            _run(query, "all", True, "week", 1)
        elif date_posted in {"today", "week"} and len(session.remote_jobs) < 5:
            session.effective_remote_date = "month"
            _run(query, "all", True, "month", 1)

    return made_external_call


def execute_session_load_more(session: SessionState) -> bool:
    """
    Fetch the next small chunk (page 2/3 or additional remote region) on demand when scrolling/expanding.
    Returns True if at least one external JSearch call was executed.
    """
    if not session.last_query or session.expansion_stage >= MAX_EXPANSION_STAGE:
        return False

    session.last_upstream_error = None
    query = session.last_query
    pk_query = f"{query} {session.last_city}".strip() if session.last_city else query
    emp_type: JobTypeLiteral | None = (
        session.last_job_types[0] if len(session.last_job_types) == 1 else None
    )
    made_external_call = False

    def _run(q: str, c: str | None, remote: bool, dp: DatePostedLiteral, pg: int) -> None:
        nonlocal made_external_call
        if session.last_upstream_error or session.turn_call_count >= base_agent.MAX_CALLS_PER_TURN:
            return
        _, called = _fetch_jsearch_for_session(
            session,
            query=q,
            country=c,
            remote_only=remote,
            employment_type=emp_type,
            date_posted=dp,
            num_results=JSEARCH_RESULTS_PER_CALL,
            page=pg,
        )
        if called:
            made_external_call = True

    next_stage = session.expansion_stage + 1
    if next_stage == 1:
        if session.last_location_mode == "dual":
            _run(pk_query, "pk", False, session.effective_pk_date, 2)
        _run(query, "all", True, session.effective_remote_date, 2)
        if len(session.remote_jobs) < 20:
            _run(query, "us", True, session.effective_remote_date, 1)
    elif next_stage == 2:
        if session.last_location_mode == "dual":
            _run(pk_query, "pk", False, session.effective_pk_date, 3)
        _run(query, "gb", True, session.effective_remote_date, 1)
        if len(session.remote_jobs) < 30:
            _run(query, "ca", True, session.effective_remote_date, 1)

    if not session.last_upstream_error:
        session.expansion_stage = next_stage
    return made_external_call


def _filter_job_list(
    jobs: list[dict[str, str]],
    *,
    city: str | None = None,
    exclude_job_types: list[str] | None = None,
    include_job_types: list[str] | None = None,
    keyword: str | None = None,
    salary_only: bool = False,
    work_mode: Literal["all", "remote", "onsite"] = "all",
) -> list[dict[str, str]]:
    city_lower = (city or "").strip().lower()
    keyword_lower = (keyword or "").strip().lower()
    excludes = [item.strip().upper() for item in (exclude_job_types or []) if item.strip()]
    includes = [item.strip().upper() for item in (include_job_types or []) if item.strip()]

    filtered: list[dict[str, str]] = []
    for job in jobs:
        if city_lower and city_lower not in job.get("location", "").lower():
            continue

        job_type_upper = job.get("job_type", "").upper()
        if excludes and any(ex in job_type_upper for ex in excludes):
            continue
        if includes and not any(inc in job_type_upper for inc in includes):
            continue

        if salary_only:
            salary_val = job.get("salary", "").strip().lower()
            if not salary_val or salary_val == "not specified":
                continue

        mode_lower = job.get("work_mode", "").lower()
        if work_mode == "remote" and "remote" not in mode_lower:
            continue
        if work_mode == "onsite" and "remote" in mode_lower:
            continue

        if keyword_lower:
            haystack = " ".join(
                [
                    job.get("job_title", ""),
                    job.get("company_name", ""),
                    job.get("location", ""),
                    job.get("work_mode", ""),
                    job.get("job_type", ""),
                    job.get("salary", ""),
                    job.get("source", ""),
                ]
            ).lower()
            if keyword_lower not in haystack:
                continue

        filtered.append(job)
    return filtered


def _make_filter_tool(session: SessionState):
    @tool
    def filter_current_jobs(
        city: str | None = None,
        exclude_job_types: list[str] | None = None,
        include_job_types: list[str] | None = None,
        keyword: str | None = None,
        salary_only: bool = False,
        work_mode: Literal["all", "remote", "onsite"] = "all",
        scope: Literal["both", "pakistan", "remote"] = "both",
    ) -> str:
        """
        Read-only in-session filter for jobs already collected in the active session.
        Does NOT make external API calls.

        Args:
            city: Optional city filter (e.g., 'lahore', 'karachi', 'islamabad').
            exclude_job_types: Optional list of job types to exclude (e.g., ['INTERN', 'CONTRACTOR']).
            include_job_types: Optional list of job types to require (e.g., ['FULLTIME']).
            keyword: Optional keyword/stack filter (e.g., 'fastapi', 'senior', 'django').
            salary_only: True to keep only listings with a disclosed salary.
            work_mode: 'all', 'remote', or 'onsite'.
            scope: Which list to filter ('both', 'pakistan', or 'remote').
        """
        if scope in {"both", "pakistan"}:
            session.pakistan_jobs = _filter_job_list(
                session.pakistan_jobs,
                city=city,
                exclude_job_types=exclude_job_types,
                include_job_types=include_job_types,
                keyword=keyword,
                salary_only=salary_only,
                work_mode=work_mode,
            )
        if scope in {"both", "remote"}:
            session.remote_jobs = _filter_job_list(
                session.remote_jobs,
                city=city,
                exclude_job_types=exclude_job_types,
                include_job_types=include_job_types,
                keyword=keyword,
                salary_only=salary_only,
                work_mode=work_mode,
            )
        return json.dumps(
            {
                "pakistan_count": len(session.pakistan_jobs),
                "remote_count": len(session.remote_jobs),
            }
        )

    return filter_current_jobs


API_REFINE_SYSTEM_PROMPT = """
You are an in-session job filter assistant.
Use `filter_current_jobs` to apply the user's follow-up refinement to the current session's already-fetched jobs.
Important rules:
- When filtering Pakistan cities (e.g., Lahore, Karachi, Islamabad), NEVER pass `work_mode="remote"` alongside `city`, and use `scope="pakistan"` unless user also asked to wipe remote jobs (`"Lahore only"`).
- If user wants BOTH remote jobs AND a specific city (`"remote or Lahore"`), call `filter_current_jobs(city="Lahore", scope="pakistan")` so `remote_jobs` stays intact!
- Do NOT invent external searches or rewrite job lists. Call `filter_current_jobs` once and respond with a single brief confirmation sentence.
"""


KNOWN_PK_CITIES: tuple[str, ...] = (
    "lahore",
    "karachi",
    "islamabad",
    "rawalpindi",
    "faisalabad",
    "multan",
    "peshawar",
    "quetta",
    "sialkot",
    "gujranwala",
    "hyderabad",
    "abbottabad",
    "bahawalpur",
)
CITY_SYNONYMS: dict[str, str] = {
    "lhr": "lahore",
    "khi": "karachi",
    "isb": "islamabad",
    "rwp": "rawalpindi",
    "fsd": "faisalabad",
}


def _try_deterministic_refine(session: SessionState, instruction: str) -> bool:
    """
    Apply unambiguous local filter instructions (cities, remote/PK scope, job types, salary)
    without burning OpenRouter calls or breaking OR-style remote+city queries.
    Returns True if handled completely, False if LLM fallback is needed.
    """
    text = re.sub(r"[^a-z0-9\s-]", " ", instruction.lower()).strip()
    tokens = text.split()
    if not tokens:
        return False

    exclude_types: list[str] = []
    include_types: list[str] = []
    matched_cities: list[str] = []
    salary_only = False
    wants_remote = False
    wants_pakistan = False
    is_negated = False

    recognized_indices: set[int] = set()
    negators = {"no", "without", "exclude", "excluding", "remove", "hide", "skip", "not"}
    fillers = {
        "keep", "only", "just", "filter", "to", "and", "or", "in", "from", "show",
        "me", "jobs", "roles", "listings", "positions", "all", "are", "with", "on",
    }

    type_map = {
        "intern": "INTERN",
        "interns": "INTERN",
        "internship": "INTERN",
        "internships": "INTERN",
        "contract": "CONTRACTOR",
        "contracts": "CONTRACTOR",
        "contractor": "CONTRACTOR",
        "contractors": "CONTRACTOR",
        "freelance": "CONTRACTOR",
        "part-time": "PARTTIME",
        "parttime": "PARTTIME",
        "full-time": "FULLTIME",
        "fulltime": "FULLTIME",
    }

    for idx, tok in enumerate(tokens):
        if tok in negators:
            is_negated = True
            recognized_indices.add(idx)
            continue
        if tok in fillers:
            recognized_indices.add(idx)
            continue
        if tok in KNOWN_PK_CITIES:
            matched_cities.append(tok)
            is_negated = False
            recognized_indices.add(idx)
            continue
        if tok in CITY_SYNONYMS:
            matched_cities.append(CITY_SYNONYMS[tok])
            is_negated = False
            recognized_indices.add(idx)
            continue
        if tok in type_map:
            code = type_map[tok]
            if is_negated:
                exclude_types.append(code)
            else:
                include_types.append(code)
            recognized_indices.add(idx)
            continue
        if tok in {"salary", "salaries", "paid"}:
            salary_only = True
            is_negated = False
            recognized_indices.add(idx)
            continue
        if tok in {"remote", "wfh"}:
            wants_remote = True
            is_negated = False
            recognized_indices.add(idx)
            continue
        if tok in {"pakistan", "pk", "onsite", "on-site", "hybrid", "physical"}:
            wants_pakistan = True
            is_negated = False
            recognized_indices.add(idx)
            continue

    if len(recognized_indices) != len(tokens):
        return False

    has_action = bool(
        exclude_types or include_types or matched_cities or salary_only or wants_remote or wants_pakistan
    )
    if not has_action:
        return False

    def _filter_cities(jobs: list[dict[str, str]]) -> list[dict[str, str]]:
        if not matched_cities:
            return jobs
        return [
            j for j in jobs if any(c in j.get("location", "").lower() for c in matched_cities)
        ]

    pk_filtered = _filter_job_list(
        session.pakistan_jobs,
        exclude_job_types=exclude_types,
        include_job_types=include_types,
        salary_only=salary_only,
    )
    rm_filtered = _filter_job_list(
        session.remote_jobs,
        exclude_job_types=exclude_types,
        include_job_types=include_types,
        salary_only=salary_only,
    )

    if matched_cities and wants_remote:
        # "remote or Lahore" -> keep matching Pakistan cities + all global remote jobs
        pk_filtered = _filter_cities(pk_filtered)
    elif matched_cities:
        pk_filtered = _filter_cities(pk_filtered)
        rm_filtered = []
    elif wants_remote and not wants_pakistan:
        pk_filtered = []
    elif wants_pakistan and not wants_remote:
        rm_filtered = []

    session.pakistan_jobs = pk_filtered
    session.remote_jobs = rm_filtered
    return True


def _extract_status_code(exc: Exception) -> int | None:
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        return status
    response = getattr(exc, "response", None)
    resp_status = getattr(response, "status_code", None)
    if isinstance(resp_status, int):
        return resp_status
    return None


def _is_openrouter_rate_limit(exc: Exception) -> bool:
    status = _extract_status_code(exc)
    if status == 429:
        return True
    name = type(exc).__name__.lower()
    return "ratelimit" in name or "429" in str(exc)


def _map_openrouter_exception(exc: Exception) -> ApiError:
    if isinstance(exc, ApiError):
        return exc
    status = _extract_status_code(exc)
    name = type(exc).__name__

    if _is_openrouter_rate_limit(exc):
        logger.warning(
            "Upstream error source=openrouter status=429 summary=%s",
            name,
        )
        return ApiError(
            429,
            "LLM_RATE_LIMITED",
            "Refinement model rate limit reached. Try again shortly or use the sidebar filters.",
        )

    if status in {401, 403} or "authentication" in name.lower():
        logger.warning(
            "Upstream error source=openrouter status=%s summary=%s",
            status or 502,
            name,
        )
        return ApiError(
            502,
            "UPSTREAM_ERROR",
            "Refinement model authentication failed.",
        )

    if "timeout" in name.lower() or "connection" in name.lower() or status == 503:
        logger.warning(
            "Upstream error source=openrouter status=%s summary=%s",
            status or 503,
            name,
        )
        return ApiError(
            503,
            "UPSTREAM_ERROR",
            "Refinement service temporarily unavailable. Please retry shortly.",
        )

    logger.warning(
        "Upstream error source=openrouter status=%s summary=%s",
        status or 502,
        name,
    )
    return ApiError(
        502,
        "UPSTREAM_ERROR",
        "Refinement service failed to process your instruction.",
    )


def _build_llm(model_name: str) -> ChatOpenAI:
    return ChatOpenAI(
        model=model_name,
        base_url="https://openrouter.ai/api/v1",
        api_key=base_agent.OPENROUTER_API_KEY,
        temperature=0,
    )


def _invoke_refine_with_retry(session: SessionState, instruction: str) -> None:
    if _try_deterministic_refine(session, instruction):
        return

    filter_tool = _make_filter_tool(session)
    primary_agent = create_agent(
        model=base_agent.llm,
        tools=[filter_tool],
        system_prompt=API_REFINE_SYSTEM_PROMPT,
    )
    messages = {
        "messages": [
            HumanMessage(
                content=f"Apply this refinement to the current jobs: {instruction}"
            )
        ]
    }

    try:
        primary_agent.invoke(messages, config={"recursion_limit": 10})
        return
    except Exception as exc:
        if not _is_openrouter_rate_limit(exc):
            raise _map_openrouter_exception(exc) from exc

        logger.warning(
            "Upstream error source=openrouter status=429 summary=Primary model rate-limited; attempting fallback/retry"
        )

    if LLM_FALLBACK_MODEL:
        fallback_agent = create_agent(
            model=_build_llm(LLM_FALLBACK_MODEL),
            tools=[filter_tool],
            system_prompt=API_REFINE_SYSTEM_PROMPT,
        )
        try:
            fallback_agent.invoke(messages, config={"recursion_limit": 10})
            return
        except Exception as fallback_exc:
            raise _map_openrouter_exception(fallback_exc) from fallback_exc

    time.sleep(LLM_RETRY_BACKOFF_SECONDS)
    try:
        primary_agent.invoke(messages, config={"recursion_limit": 10})
    except Exception as retry_exc:
        raise _map_openrouter_exception(retry_exc) from retry_exc


class SearchRequest(BaseModel):
    session_id: str | None = Field(default=None, max_length=120)
    query: str = Field(..., min_length=1, max_length=200)
    city: str | None = Field(default=None, max_length=100)
    date_posted: DatePostedLiteral = "week"
    job_types: list[JobTypeLiteral] = Field(default_factory=list, max_length=4)
    location_mode: LocationModeLiteral = "dual"

    @field_validator("query")
    @classmethod
    def validate_non_empty_query(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Role / Keywords cannot be empty.")
        return stripped


class RefineRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=120)
    instruction: str = Field(default="", max_length=500)
    reset_filters: bool = False


class ResetRequest(BaseModel):
    session_id: str | None = Field(default=None, max_length=120)


class UnlockRequest(BaseModel):
    passkey: str = Field(..., min_length=1, max_length=256)


app = FastAPI(title="RoleBridge API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)


@app.exception_handler(ApiError)
async def api_error_handler(_: Request, exc: ApiError) -> JSONResponse:
    content: dict[str, Any] = {"code": exc.code, "message": exc.message}
    if exc.quota is not None:
        content["quota"] = exc.quota
    return JSONResponse(
        status_code=exc.status_code,
        content=content,
        headers=exc.headers,
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    first_err = exc.errors()[0] if exc.errors() else {}
    msg = first_err.get("msg", "Invalid request parameters.")
    return JSONResponse(
        status_code=422,
        content={"code": "VALIDATION_ERROR", "message": msg},
    )


@app.exception_handler(HTTPException)
async def http_exception_handler(_: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"code": "HTTP_ERROR", "message": str(exc.detail)},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(_: Request, exc: Exception) -> JSONResponse:
    logger.error("Unhandled server error type=%s", type(exc).__name__)
    return JSONResponse(
        status_code=500,
        content={"code": "INTERNAL_ERROR", "message": "An unexpected server error occurred."},
    )


@app.get("/api/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/quota")
def quota_endpoint(request: Request) -> JSONResponse:
    client_key = _get_client_key(request)
    check_burst_limit(client_key, "read")

    if is_valid_owner(request):
        return JSONResponse(status_code=200, content=_owner_quota_payload())

    usage_date, resets_at, _ = _utc_day_window()
    search_used, _ = _read_usage_counts(client_key, usage_date)
    quota = _build_quota_payload(DAILY_SEARCH_LIMIT, search_used, resets_at)
    return JSONResponse(
        status_code=200,
        content=quota,
        headers=_rate_limit_headers(DAILY_SEARCH_LIMIT, quota["remaining"]),
    )


@app.post("/api/owner/unlock")
def owner_unlock_endpoint(payload: UnlockRequest, request: Request) -> JSONResponse:
    client_key = _get_client_key(request)
    check_burst_limit(client_key, "write")

    if not OWNER_PASSKEY:
        raise ApiError(
            503,
            "OWNER_UNLOCK_DISABLED",
            "Owner unlock is not configured on the server.",
        )

    client_key = _get_client_key(request)
    now_utc = datetime.now(timezone.utc)

    with _quota_db_lock:
        _init_quota_db(QUOTA_DB_PATH)
        with _connect_quota_db(QUOTA_DB_PATH) as conn:
            row = conn.execute(
                "SELECT failed_count, locked_until FROM unlock_attempts WHERE client_key = ?",
                (client_key,),
            ).fetchone()
            failed_count = int(row[0]) if row else 0
            locked_dt = _parse_iso_utc(row[1]) if row else None

            if failed_count >= UNLOCK_MAX_FAILURES and locked_dt and locked_dt > now_utc:
                retry_after = max(1, int((locked_dt - now_utc).total_seconds()))
                raise ApiError(
                    429,
                    "UNLOCK_RATE_LIMITED",
                    "Too many failed unlock attempts. Please try again later.",
                    headers={"Retry-After": str(retry_after)},
                )

            if locked_dt and locked_dt <= now_utc:
                failed_count = 0

            is_match = hmac.compare_digest(
                payload.passkey.encode("utf-8"),
                OWNER_PASSKEY.encode("utf-8"),
            )

            if not is_match:
                new_failed = failed_count + 1
                new_locked_until = (
                    (now_utc + timedelta(minutes=UNLOCK_LOCK_MINUTES))
                    .isoformat()
                    .replace("+00:00", "Z")
                    if new_failed >= UNLOCK_MAX_FAILURES
                    else None
                )
                conn.execute(
                    """
                    INSERT INTO unlock_attempts (client_key, failed_count, locked_until)
                    VALUES (?, ?, ?)
                    ON CONFLICT(client_key)
                    DO UPDATE SET failed_count = excluded.failed_count, locked_until = excluded.locked_until
                    """,
                    (client_key, new_failed, new_locked_until),
                )
                conn.commit()
                raise ApiError(401, "INVALID_PASSKEY", "Invalid passkey.")

            conn.execute(
                "DELETE FROM unlock_attempts WHERE client_key = ?",
                (client_key,),
            )
            raw_token = secrets.token_urlsafe(32)
            token_hash = _hash_token(raw_token)
            created_at = now_utc.isoformat().replace("+00:00", "Z")
            expires_at = (
                (now_utc + timedelta(days=OWNER_SESSION_DAYS))
                .isoformat()
                .replace("+00:00", "Z")
            )
            user_agent = (request.headers.get("user-agent") or "")[:300]
            conn.execute(
                """
                INSERT INTO owner_sessions (token_hash, created_at, expires_at, user_agent)
                VALUES (?, ?, ?, ?)
                """,
                (token_hash, created_at, expires_at, user_agent),
            )
            conn.commit()

    response = JSONResponse(status_code=200, content={"unlimited": True})
    response.set_cookie(
        key=OWNER_COOKIE_NAME,
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=COOKIE_SECURE,
        max_age=OWNER_SESSION_DAYS * 86400,
        path="/",
    )
    return response


@app.post("/api/owner/logout")
def owner_logout_endpoint(request: Request) -> JSONResponse:
    raw_token = (request.cookies.get(OWNER_COOKIE_NAME) or "").strip()
    if raw_token:
        token_hash = _hash_token(raw_token)
        with _quota_db_lock:
            _init_quota_db(QUOTA_DB_PATH)
            with _connect_quota_db(QUOTA_DB_PATH) as conn:
                conn.execute(
                    "DELETE FROM owner_sessions WHERE token_hash = ?",
                    (token_hash,),
                )
                conn.commit()

    response = JSONResponse(status_code=200, content={"unlimited": False})
    response.delete_cookie(
        key=OWNER_COOKIE_NAME,
        path="/",
        samesite="lax",
        secure=COOKIE_SECURE,
        httponly=True,
    )
    return response


@app.post("/api/search")
def search_endpoint(payload: SearchRequest, request: Request) -> JSONResponse:
    client_key = _get_client_key(request)
    check_burst_limit(client_key, "write")
    owner = is_valid_owner(request)
    usage_date, resets_at, retry_after = _utc_day_window()
    search_used = 0

    if not owner:
        search_used, _ = _read_usage_counts(client_key, usage_date)
        if search_used >= DAILY_SEARCH_LIMIT:
            quota_payload = _build_quota_payload(DAILY_SEARCH_LIMIT, search_used, resets_at)
            raise ApiError(
                429,
                "DAILY_QUOTA_EXCEEDED",
                f"Daily search limit reached ({search_used}/{DAILY_SEARCH_LIMIT} used). Your quota resets at 00:00 UTC.",
                quota=quota_payload,
                headers=_rate_limit_headers(DAILY_SEARCH_LIMIT, 0, retry_after),
            )

    session = _get_or_create_session(payload.session_id)

    with session.lock:
        city_part = payload.city.strip() if payload.city else ""
        made_external_call = execute_session_search(
            session,
            query=payload.query,
            city=city_part or None,
            date_posted=payload.date_posted,
            job_types=payload.job_types,
            location_mode=payload.location_mode,
        )

        if session.last_upstream_error and not (
            session.pakistan_jobs or session.remote_jobs
        ):
            status_code, code, message = session.last_upstream_error
            raise ApiError(status_code, code, message)

        if not owner and made_external_call:
            search_used, _ = _increment_usage_count(
                client_key, usage_date, "search_count"
            )

        quota_payload = (
            _owner_quota_payload()
            if owner
            else _build_quota_payload(DAILY_SEARCH_LIMIT, search_used, resets_at)
        )
        summary = (
            f"Found {len(session.pakistan_jobs)} Pakistan and "
            f"{len(session.remote_jobs)} remote listings for '{payload.query}'."
        )

        return JSONResponse(
            status_code=200,
            content={
                "session_id": session.session_id,
                "date_posted": session.last_date_posted,
                "pakistan_jobs": session.pakistan_jobs,
                "remote_jobs": session.remote_jobs,
                "summary": summary,
                "meta": {
                    "quota": quota_payload,
                    "has_more": session.expansion_stage < MAX_EXPANSION_STAGE,
                },
            },
            headers=(
                None
                if owner
                else _rate_limit_headers(DAILY_SEARCH_LIMIT, quota_payload["remaining"])
            ),
        )


@app.post("/api/search/more")
def search_more_endpoint(payload: ResetRequest, request: Request) -> JSONResponse:
    client_key = _get_client_key(request)
    check_burst_limit(client_key, "write")
    sid = (payload.session_id or "").strip()
    session = _get_existing_session(sid)

    with session.lock:
        if not session.last_query:
            raise ApiError(
                400,
                "NO_ACTIVE_SEARCH",
                "Run a job search before loading more listings.",
            )
        execute_session_load_more(session)
        if session.last_upstream_error and session.expansion_stage == 0:
            status_code, code, message = session.last_upstream_error
            raise ApiError(status_code, code, message)

        return JSONResponse(
            status_code=200,
            content={
                "session_id": session.session_id,
                "date_posted": session.last_date_posted,
                "pakistan_jobs": session.pakistan_jobs,
                "remote_jobs": session.remote_jobs,
                "meta": {
                    "has_more": session.expansion_stage < MAX_EXPANSION_STAGE,
                },
            },
        )


@app.post("/api/refine")
def refine_endpoint(payload: RefineRequest, request: Request) -> dict:
    client_key = _get_client_key(request)
    check_burst_limit(client_key, "write")
    session = _get_existing_session(payload.session_id)

    with session.lock:
        if not session.raw_pakistan_jobs and not session.raw_remote_jobs:
            raise ApiError(
                400,
                "NO_JOBS_TO_REFINE",
                "Run a job search before applying refinements.",
            )

        if payload.reset_filters:
            session.pakistan_jobs = list(session.raw_pakistan_jobs)
            session.remote_jobs = list(session.raw_remote_jobs)
            return {
                "session_id": session.session_id,
                "date_posted": session.last_date_posted,
                "pakistan_jobs": session.pakistan_jobs,
                "remote_jobs": session.remote_jobs,
                "summary": (
                    f"Restored {len(session.pakistan_jobs)} Pakistan and "
                    f"{len(session.remote_jobs)} remote listings."
                ),
            }

        instruction = payload.instruction.strip()
        if not instruction:
            raise ApiError(
                400,
                "EMPTY_REFINEMENT",
                "Enter a refinement instruction before updating results.",
            )

        owner = is_valid_owner(request)
        if not owner:
            client_key = _get_client_key(request)
            usage_date, resets_at, retry_after = _utc_day_window()
            _, refine_used = _read_usage_counts(client_key, usage_date)

            if refine_used >= DAILY_REFINE_LIMIT:
                refine_quota = _build_quota_payload(
                    DAILY_REFINE_LIMIT, refine_used, resets_at
                )
                raise ApiError(
                    429,
                    "DAILY_REFINE_QUOTA_EXCEEDED",
                    f"Daily refinement limit reached ({refine_used}/{DAILY_REFINE_LIMIT} used). Your quota resets at 00:00 UTC.",
                    quota=refine_quota,
                    headers=_rate_limit_headers(DAILY_REFINE_LIMIT, 0, retry_after),
                )

        _invoke_refine_with_retry(session, instruction)
        if not owner:
            _increment_usage_count(client_key, usage_date, "refine_count")

        return {
            "session_id": session.session_id,
            "date_posted": session.last_date_posted,
            "pakistan_jobs": session.pakistan_jobs,
            "remote_jobs": session.remote_jobs,
            "summary": (
                f"Refined to {len(session.pakistan_jobs)} Pakistan and "
                f"{len(session.remote_jobs)} remote listings."
            ),
        }


@app.post("/api/reset")
def reset_endpoint(payload: ResetRequest) -> dict:
    sid = (payload.session_id or "").strip()
    if not sid:
        new_session = _get_or_create_session(None)
        return {"session_id": new_session.session_id, "status": "reset"}

    now = time.monotonic()
    with _sessions_lock:
        session = _sessions.get(sid)
        if session is None:
            _prune_sessions_locked(now)
            session = SessionState(session_id=sid, last_accessed=now)
            _sessions[sid] = session
        else:
            session.last_accessed = now

    with session.lock:
        session.turn_call_count = 0
        session.query_cache.clear()
        session.seen_links.clear()
        session.raw_pakistan_jobs.clear()
        session.raw_remote_jobs.clear()
        session.pakistan_jobs.clear()
        session.remote_jobs.clear()
        session.last_upstream_error = None
        session.last_date_posted = "week"

    return {"session_id": session.session_id, "status": "reset"}
