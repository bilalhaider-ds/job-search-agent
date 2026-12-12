import json
import threading
import uuid
from dataclasses import dataclass, field
from typing import Literal

import requests
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from langchain.agents import create_agent
from langchain.tools import tool
from langchain_core.messages import HumanMessage
from pydantic import BaseModel, Field, field_validator

import search_agent_project as base_agent

MAX_JOBS_PER_BUCKET = 60

JobTypeLiteral = Literal["FULLTIME", "CONTRACTOR", "PARTTIME", "INTERN"]
DatePostedLiteral = Literal["today", "3days", "week", "month", "all"]
LocationModeLiteral = Literal["dual", "remote_only"]


class ApiError(Exception):
    """Structured error mapped to non-200 HTTP responses without leaking internals."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


@dataclass
class SessionState:
    """Isolated per-session runtime state for tool budget, caching, and captured results."""

    session_id: str
    turn_call_count: int = 0
    query_cache: dict[tuple, list[dict[str, str]]] = field(default_factory=dict)
    seen_links: set[str] = field(default_factory=set)
    raw_pakistan_jobs: list[dict[str, str]] = field(default_factory=list)
    raw_remote_jobs: list[dict[str, str]] = field(default_factory=list)
    pakistan_jobs: list[dict[str, str]] = field(default_factory=list)
    remote_jobs: list[dict[str, str]] = field(default_factory=list)
    last_date_posted: str = "week"
    last_upstream_error: tuple[int, str, str] | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)


_sessions_lock = threading.Lock()
_sessions: dict[str, SessionState] = {}


def _get_or_create_session(session_id: str | None) -> SessionState:
    sid = (session_id or "").strip() or str(uuid.uuid4())
    with _sessions_lock:
        if sid not in _sessions:
            _sessions[sid] = SessionState(session_id=sid)
        return _sessions[sid]


def _get_existing_session(session_id: str) -> SessionState:
    sid = session_id.strip()
    if not sid:
        raise ApiError(400, "INVALID_SESSION_ID", "session_id must not be empty.")
    with _sessions_lock:
        session = _sessions.get(sid)
    if session is None:
        raise ApiError(404, "SESSION_NOT_FOUND", "Search session not found or expired.")
    return session


def _append_unique_jobs(
    target: list[dict[str, str]],
    incoming: list[dict[str, str]],
    cap: int = MAX_JOBS_PER_BUCKET,
) -> None:
    existing_keys = {
        job["apply_link"]
        if job.get("apply_link") not in {"", "Not specified"}
        else (job.get("job_title", ""), job.get("company_name", ""), job.get("location", ""))
        for job in target
    }
    for job in incoming:
        if len(target) >= cap:
            break
        dedup_key = (
            job["apply_link"]
            if job.get("apply_link") not in {"", "Not specified"}
            else (job.get("job_title", ""), job.get("company_name", ""), job.get("location", ""))
        )
        if dedup_key in existing_keys:
            continue
        existing_keys.add(dedup_key)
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


def _make_search_tool(session: SessionState):
    @tool
    def search_jobs(
        query: str,
        country: str | None = None,
        remote_only: bool = False,
        employment_type: Literal["FULLTIME", "CONTRACTOR", "PARTTIME", "INTERN"] | None = None,
        date_posted: Literal["all", "today", "3days", "week", "month"] = "week",
        num_results: int = base_agent.DEFAULT_NUM_RESULTS,
    ) -> str:
        """
        Search tech jobs across any field, location, or remote setup.

        Args:
            query: Focused single tech role query (e.g., 'Python Developer', 'DevOps Engineer').
            country: Optional 2-letter ISO code ('pk', 'us', 'gb', 'ae', 'ca') or 'all'.
            remote_only: True for remote / work-from-home roles.
            employment_type: Optional filter: 'FULLTIME', 'CONTRACTOR', 'PARTTIME', or 'INTERN'.
            date_posted: Recency filter ('all', 'today', '3days', 'week', 'month').
            num_results: Max jobs to return for this call (1 to 30; default 25).
        """
        if session.turn_call_count >= base_agent.MAX_CALLS_PER_TURN:
            return json.dumps(
                {
                    "error": f"Tool call limit reached ({base_agent.MAX_CALLS_PER_TURN} calls per turn)."
                }
            )

        clamped_results = max(1, min(num_results, base_agent.MAX_NUM_RESULTS))
        num_pages = max(1, min(3, (clamped_results + 9) // 10))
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
        )

        is_pakistan_bucket = norm_country == "pk" and not remote_only

        if cache_key in session.query_cache:
            cached_jobs = session.query_cache[cache_key]
            if is_pakistan_bucket:
                _append_unique_jobs(session.raw_pakistan_jobs, cached_jobs)
                _append_unique_jobs(session.pakistan_jobs, cached_jobs)
            else:
                _append_unique_jobs(session.raw_remote_jobs, cached_jobs)
                _append_unique_jobs(session.remote_jobs, cached_jobs)
            return json.dumps(
                {
                    "count": len(cached_jobs),
                    "bucket": "pakistan" if is_pakistan_bucket else "remote",
                    "cached": True,
                }
            )

        session.turn_call_count += 1
        headers = {"X-Api-Key": base_agent.JSEARCH_API_KEY}
        params: dict[str, str] = {
            "query": search_query,
            "date_posted": date_posted,
            "page": "1",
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
        except requests.RequestException:
            session.last_upstream_error = (
                502,
                "JSEARCH_NETWORK_ERROR",
                "Failed to connect to the JSearch listings provider.",
            )
            return json.dumps({"error": "Failed to connect to job listings provider."})

        if not response.ok:
            status_code = response.status_code
            mapped_status = 429 if status_code == 429 else 502 if status_code >= 500 else 502
            code = "JSEARCH_RATE_LIMITED" if status_code == 429 else "JSEARCH_UPSTREAM_ERROR"
            msg = (
                "Job listings provider rate limit reached. Please retry shortly."
                if status_code == 429
                else f"Job listings provider returned status {status_code}."
            )
            session.last_upstream_error = (mapped_status, code, msg)
            return json.dumps({"error": msg})

        payload = response.json()
        raw_jobs = payload.get("data", [])[:clamped_results]
        cleaned_jobs = _clean_jsearch_payload(raw_jobs, session.seen_links)
        session.query_cache[cache_key] = cleaned_jobs

        if is_pakistan_bucket:
            _append_unique_jobs(session.raw_pakistan_jobs, cleaned_jobs)
            _append_unique_jobs(session.pakistan_jobs, cleaned_jobs)
        else:
            _append_unique_jobs(session.raw_remote_jobs, cleaned_jobs)
            _append_unique_jobs(session.remote_jobs, cleaned_jobs)

        return json.dumps(
            {
                "count": len(cleaned_jobs),
                "bucket": "pakistan" if is_pakistan_bucket else "remote",
                "cached": False,
            }
        )

    return search_jobs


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


API_SEARCH_SYSTEM_PROMPT = """
You are a backend job search orchestrator for RoleBridge.
Call `search_jobs` to fetch real listings according to the user's structured parameters:
- If `location_mode` is `dual`:
  1) Call `search_jobs` with `country="pk"`, `remote_only=False` (include city in `query` if provided). If `date_posted='week'` returns fewer than 5 jobs in Pakistan, retry once with `date_posted='month'`.
  2) Call `search_jobs` with `remote_only=True` across major global regions such as `country="all"` and `country="gb"` (or `country="ae"`), staying within the tool call limit.
- If `location_mode` is `remote_only`:
  - Call `search_jobs` with `remote_only=True` across global regions (`country="all"`, `country="gb"`, `country="ae"`).
- Pass `employment_type` when a single job type is requested; if multiple job types are requested, either run focused calls or omit `employment_type` if tight on call budget.
- Do NOT rewrite, list, or format jobs in your final response. Return only a single short confirmation sentence.
"""

API_REFINE_SYSTEM_PROMPT = """
You are an in-session job filter assistant.
Use `filter_current_jobs` to apply the user's follow-up refinement to the current session's already-fetched jobs.
Do NOT invent external searches or rewrite job lists. Call `filter_current_jobs` once with the exact structured filters and respond with a single brief confirmation sentence.
"""


def _map_upstream_exception(exc: Exception) -> ApiError:
    if isinstance(exc, ApiError):
        return exc
    name = type(exc).__name__.lower()
    text = str(exc).lower()
    if "ratelimit" in name or "429" in text:
        return ApiError(429, "LLM_RATE_LIMITED", "Search orchestrator rate limit reached. Please retry shortly.")
    if "authentication" in name or "401" in text or "403" in text:
        return ApiError(502, "UPSTREAM_AUTH_ERROR", "Upstream model authentication failed.")
    if "timeout" in name or "connection" in name:
        return ApiError(503, "UPSTREAM_UNAVAILABLE", "Upstream service temporarily unavailable.")
    return ApiError(502, "UPSTREAM_ERROR", "Search orchestrator failed to process the request.")


class SearchRequest(BaseModel):
    session_id: str | None = None
    query: str = Field(..., min_length=1, max_length=200)
    city: str | None = Field(default=None, max_length=80)
    date_posted: DatePostedLiteral = "week"
    job_types: list[JobTypeLiteral] = Field(default_factory=list)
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
    instruction: str = Field(default="", max_length=400)
    reset_filters: bool = False


class ResetRequest(BaseModel):
    session_id: str | None = None


app = FastAPI(title="RoleBridge API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)


@app.exception_handler(ApiError)
async def api_error_handler(_: Request, exc: ApiError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"code": exc.code, "message": exc.message},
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
async def unhandled_exception_handler(_: Request, __: Exception) -> JSONResponse:
    return JSONResponse(
        status_code=500,
        content={"code": "INTERNAL_ERROR", "message": "An unexpected server error occurred."},
    )


@app.get("/api/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/search")
def search_endpoint(payload: SearchRequest) -> dict:
    session = _get_or_create_session(payload.session_id)

    with session.lock:
        session.turn_call_count = 0
        session.last_upstream_error = None
        session.raw_pakistan_jobs = []
        session.raw_remote_jobs = []
        session.pakistan_jobs = []
        session.remote_jobs = []
        session.last_date_posted = payload.date_posted

        search_tool = _make_search_tool(session)
        search_agent = create_agent(
            model=base_agent.llm,
            tools=[search_tool],
            system_prompt=API_SEARCH_SYSTEM_PROMPT,
        )

        city_part = payload.city.strip() if payload.city else ""
        emp_part = ", ".join(payload.job_types) if payload.job_types else "Any"
        prompt = (
            f"Search parameters:\n"
            f"- query: {payload.query}\n"
            f"- pakistan_city: {city_part or 'None'}\n"
            f"- date_posted: {payload.date_posted}\n"
            f"- job_types: {emp_part}\n"
            f"- location_mode: {payload.location_mode}\n"
            "Execute search_jobs calls now."
        )

        try:
            search_agent.invoke(
                {"messages": [HumanMessage(content=prompt)]},
                config={"recursion_limit": 20},
            )
        except Exception as exc:
            if session.last_upstream_error and not (
                session.pakistan_jobs or session.remote_jobs
            ):
                status_code, code, message = session.last_upstream_error
                raise ApiError(status_code, code, message) from exc
            raise _map_upstream_exception(exc) from exc

        if session.last_upstream_error and not (
            session.pakistan_jobs or session.remote_jobs
        ):
            status_code, code, message = session.last_upstream_error
            raise ApiError(status_code, code, message)

        return {
            "session_id": session.session_id,
            "date_posted": session.last_date_posted,
            "pakistan_jobs": session.pakistan_jobs,
            "remote_jobs": session.remote_jobs,
        }


@app.post("/api/refine")
def refine_endpoint(payload: RefineRequest) -> dict:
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
            }

        instruction = payload.instruction.strip()
        if not instruction:
            raise ApiError(
                400,
                "EMPTY_REFINEMENT",
                "Enter a refinement instruction before updating results.",
            )

        filter_tool = _make_filter_tool(session)
        refine_agent = create_agent(
            model=base_agent.llm,
            tools=[filter_tool],
            system_prompt=API_REFINE_SYSTEM_PROMPT,
        )

        try:
            refine_agent.invoke(
                {
                    "messages": [
                        HumanMessage(
                            content=f"Apply this refinement to the current jobs: {instruction}"
                        )
                    ]
                },
                config={"recursion_limit": 10},
            )
        except Exception as exc:
            raise _map_upstream_exception(exc) from exc

        return {
            "session_id": session.session_id,
            "date_posted": session.last_date_posted,
            "pakistan_jobs": session.pakistan_jobs,
            "remote_jobs": session.remote_jobs,
        }


@app.post("/api/reset")
def reset_endpoint(payload: ResetRequest) -> dict:
    sid = (payload.session_id or "").strip()
    if not sid:
        new_session = _get_or_create_session(None)
        return {"session_id": new_session.session_id, "status": "reset"}

    with _sessions_lock:
        session = _sessions.get(sid)
        if session is None:
            session = SessionState(session_id=sid)
            _sessions[sid] = session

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
