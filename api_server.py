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
SERPAPI_KEY = (os.getenv("SERPAPI_KEY") or "").strip()
SEARCHAPI_KEY = (os.getenv("SEARCHAPI_KEY") or "").strip()
JSEARCH_COOLDOWN_SECONDS = _parse_positive_int_env("JSEARCH_COOLDOWN_SECONDS", 300)
PUBLIC_FEED_TIMEOUT_SECONDS = 12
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
    provider_mode: Literal["jsearch", "fallback"] = "jsearch"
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
_jsearch_cooldown_until = 0.0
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
    global _jsearch_cooldown_until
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
        with _jsearch_circuit_lock:
            if time.monotonic() < _jsearch_cooldown_until:
                session.last_upstream_error = (
                    429,
                    "JSEARCH_RATE_LIMITED",
                    "Primary search provider is in cooldown. Falling back to alternate feeds.",
                )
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
                with _jsearch_circuit_lock:
                    _jsearch_cooldown_until = time.monotonic() + JSEARCH_COOLDOWN_SECONDS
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

def _safe_https_env_url(name: str, default: str) -> str:
    raw = (os.getenv(name) or "").strip()
    if raw.startswith("https://"):
        return raw
    return default


REMOTIVE_URL = _safe_https_env_url("REMOTIVE_URL", "https://remotive.com/api/remote-jobs")
JOBICY_URL = _safe_https_env_url("JOBICY_URL", "https://jobicy.com/api/v2/remote-jobs")
ARBEITNOW_URL = _safe_https_env_url("ARBEITNOW_URL", "https://www.arbeitnow.com/api/job-board-api")
SERPAPI_URL = _safe_https_env_url("SERPAPI_URL", "https://serpapi.com/search.json")
SKILLZDUNYA_URL = _safe_https_env_url("SKILLZDUNYA_URL", "https://skillzdunya.com/api/v1/jobs")
SEARCHAPI_URL = _safe_https_env_url("SEARCHAPI_URL", "https://www.searchapi.io/api/v1/search")

_GENERIC_ROLE_TOKENS: frozenset[str] = frozenset(
    {
        "developer",
        "developers",
        "engineer",
        "engineers",
        "dev",
        "eng",
        "programmer",
        "coder",
        "analyst",
        "specialist",
        "architect",
        "manager",
        "lead",
        "consultant",
        "intern",
        "interns",
        "internship",
        "junior",
        "jr",
        "associate",
        "mid",
        "senior",
        "sr",
        "staff",
        "principal",
        "remote",
        "tech",
        "jobs",
        "job",
        "role",
        "roles",
    }
)

_STACK_SYNONYMS: dict[str, tuple[str, ...]] = {
    "python": ("django", "fastapi", "flask"),
    "fullstack": ("full-stack",),
    "full-stack": ("fullstack",),
    "frontend": ("front-end", "react", "vue", "angular", "next.js"),
    "backend": ("back-end",),
    "react": ("reactjs", "react.js"),
    "node": ("nodejs", "node.js", "express"),
    "ml": ("machine learning", "ai", "pytorch", "tensorflow"),
    "ai": ("llm", "generative ai", "machine learning", "ml"),
    "cybersecurity": ("infosec", "appsec", "soc", "pentest", "security"),
    "devops": ("sre", "kubernetes", "terraform", "ci/cd"),
    "data": ("etl", "sql", "bi"),
    "scientist": ("science", "machine learning"),
}

_NOISE_ROLE_EXCLUDE: tuple[str, ...] = (
    "account executive",
    "sales engineer",
    "presales",
    "pre-sales",
    "customer support",
    "service desk",
    "recruiter",
    "talent acquisition",
    "business development",
    "handelsvertreter",
    "vertrieb",
    "copywriter",
    "clinical scientist",
    "data centre",
    "data center",
    "sales manager",
    "bdr",
    "compensation analyst",
)


def _safe_http_apply_link(raw_url: str | None) -> str:
    cleaned = (raw_url or "").strip()
    return cleaned if cleaned.startswith(("http://", "https://")) else "Not specified"


def _normalize_job_type(raw: Any) -> str:
    if isinstance(raw, list):
        text = ", ".join(str(x) for x in raw if x)
    else:
        text = str(raw or "")
    lower = text.strip().lower()
    if not lower or lower == "not specified":
        return "Not specified"
    if "intern" in lower:
        return "INTERN"
    if "contract" in lower or "freelance" in lower:
        return "CONTRACTOR"
    if "part" in lower:
        return "PARTTIME"
    if "full" in lower:
        return "FULLTIME"
    return text.strip()


def _format_posted_time(raw: Any) -> str:
    if raw is None or raw == "":
        return "Not specified"
    dt: datetime | None = None
    if isinstance(raw, (int, float)):
        try:
            dt = datetime.fromtimestamp(float(raw), tz=timezone.utc)
        except (ValueError, OSError, OverflowError):
            return "Not specified"
    else:
        s = str(raw).strip()
        if not s:
            return "Not specified"
        try:
            parsed = datetime.fromisoformat(s.replace("Z", "+00:00"))
            dt = parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            return s

    days = max(0, (datetime.now(timezone.utc) - dt.astimezone(timezone.utc)).days)
    if days == 0:
        return "Today"
    if days == 1:
        return "1 day ago"
    if days < 14:
        return f"{days} days ago"
    weeks = days // 7
    if weeks == 1:
        return "1 week ago"
    if weeks < 8:
        return f"{weeks} weeks ago"
    return dt.strftime("%Y-%m-%d")


def _strip_html_snippet(raw_html: Any, limit: int = 1800) -> str:
    text = re.sub(r"<[^>]+>", " ", str(raw_html or ""))
    return re.sub(r"\s+", " ", text).strip()[:limit]


def _split_query_tokens(query: str) -> tuple[list[str], list[str], list[str]]:
    """Return (specific_tech_tokens, role_tokens, narrow_stack_synonyms)."""
    raw_tokens = [t for t in re.split(r"[\s/(),+]+", query.lower()) if len(t) >= 2]
    specific: list[str] = []
    role_tokens: list[str] = []
    for tok in raw_tokens:
        if tok in _GENERIC_ROLE_TOKENS:
            if tok not in role_tokens:
                role_tokens.append(tok)
        elif tok not in specific:
            specific.append(tok)

    # Keep broad nouns like "software" in specific when queried alongside generic roles
    if not specific and "software" in raw_tokens:
        specific = ["software"]
    elif "software" in specific and len(specific) > 1:
        # e.g., "Senior Software Python Engineer" -> keep "python" as primary, "software" secondary
        specific = [t for t in specific if t != "software"]
        role_tokens.append("software")

    synonyms: list[str] = []
    for tok in specific:
        for syn in _STACK_SYNONYMS.get(tok, ()):
            if syn not in specific and syn not in synonyms:
                synonyms.append(syn)
    return specific, role_tokens, synonyms


def _contains_word(text: str, term: str) -> bool:
    if not text or not term:
        return False
    return bool(re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", text))


def _score_fallback_job(
    title: str,
    tags_text: str,
    desc_text: str,
    specific_tokens: list[str],
    role_tokens: list[str],
    synonyms: list[str],
) -> int:
    title_l = title.lower()
    tags_l = tags_text.lower()
    desc_l = desc_text.lower()

    if specific_tokens:
        if any(noise in title_l for noise in _NOISE_ROLE_EXCLUDE):
            return 0

        spec_score = 0
        matched_specific_count = 0
        for tok in specific_tokens:
            tok_syns = _STACK_SYNONYMS.get(tok, ())
            tok_hit = 0
            if _contains_word(title_l, tok):
                tok_hit = 120
            elif _contains_word(tags_l, tok):
                tok_hit = 60
            elif _contains_word(desc_l, tok):
                tok_hit = 25
            elif tok == "full-stack" and _contains_word(f"{title_l} {tags_l}", "full stack"):
                tok_hit = 100
            else:
                for syn in tok_syns:
                    if _contains_word(title_l, syn):
                        tok_hit = max(tok_hit, 55)
                    elif _contains_word(tags_l, syn):
                        tok_hit = max(tok_hit, 30)
                    elif _contains_word(desc_l, syn):
                        tok_hit = max(tok_hit, 12)
            if tok_hit > 0:
                matched_specific_count += 1
                spec_score += tok_hit

        # For multi-word tech titles (e.g. "Data Scientist"), require ALL core domain tokens
        if matched_specific_count < len(specific_tokens):
            return 0

        role_bonus = sum(5 for rt in role_tokens if _contains_word(title_l, rt))
        return spec_score + role_bonus

    # Purely role-level queries with zero stack tokens (e.g. "Engineering Lead")
    if any(noise in title_l for noise in _NOISE_ROLE_EXCLUDE):
        return 0
    role_score = sum(
        40 if _contains_word(title_l, rt) else (15 if _contains_word(tags_l, rt) else 0)
        for rt in role_tokens
    )
    return role_score


def _matches_emp_types(job: dict[str, str], emp_type: JobTypeLiteral | None) -> bool:
    if not emp_type:
        return True
    jt = job.get("job_type", "").upper()
    return jt == "NOT SPECIFIED" or emp_type in jt


def _fetch_remotive_jobs(query: str) -> tuple[list[tuple[int, dict[str, str]]], bool]:
    specific, role_tokens, synonyms = _split_query_tokens(query)
    search_term = " ".join(specific) if specific else query.strip()
    cache_key = ("provider_remotive_v4", search_term.lower(), tuple(role_tokens))
    cached = _read_global_cache(cache_key)
    if cached is not None:
        return [(int(item.get("_score", 10)), {k: v for k, v in item.items() if k != "_score"}) for item in cached], False

    raw_jobs: list[dict] = []
    made_call = False
    try:
        r = requests.get(
            REMOTIVE_URL,
            params={"search": search_term, "limit": "40"},
            headers={"User-Agent": "RoleBridge/1.0"},
            timeout=PUBLIC_FEED_TIMEOUT_SECONDS,
        )
        made_call = True
        if r.ok:
            raw_jobs = r.json().get("jobs") or []
    except requests.RequestException as exc:
        logger.warning("Upstream error source=remotive summary=%s", type(exc).__name__)
        return [], made_call

    scored: list[tuple[int, dict[str, str]]] = []
    cache_rows: list[dict[str, str]] = []
    for item in raw_jobs:
        title = str(item.get("title") or "").strip() or "Not specified"
        tags = " ".join(str(t) for t in (item.get("tags") or []))
        cat = str(item.get("category") or "")
        desc = _strip_html_snippet(item.get("description"))
        score = _score_fallback_job(title, f"{tags} {cat}", desc, specific, role_tokens, synonyms)
        if score <= 0:
            continue
        salary_str = str(item.get("salary") or "").strip() or "Not specified"
        mapped = {
            "job_title": title,
            "company_name": str(item.get("company_name") or "").strip() or "Not specified",
            "location": str(item.get("candidate_required_location") or "").strip() or "Worldwide Remote",
            "work_mode": "Remote",
            "job_type": _normalize_job_type(item.get("job_type")),
            "salary": salary_str,
            "posted_time": _format_posted_time(item.get("publication_date")),
            "source": "Remotive",
            "apply_link": _safe_http_apply_link(item.get("url")),
        }
        scored.append((score, mapped))
        cache_rows.append({**mapped, "_score": str(score)})

    scored.sort(key=lambda x: x[0], reverse=True)
    cache_rows.sort(key=lambda x: int(x["_score"]), reverse=True)
    if cache_rows:
        _write_global_cache(cache_key, cache_rows)
    return scored, made_call


def _fetch_jobicy_jobs(query: str) -> tuple[list[tuple[int, dict[str, str]]], bool]:
    specific, role_tokens, synonyms = _split_query_tokens(query)
    primary_tag = next((t for t in specific if t not in {"software", "senior", "junior"}), "")
    feed_params: dict[str, str] = {"count": "50"}
    if primary_tag:
        feed_params["tag"] = primary_tag

    cache_key = ("provider_jobicy_v3", primary_tag or "_all")
    cached_all = _read_global_cache(cache_key)
    made_call = False

    if cached_all is None:
        raw_jobs: list[dict] = []
        try:
            r = requests.get(
                JOBICY_URL,
                params=feed_params,
                headers={"User-Agent": "RoleBridge/1.0"},
                timeout=PUBLIC_FEED_TIMEOUT_SECONDS,
            )
            made_call = True
            if r.ok:
                raw_jobs = r.json().get("jobs") or []
            if primary_tag and len(raw_jobs) < 5:
                r2 = requests.get(
                    JOBICY_URL,
                    params={"count": "50"},
                    headers={"User-Agent": "RoleBridge/1.0"},
                    timeout=PUBLIC_FEED_TIMEOUT_SECONDS,
                )
                made_call = True
                if r2.ok:
                    seen_ids = {j.get("id") for j in raw_jobs}
                    for j in r2.json().get("jobs") or []:
                        if j.get("id") not in seen_ids:
                            raw_jobs.append(j)
        except requests.RequestException as exc:
            logger.warning("Upstream error source=jobicy summary=%s", type(exc).__name__)
            return [], made_call

        cached_all = []
        for item in raw_jobs:
            min_s = item.get("annualSalaryMin")
            max_s = item.get("annualSalaryMax")
            curr = str(item.get("salaryCurrency") or "").strip()
            if min_s and max_s:
                sal = f"{curr} {min_s} - {max_s} / yr".strip()
            elif min_s:
                sal = f"From {curr} {min_s} / yr".strip()
            elif max_s:
                sal = f"Up to {curr} {max_s} / yr".strip()
            else:
                sal = "Not specified"

            cached_all.append(
                {
                    "job_title": str(item.get("jobTitle") or "").strip() or "Not specified",
                    "company_name": str(item.get("companyName") or "").strip() or "Not specified",
                    "location": str(item.get("jobGeo") or "").strip() or "Remote",
                    "work_mode": "Remote",
                    "job_type": _normalize_job_type(item.get("jobType")),
                    "salary": sal,
                    "posted_time": _format_posted_time(item.get("pubDate")),
                    "source": "Jobicy",
                    "apply_link": _safe_http_apply_link(item.get("url")),
                    "_tags": " ".join(str(x) for x in (item.get("jobIndustry") or [])),
                    "_desc": _strip_html_snippet(
                        f"{item.get('jobExcerpt') or ''} {item.get('jobDescription') or ''}"
                    ),
                }
            )
        _write_global_cache(cache_key, cached_all)

    scored: list[tuple[int, dict[str, str]]] = []
    for item in cached_all:
        clean_item = {k: v for k, v in item.items() if not k.startswith("_")}
        score = _score_fallback_job(
            clean_item["job_title"],
            item.get("_tags", ""),
            item.get("_desc", ""),
            specific,
            role_tokens,
            synonyms,
        )
        if score > 0:
            scored.append((score, clean_item))
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored, made_call


def _fetch_arbeitnow_jobs(query: str, page: int = 1) -> tuple[list[tuple[int, dict[str, str]]], bool]:
    cache_key = ("provider_arbeitnow_v3", page)
    cached_all = _read_global_cache(cache_key)
    made_call = False

    if cached_all is None:
        raw_jobs: list[dict] = []
        try:
            r = requests.get(
                ARBEITNOW_URL,
                params={"page": str(page)},
                headers={"User-Agent": "RoleBridge/1.0"},
                timeout=PUBLIC_FEED_TIMEOUT_SECONDS,
            )
            made_call = True
            if r.ok:
                raw_jobs = r.json().get("data") or []
        except requests.RequestException as exc:
            logger.warning("Upstream error source=arbeitnow summary=%s", type(exc).__name__)
            return [], made_call

        cached_all = []
        for item in raw_jobs:
            if item.get("remote") is not True:
                continue
            cached_all.append(
                {
                    "job_title": str(item.get("title") or "").strip() or "Not specified",
                    "company_name": str(item.get("company_name") or "").strip() or "Not specified",
                    "location": str(item.get("location") or "").strip() or "Remote (Europe / Global)",
                    "work_mode": "Remote",
                    "job_type": _normalize_job_type(item.get("job_types")),
                    "salary": "Not specified",
                    "posted_time": _format_posted_time(item.get("created_at")),
                    "source": "Arbeitnow",
                    "apply_link": _safe_http_apply_link(item.get("url")),
                    "_tags": " ".join(str(x) for x in (item.get("tags") or [])),
                    "_desc": _strip_html_snippet(item.get("description")),
                }
            )
        _write_global_cache(cache_key, cached_all)

    specific, role_tokens, synonyms = _split_query_tokens(query)
    scored: list[tuple[int, dict[str, str]]] = []
    for item in cached_all:
        clean_item = {k: v for k, v in item.items() if not k.startswith("_")}
        score = _score_fallback_job(
            clean_item["job_title"],
            item.get("_tags", ""),
            item.get("_desc", ""),
            specific,
            role_tokens,
            synonyms,
        )
        if score > 0:
            scored.append((score, clean_item))
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored, made_call


def _fetch_serpapi_jobs(
    query: str,
    *,
    is_pakistan: bool,
    city: str = "",
) -> tuple[list[dict[str, str]], bool]:
    api_key = (os.getenv("SERPAPI_KEY") or SERPAPI_KEY or "").strip()
    if not api_key:
        return [], False

    loc_param = f"{city}, Pakistan" if (is_pakistan and city) else ("Pakistan" if is_pakistan else None)
    q_param = query if is_pakistan else (f"{query} remote" if "remote" not in query.lower() else query)
    cache_key = ("provider_serpapi", q_param.lower(), loc_param or "global", is_pakistan)
    cached = _read_global_cache(cache_key)
    if cached is not None:
        return cached, False

    params: dict[str, str] = {
        "engine": "google_jobs",
        "q": q_param,
        "hl": "en",
        "gl": "pk" if is_pakistan else "us",
        "api_key": api_key,
    }
    if loc_param:
        params["location"] = loc_param

    try:
        r = requests.get(SERPAPI_URL, params=params, timeout=PUBLIC_FEED_TIMEOUT_SECONDS)
    except requests.RequestException as exc:
        logger.warning("Upstream error source=serpapi summary=%s", type(exc).__name__)
        return [], True

    if not r.ok:
        logger.warning("Upstream error source=serpapi status=%s", r.status_code)
        return [], True

    results: list[dict[str, str]] = []
    for item in r.json().get("jobs_results") or []:
        ext = item.get("detected_extensions") or {}
        apply_opts = item.get("apply_options") or []
        raw_link = ""
        if isinstance(apply_opts, list) and apply_opts:
            raw_link = str(apply_opts[0].get("link") or "")
        if not raw_link:
            raw_link = str(item.get("share_link") or "")
        via = str(item.get("via") or "").strip()
        if via.lower().startswith("via "):
            via = via[4:].strip()

        is_wfh = bool(ext.get("work_from_home"))
        work_mode = "Remote" if (not is_pakistan or is_wfh) else "On-site / Hybrid"

        results.append(
            {
                "job_title": str(item.get("title") or "").strip() or "Not specified",
                "company_name": str(item.get("company_name") or "").strip() or "Not specified",
                "location": str(item.get("location") or "").strip() or ("Pakistan" if is_pakistan else "Remote"),
                "work_mode": work_mode,
                "job_type": _normalize_job_type(ext.get("schedule_type")),
                "salary": str(ext.get("salary") or "").strip() or "Not specified",
                "posted_time": str(ext.get("posted_at") or "").strip() or "Not specified",
                "source": via or "Google Jobs",
                "apply_link": _safe_http_apply_link(raw_link),
            }
        )

    _write_global_cache(cache_key, results)
    return results, True


def _fetch_searchapi_jobs(
    query: str,
    *,
    is_pakistan: bool,
    city: str = "",
) -> tuple[list[dict[str, str]], bool]:
    """Optional SearchApi.io Google Jobs fallback (email/GitHub signup, no phone OTP)."""
    api_key = (os.getenv("SEARCHAPI_KEY") or SEARCHAPI_KEY or "").strip()
    if not api_key:
        return [], False

    loc_param = (
        f"{city}, Pakistan"
        if (is_pakistan and city)
        else ("Pakistan" if is_pakistan else None)
    )
    q_param = (
        query
        if is_pakistan
        else (f"{query} remote" if "remote" not in query.lower() else query)
    )
    cache_key = (
        "provider_searchapi_v1",
        q_param.lower(),
        loc_param or "global",
        is_pakistan,
    )
    cached = _read_global_cache(cache_key)
    if cached is not None:
        return cached, False

    params: dict[str, str] = {
        "engine": "google_jobs",
        "q": q_param,
        "hl": "en",
        "gl": "pk" if is_pakistan else "us",
        "api_key": api_key,
    }
    if loc_param:
        params["location"] = loc_param

    try:
        r = requests.get(
            SEARCHAPI_URL,
            params=params,
            headers={"User-Agent": "RoleBridge/1.0"},
            timeout=PUBLIC_FEED_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        logger.warning("Upstream error source=searchapi summary=%s", type(exc).__name__)
        return [], True

    if not r.ok:
        logger.warning("Upstream error source=searchapi status=%s", r.status_code)
        return [], True

    results: list[dict[str, str]] = []
    for item in r.json().get("jobs") or []:
        ext = item.get("detected_extensions") or {}
        apply_links = item.get("apply_links") or item.get("apply_options") or []
        raw_link = str(item.get("apply_link") or "").strip()
        first_source = ""
        if isinstance(apply_links, list) and apply_links and isinstance(apply_links[0], dict):
            if not raw_link:
                raw_link = str(apply_links[0].get("link") or "").strip()
            first_source = str(
                apply_links[0].get("source") or apply_links[0].get("title") or ""
            ).strip()
        if not raw_link:
            raw_link = str(item.get("sharing_link") or item.get("share_link") or "").strip()

        via = str(item.get("via") or "").strip()
        if via.lower().startswith("via "):
            via = via[4:].strip()

        is_wfh = bool(ext.get("work_from_home"))
        work_mode = "Remote" if (not is_pakistan or is_wfh) else "On-site / Hybrid"
        schedule_val = ext.get("schedule") or ext.get("schedule_type")

        results.append(
            {
                "job_title": str(item.get("title") or "").strip() or "Not specified",
                "company_name": str(item.get("company_name") or "").strip() or "Not specified",
                "location": str(item.get("location") or "").strip()
                or ("Pakistan" if is_pakistan else "Remote"),
                "work_mode": work_mode,
                "job_type": _normalize_job_type(schedule_val),
                "salary": str(ext.get("salary") or "").strip() or "Not specified",
                "posted_time": str(ext.get("posted_at") or "").strip() or "Not specified",
                "source": via or first_source or "Google Jobs",
                "apply_link": _safe_http_apply_link(raw_link),
            }
        )

    _write_global_cache(cache_key, results)
    return results, True


_SKILLZDUNYA_NON_TECH_EXCLUDE: tuple[str, ...] = (
    "clinical psychologist",
    "psychologist",
    "intern teacher",
    "school teacher",
    "vice principal",
    "associate professor",
    "assistant professor",
    "medical officer",
    "registrar (",
    "staff nurse",
    "lady health",
    "security guard",
    "naib qasid",
    "chowkidar",
    "lift operator",
    "real estate acquisition",
    "hr executive",
    "human resources",
    "civil engineer",
    "assistant engineer civil",
    "mechanical engineer",
    "accountant",
    "stenotypist",
    "constable",
    "sub-inspector",
    "housekeeping",
)

_SKILLZDUNYA_TECH_MARKERS: tuple[str, ...] = (
    "software",
    "developer",
    "programmer",
    "coder",
    "python",
    "django",
    "fastapi",
    "flask",
    "react",
    "angular",
    "vue",
    "node",
    "javascript",
    "typescript",
    "next.js",
    "full stack",
    "full-stack",
    "fullstack",
    "frontend",
    "backend",
    "devops",
    "sre",
    "cloud",
    "kubernetes",
    "docker",
    "cyber",
    "cybersecurity",
    "vulnerability",
    "infosec",
    "appsec",
    "soc analyst",
    "data scientist",
    "data engineer",
    "data analyst",
    "machine learning",
    "artificial intelligence",
    "ai engineer",
    "ai automation",
    "ai/ml",
    "llm",
    "finops",
    "database",
    "sql",
    "linux",
    "system administrator",
    "sysadmin",
    "network",
    "networking",
    "unity",
    "flutter",
    "android",
    "ios",
    "laravel",
    "php",
    "java",
    ".net",
    "qa ",
    "sdet",
    "it assistant",
    "it manager",
    "it expert",
    "it specialist",
    "digital analyst",
    "microsoft fabric",
    "computer science",
    "bscs",
    "bsse",
    "bsit",
    "software engineering",
    "it-jobs",
)


def _skillzdunya_query_variants(query: str) -> list[dict[str, str]]:
    """Map user query into effective SkillzDunya query/category combinations."""
    specific, _, _ = _split_query_tokens(query)
    normalized_q = re.sub(r"[-/]+", " ", re.sub(r"\s+", " ", query.strip())).strip()
    variants: list[dict[str, str]] = []
    seen_pairs: set[tuple[str, str]] = set()

    def _add(q_val: str = "", cat_val: str = "") -> None:
        pair = (q_val.lower(), cat_val.lower())
        if pair not in seen_pairs and (q_val or cat_val):
            seen_pairs.add(pair)
            variants.append({"q": q_val, "category": cat_val})

    if len(specific) >= 2:
        joined = " ".join(tok.replace("-", " ") for tok in specific)
        _add(q_val=joined)
        if joined.lower() != normalized_q.lower():
            _add(q_val=normalized_q)
        longest = max(specific, key=len)
        if len(longest) >= 5 and longest not in {"data", "software", "cloud", "system"}:
            _add(q_val=longest)
    elif len(specific) == 1:
        tok = specific[0].replace("-", " ")
        if tok == "software":
            _add(q_val=normalized_q)
            _add(q_val="", cat_val="it-jobs")
        elif len(tok) >= 3:
            _add(q_val=tok)
            if tok == "node":
                _add(q_val="javascript")
        else:
            # Very short acronyms (e.g. "ai", "ml") trigger broad substring hits on SkillzDunya
            _add(q_val=normalized_q)
            if tok == "ai":
                _add(q_val="machine learning")
            _add(q_val="", cat_val="it-jobs")
    else:
        _add(q_val=normalized_q)
        _add(q_val="", cat_val="it-jobs")

    return variants[:2]


def _format_skillzdunya_salary(raw_sal: Any) -> str:
    text = str(raw_sal or "").strip()
    if not text:
        return "Not specified"
    lower = text.lower()
    if any(
        boilerplate in lower
        for boilerplate in (
            "as per company",
            "as per advertisement",
            "as per contract",
            "as per org",
            "market-based",
            "market based",
            "market competitive",
            "not disclosed",
            "not specified",
        )
    ):
        return "Not specified"
    if re.search(r"\d|pkr|usd|bps", lower):
        return text
    return "Not specified"


def _fetch_skillzdunya_jobs(
    query: str,
    *,
    city: str = "",
    stage: int = 0,
) -> tuple[list[tuple[int, dict[str, str]]], bool]:
    """
    Free, zero-key Pakistan jobs API fallback (https://skillzdunya.com/api/v1/jobs).
    Pages through small 5-item SkillzDunya pages and filters strictly for IT/software relevance.
    """
    variants = _skillzdunya_query_variants(query)
    city_clean = city.strip()
    city_slug = re.sub(r"[^a-z0-9]+", "-", city_clean.lower()).strip("-") if city_clean else ""
    start_page = (stage * 3) + 1
    end_page = start_page + 2  # 3 pages max (up to 15 items per query stage)

    specific, role_tokens, synonyms = _split_query_tokens(query)
    raw_items: list[dict[str, Any]] = []
    seen_ids: set[Any] = set()
    made_call = False

    for variant in variants:
        for page_num in range(start_page, end_page + 1):
            cache_key = (
                "provider_skillzdunya_v1",
                variant["q"].lower(),
                variant["category"].lower(),
                city_slug or "_pk",
                page_num,
            )
            cached_page = _read_global_cache(cache_key)
            if cached_page is None:
                params: dict[str, str] = {"status": "open", "page": str(page_num)}
                if variant["q"]:
                    params["q"] = variant["q"]
                if variant["category"]:
                    params["category"] = variant["category"]
                if city_slug:
                    params["city"] = city_slug

                try:
                    r = requests.get(
                        SKILLZDUNYA_URL,
                        params=params,
                        headers={"User-Agent": "RoleBridge/1.0"},
                        timeout=PUBLIC_FEED_TIMEOUT_SECONDS,
                    )
                    made_call = True
                    if not r.ok:
                        logger.warning("Upstream error source=skillzdunya status=%s", r.status_code)
                        break
                    payload = r.json()
                    page_items = payload.get("data") or []
                    last_page = int((payload.get("meta") or {}).get("last_page") or page_num)
                    cached_page = {
                        "items": page_items,
                        "last_page": last_page,
                    }
                    _write_global_cache(cache_key, cached_page)
                except (requests.RequestException, ValueError) as exc:
                    logger.warning(
                        "Upstream error source=skillzdunya summary=%s",
                        type(exc).__name__,
                    )
                    break

            for item in cached_page.get("items") or []:
                item_id = item.get("id") or item.get("url")
                if item_id not in seen_ids:
                    seen_ids.add(item_id)
                    raw_items.append(item)

            last_page = int(cached_page.get("last_page") or page_num)
            if page_num >= last_page:
                break

        # Stop before secondary category fallback if primary query already found candidates
        if len(raw_items) >= 8 and stage == 0:
            break

    scored: list[tuple[int, dict[str, str]]] = []
    for item in raw_items:
        if item.get("is_expired") is True or item.get("is_international") is True:
            continue

        raw_title = str(item.get("title") or "").strip()
        if not raw_title:
            continue

        org_obj = item.get("organization")
        company_name = (
            str(org_obj.get("title") or "").strip()
            if isinstance(org_obj, dict)
            else ""
        ) or "Pakistan Employer"

        if " — " in raw_title:
            clean_title = raw_title.split(" — ", 1)[1].strip()
            has_role_part = bool(clean_title)
        else:
            clean_title = raw_title
            has_role_part = False

        role_lower = clean_title.lower()
        edu_text = str(item.get("education_required") or "")
        cats_list = [
            f"{c.get('title', '')} {c.get('slug', '')}"
            for c in (item.get("categories") or [])
            if isinstance(c, dict)
        ]
        quals_list = [
            str(q.get("title") or "")
            for q in (item.get("qualifications") or [])
            if isinstance(q, dict)
        ]
        meta_text = f"{edu_text} {' '.join(cats_list)} {' '.join(quals_list)} {company_name}".lower()

        has_noise = any(
            noise in role_lower
            for noise in (*_NOISE_ROLE_EXCLUDE, *_SKILLZDUNYA_NON_TECH_EXCLUDE)
        )
        has_tech_in_role = any(marker in role_lower for marker in _SKILLZDUNYA_TECH_MARKERS)
        if has_noise and not (
            has_tech_in_role
            and any(
                core in role_lower
                for core in (
                    "software",
                    "developer",
                    "python",
                    "ai engineer",
                    "ai automation",
                    "data engineer",
                    "data scientist",
                    "devops",
                    "it assistant",
                    "system administrator",
                    "database",
                    "vulnerability",
                )
            )
        ):
            continue

        city_titles = [
            str(c.get("title") or "").strip()
            for c in (item.get("cities") or [])
            if isinstance(c, dict) and c.get("title")
        ]
        if city_clean:
            city_blob = f"{' '.join(city_titles)} {raw_title} {company_name}".lower()
            if city_titles and city_clean.lower() not in city_blob:
                continue

        if len(city_titles) > 2:
            location_str = f"{', '.join(city_titles[:2])} (+{len(city_titles) - 2}), Pakistan"
        elif city_titles:
            location_str = f"{', '.join(city_titles)}, Pakistan"
        else:
            location_str = f"{city_clean}, Pakistan" if city_clean else "Pakistan"

        score = _score_fallback_job(
            clean_title if has_role_part else raw_title,
            f"{company_name} {' '.join(cats_list)}",
            meta_text,
            specific,
            role_tokens,
            synonyms,
        )

        # SkillzDunya's ?q= endpoint already searches the full ad body (which the list API omits),
        # so accept genuine tech-oriented roles returned by the ?q= search while filtering out noise.
        if score <= 0:
            has_tech_meta = any(marker in meta_text for marker in _SKILLZDUNYA_TECH_MARKERS)
            is_vague_govt_school = (not has_role_part) and any(
                non_tech_org in f"{raw_title} {company_name}".lower()
                for non_tech_org in ("school", "hospital", "clinic", "college", "police", "army", "bank")
            )
            if has_tech_in_role:
                score = 80
            elif (not has_role_part) and not is_vague_govt_school and (
                has_tech_meta or "it" in company_name.lower() or "tech" in company_name.lower() or "ai" in company_name.lower() or "software" in company_name.lower() or "labs" in company_name.lower() or "solutions" in company_name.lower()
            ):
                score = 35
            else:
                continue
        elif has_role_part and not has_tech_in_role:
            # Guard against accidental education-only matches on non-tech role titles
            if not any(_contains_word(role_lower, tok) for tok in (*specific, *synonyms, *role_tokens)):
                continue

        if "intern" in role_lower or "internship" in role_lower:
            job_type = "INTERN"
        elif "contract" in role_lower or "freelance" in role_lower:
            job_type = "CONTRACTOR"
        elif "part-time" in role_lower or "part time" in role_lower:
            job_type = "PARTTIME"
        else:
            job_type = "FULLTIME"

        raw_apply = (
            item.get("official_source_url")
            or item.get("apply_url")
            or item.get("url")
        )
        mapped = {
            "job_title": clean_title,
            "company_name": company_name,
            "location": location_str,
            "work_mode": "On-site / Hybrid",
            "job_type": job_type,
            "salary": _format_skillzdunya_salary(item.get("salary_range")),
            "posted_time": _format_posted_time(item.get("published_at")),
            "source": "SkillzDunya",
            "apply_link": _safe_http_apply_link(str(raw_apply or "")),
        }
        scored.append((score, mapped))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    return scored, made_call


def _run_fallback_providers(
    session: SessionState,
    *,
    query: str,
    city: str,
    emp_type: JobTypeLiteral | None,
    location_mode: LocationModeLiteral,
    stage: int = 0,
) -> bool:
    """
    Populate session buckets using free public APIs:
    - Pakistan physical/hybrid: SearchApi.io (optional), SerpApi (optional), and SkillzDunya (free, 0 key)
    - Worldwide remote: Remotive, Jobicy, Arbeitnow (+ optional SearchApi/SerpApi)
    """
    made_call = False

    if location_mode == "dual" and (stage > 0 or len(session.pakistan_jobs) < 10):
        pk_candidates: list[dict[str, str]] = []
        if stage == 0 and len(session.pakistan_jobs) == 0:
            searchapi_pk, c_sa = _fetch_searchapi_jobs(query, is_pakistan=True, city=city)
            made_call = made_call or c_sa
            pk_candidates.extend(searchapi_pk)

            serp_pk, c_sp = _fetch_serpapi_jobs(query, is_pakistan=True, city=city)
            made_call = made_call or c_sp
            pk_candidates.extend(serp_pk)

        sd_scored, c_sd = _fetch_skillzdunya_jobs(query, city=city, stage=stage)
        made_call = made_call or c_sd
        pk_candidates.extend(job for _, job in sd_scored)

        filtered_pk = [j for j in pk_candidates if _matches_emp_types(j, emp_type)]
        if filtered_pk:
            with session.data_lock:
                _append_unique_jobs(session.raw_pakistan_jobs, filtered_pk)
                _append_unique_jobs(session.pakistan_jobs, filtered_pk)

    if stage == 0 and len(session.remote_jobs) < 5:
        searchapi_rm, c_sa_rm = _fetch_searchapi_jobs(query, is_pakistan=False)
        made_call = made_call or c_sa_rm
        filtered_sa_rm = [j for j in searchapi_rm if _matches_emp_types(j, emp_type)]
        if filtered_sa_rm:
            with session.data_lock:
                _append_unique_jobs(session.raw_remote_jobs, filtered_sa_rm)
                _append_unique_jobs(session.remote_jobs, filtered_sa_rm)

        serp_rm, called = _fetch_serpapi_jobs(query, is_pakistan=False)
        made_call = made_call or called
        filtered_rm = [j for j in serp_rm if _matches_emp_types(j, emp_type)]
        if filtered_rm:
            with session.data_lock:
                _append_unique_jobs(session.raw_remote_jobs, filtered_rm)
                _append_unique_jobs(session.remote_jobs, filtered_rm)

    scored_batches: list[tuple[int, dict[str, str]]] = []
    if stage == 0 and len(session.remote_jobs) < 10:
        remotive_jobs, c1 = _fetch_remotive_jobs(query)
        jobicy_jobs, c2 = _fetch_jobicy_jobs(query)
        arbeit_jobs, c3 = _fetch_arbeitnow_jobs(query, page=1)
        made_call = made_call or c1 or c2 or c3
        scored_batches.extend(remotive_jobs)
        scored_batches.extend(jobicy_jobs)
        scored_batches.extend(arbeit_jobs)
    elif stage > 0:
        arbeit_jobs, c_more = _fetch_arbeitnow_jobs(query, page=stage + 1)
        made_call = made_call or c_more
        scored_batches.extend(arbeit_jobs)

    scored_batches.sort(key=lambda pair: pair[0], reverse=True)
    combined = [
        job
        for _, job in scored_batches
        if _matches_emp_types(job, emp_type)
    ]
    if combined:
        with session.data_lock:
            _append_unique_jobs(session.raw_remote_jobs, combined)
            _append_unique_jobs(session.remote_jobs, combined)

    return made_call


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
    Fast first-chunk search (10 jobs PK + 10 jobs Remote) with automatic SerpApi & free
    public remote fallback (Remotive, Jobicy, Arbeitnow) when JSearch is rate-limited.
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
        session.provider_mode = "jsearch"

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

    need_fallback = (
        bool(session.last_upstream_error)
        or (len(session.remote_jobs) == 0)
        or (location_mode == "dual" and len(session.pakistan_jobs) == 0)
    )
    if need_fallback:
        fb_called = _run_fallback_providers(
            session,
            query=query,
            city=session.last_city,
            emp_type=emp_type,
            location_mode=location_mode,
            stage=0,
        )
        made_external_call = made_external_call or fb_called
        if session.pakistan_jobs or session.remote_jobs:
            session.provider_mode = "fallback"
            session.last_upstream_error = None

    return made_external_call


def execute_session_load_more(session: SessionState) -> bool:
    """
    Fetch the next small chunk on demand via active provider mode.
    Returns True if at least one external call was executed.
    """
    if not session.last_query or session.expansion_stage >= MAX_EXPANSION_STAGE:
        return False

    session.last_upstream_error = None
    query = session.last_query
    pk_query = f"{query} {session.last_city}".strip() if session.last_city else query
    emp_type: JobTypeLiteral | None = (
        session.last_job_types[0] if len(session.last_job_types) == 1 else None
    )
    next_stage = session.expansion_stage + 1

    if session.provider_mode == "fallback":
        made_fb = _run_fallback_providers(
            session,
            query=query,
            city=session.last_city,
            emp_type=emp_type,
            location_mode=session.last_location_mode,
            stage=next_stage,
        )
        session.expansion_stage = next_stage
        return made_fb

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

    if session.last_upstream_error:
        fb_called = _run_fallback_providers(
            session,
            query=query,
            city=session.last_city,
            emp_type=emp_type,
            location_mode=session.last_location_mode,
            stage=next_stage,
        )
        made_external_call = made_external_call or fb_called
        session.provider_mode = "fallback"
        session.last_upstream_error = None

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
