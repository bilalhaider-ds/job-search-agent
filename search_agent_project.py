import json
import os
import threading
import time
from typing import Literal

import requests
from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain.tools import tool
from langchain_core.messages import AIMessage, HumanMessage
from langchain_openai import ChatOpenAI

load_dotenv()

JSEARCH_API_KEY = os.getenv("JSEARCH_API_KEY")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")
# [VERIFY] Confirm tool-calling reliability for your chosen OpenRouter model
LLM_MODEL = os.getenv("LLM_MODEL", "nvidia/nemotron-3.5-lightning:free")

if not JSEARCH_API_KEY:
    raise ValueError("JSEARCH_API_KEY is missing in the .env file.")
if not OPENROUTER_API_KEY:
    raise ValueError("OPENROUTER_API_KEY is missing in the .env file.")

# [VERIFY] Confirm exact JSearch endpoint URL and query params in OpenWebNinja docs
JSEARCH_URL = "https://api.openwebninja.com/jsearch/search"

# Runtime guardrails and session state
MAX_CALLS_PER_TURN = 8
MAX_RETRIES = 1
REQUEST_TIMEOUT_SECONDS = 15
JSEARCH_MIN_INTERVAL_SECONDS = 1.25
DEFAULT_NUM_RESULTS = 25
MAX_NUM_RESULTS = 30
_turn_call_count = 0
_query_cache: dict[tuple, str] = {}
_session_seen_links: set[str] = set()
_jsearch_rate_lock = threading.Lock()
_last_jsearch_call_at = 0.0


def _reset_turn_state() -> None:
    """Reset per-turn API call budget."""
    global _turn_call_count
    _turn_call_count = 0


def _format_salary(job: dict) -> str:
    """Format salary range if available in the API response."""
    salary_str = (job.get("job_salary_string") or "").strip()
    if salary_str:
        return salary_str

    min_sal = job.get("job_min_salary")
    max_sal = job.get("job_max_salary")
    single_sal = job.get("job_salary")
    currency = job.get("job_salary_currency") or ""
    period = job.get("job_salary_period") or ""

    if min_sal is not None and max_sal is not None:
        return f"{currency} {min_sal:,} - {max_sal:,} {period}".strip()
    if min_sal is not None:
        return f"From {currency} {min_sal:,} {period}".strip()
    if max_sal is not None:
        return f"Up to {currency} {max_sal:,} {period}".strip()
    if single_sal is not None:
        if isinstance(single_sal, (int, float)):
            return f"{currency} {single_sal:,} {period}".strip()
        return str(single_sal)
    return "Not specified"


def _pace_jsearch_request() -> None:
    """Enforce >= JSEARCH_MIN_INTERVAL_SECONDS spacing across concurrent server requests."""
    global _last_jsearch_call_at
    with _jsearch_rate_lock:
        now = time.monotonic()
        elapsed = now - _last_jsearch_call_at
        if elapsed < JSEARCH_MIN_INTERVAL_SECONDS:
            time.sleep(JSEARCH_MIN_INTERVAL_SECONDS - elapsed)
        _last_jsearch_call_at = time.monotonic()


def _request_with_retry(url: str, headers: dict, params: dict) -> requests.Response:
    """Perform paced GET request with backoff for transient 429/5xx failures."""
    last_exc: Exception | None = None
    for attempt in range(MAX_RETRIES + 1):
        try:
            _pace_jsearch_request()
            response = requests.get(url, headers=headers, params=params, timeout=REQUEST_TIMEOUT_SECONDS)
            if response.status_code in {429, 500, 502, 503, 504} and attempt < MAX_RETRIES:
                wait_seconds = 2.5 if response.status_code == 429 else 1.5
                print(f"[Retry] HTTP {response.status_code}. Retrying in {wait_seconds}s...")
                time.sleep(wait_seconds)
                continue
            return response
        except requests.RequestException as exc:
            last_exc = exc
            if attempt < MAX_RETRIES:
                wait_seconds = 1.5
                print(f"[Retry] Network error. Retrying in {wait_seconds}s...")
                time.sleep(wait_seconds)
            else:
                raise
    raise RuntimeError(f"Request failed after retries: {last_exc}")


@tool
def search_jobs(
    query: str,
    country: str | None = None,
    remote_only: bool = False,
    employment_type: Literal["FULLTIME", "CONTRACTOR", "PARTTIME", "INTERN"] | None = None,
    date_posted: Literal["all", "today", "3days", "week", "month"] = "week",
    num_results: int = DEFAULT_NUM_RESULTS,
) -> str:
    """
    Search tech jobs across any field, location, or remote setup.

    Args:
        query: A single focused tech role query with optional single seniority or stack
               (e.g., 'Junior Python Developer', 'Python Developer', 'DevOps Engineer').
               Do NOT pack multiple roles or seniority labels (e.g. 'Junior Mid') into one query.
        country: Optional 2-letter ISO country code (e.g., 'pk', 'us', 'gb', 'ae', 'ca')
                 or 'all' for global searches. Leave as None if unspecified.
        remote_only: Set True when the user wants remote / work-from-home roles.
        employment_type: Optional filter: 'FULLTIME', 'CONTRACTOR', 'PARTTIME', or 'INTERN'.
        date_posted: Recency filter ('all', 'today', '3days', 'week', 'month').
        num_results: Max jobs to return for this call (1 to 30; default 25 for 20-30 jobs).
    """
    global _turn_call_count

    if _turn_call_count >= MAX_CALLS_PER_TURN:
        return json.dumps(
            {
                "error": (
                    f"Tool call limit reached ({MAX_CALLS_PER_TURN} calls per turn). "
                    "Summarize the jobs already collected."
                )
            }
        )

    num_results = max(1, min(num_results, MAX_NUM_RESULTS))
    num_pages = max(1, min(3, (num_results + 9) // 10))
    search_query = query.strip()

    if remote_only and "remote" not in search_query.lower():
        search_query = f"{search_query} remote"

    norm_country = country.lower().strip() if country else None
    if norm_country in {"none", "null", "n/a", ""}:
        norm_country = None
    elif norm_country in {"worldwide", "global", "anywhere"}:
        norm_country = "all"
    cache_key = (search_query.lower(), norm_country, remote_only, employment_type, date_posted, num_results)

    if cache_key in _query_cache:
        print(f"[Cache Hit] search_jobs(query='{search_query}', country={norm_country}, remote={remote_only})")
        return _query_cache[cache_key]

    _turn_call_count += 1
    print(
        f"[Tool Call {_turn_call_count}/{MAX_CALLS_PER_TURN}] "
        f"search_jobs(query='{search_query}', country={norm_country}, "
        f"remote_only={remote_only}, employment_type={employment_type}, "
        f"date_posted='{date_posted}', num_results={num_results}, num_pages={num_pages})"
    )

    headers = {"X-Api-Key": JSEARCH_API_KEY}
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
        response = _request_with_retry(JSEARCH_URL, headers=headers, params=params)
        if not response.ok:
            return json.dumps(
                {
                    "error": f"JSearch API failed with status {response.status_code}",
                    "details": response.text[:300],
                }
            )
        payload = response.json()
    except requests.RequestException as exc:
        return json.dumps({"error": f"Network/request error: {exc}"})

    raw_jobs = payload.get("data", [])[:num_results]
    if not raw_jobs:
        empty_result = json.dumps(
            {
                "message": (
                    f"No jobs found for query='{search_query}', "
                    f"country={norm_country}, remote_only={remote_only}, date_posted={date_posted}."
                )
            }
        )
        _query_cache[cache_key] = empty_result
        return empty_result

    cleaned_jobs = []
    for job in raw_jobs:
        raw_link = (job.get("job_apply_link") or "").strip()
        apply_link = raw_link if raw_link.startswith(("http://", "https://")) else "Not specified"

        if apply_link != "Not specified" and apply_link in _session_seen_links:
            continue
        if apply_link != "Not specified":
            _session_seen_links.add(apply_link)

        city = job.get("job_city") or ""
        state = job.get("job_state") or ""
        job_country = job.get("job_country") or ""
        location_parts = [p for p in (city, state, job_country) if p]
        location = ", ".join(location_parts) if location_parts else (job.get("job_location") or "Not specified")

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

        cleaned_jobs.append(
            {
                "job_title": job.get("job_title") or "Not specified",
                "company_name": job.get("employer_name") or "Not specified",
                "location": location,
                "work_mode": work_mode,
                "job_type": job_type,
                "salary": _format_salary(job),
                "posted_time": (
                    job.get("job_posted_at")
                    or job.get("job_posted_at_datetime_utc")
                    or "Not specified"
                ),
                "source": job.get("job_publisher") or "Not specified",
                "apply_link": apply_link,
            }
        )

    serialized = json.dumps(cleaned_jobs, ensure_ascii=False)
    _query_cache[cache_key] = serialized
    return serialized


SYSTEM_PROMPT = """
You are a universal Tech Job Search Assistant covering ALL technology domains:
- Software Engineering (Backend, Frontend, Full-Stack, Mobile, Systems, Embedded)
- Data & AI (Data Science, Data Analysis, Data Engineering, AI/ML, GenAI/LLM, MLOps)
- Cloud & Infrastructure (Cloud Engineer, DevOps, SRE, Platform Engineering, SysAdmin)
- Cybersecurity (SOC Analyst, Pentester, DevSecOps, Cloud Security, GRC)
- QA, Product & Specialized Tech (QA Automation, UI/UX, Blockchain/Web3, Game Dev, ERP/SAP)

Intake & Clarification Rules (FOLLOW STRICTLY):
1. Do NOT call `search_jobs` if the user has NOT specified a tech field/role yet (for example: "hi", "find me jobs", "tech jobs").
2. When critical details are missing, ask a brief, structured set of questions first:
   - Target tech field or role(s) (e.g., Python Backend, Data Science, DevOps, Cybersecurity)
   - Experience level or job type (Intern, Junior/Fresh Grad, Mid, Senior, Contract)
   - Any specific Pakistani city for physical/on-site roles (default is all Pakistan for physical + Worldwide for remote)
3. If the user already provides at least a clear tech field/role, proceed directly to `search_jobs` using sensible defaults instead of asking unnecessary follow-ups.

Search & Grounding Rules:
4. Split multi-role requests into separate focused `search_jobs` calls, and do NOT combine multiple seniority levels into one query string (e.g., use `'Python Developer'` instead of `'Python Developer Junior Mid'`).
5. Default Dual-Mode Location & Remote Strategy (UNLESS user explicitly asks for only one mode or another country):
   - Always search BOTH:
     a) Physical / On-site & Hybrid jobs in Pakistan: call `search_jobs` with `country="pk"`, `remote_only=False` (include any requested Pakistani city like Lahore, Karachi, Islamabad in `query`).
     b) Remote jobs worldwide ("har jaga"): call `search_jobs` with `remote_only=True` across multiple global regions — e.g., `country="all"` (Global/US), `country="gb"` (UK/Europe), and `country="ae"` (UAE/Middle East) (and optionally `country="ca"` or `country="pk"`).
   - If the user explicitly specifies only remote OR only a specific country/city, follow their explicit preference.
6. Fallback Strategy:
   - If `date_posted='today'` returns no jobs, retry once with `date_posted='week'`.
   - For Pakistan (`country="pk"`), if `date_posted='week'` returns fewer than 5 jobs or is empty, retry with `date_posted='month'`.
   - If still empty, retry with `date_posted='month'` or slightly broader role keywords.
7. Strict Grounding:
   - ONLY list jobs actually returned by `search_jobs`.
   - NEVER fabricate job titles, companies, salaries, or apply links.
8. Output Format:
   - Separate results into two clear sections when both modes are searched:
     1) **Physical / On-Site & Hybrid Jobs in Pakistan**
     2) **Remote Jobs (Worldwide)**
   - Format cleanly for terminal reading using numbered list blocks — DO NOT use Markdown tables.
   - List ALL returned jobs (do not arbitrarily truncate to 5) unless the user requested fewer.
   - Include: Job Title, Company, Location, Work Mode, Job Type, Salary, Posted Time, Source, and Apply Link.
"""

llm = ChatOpenAI(
    model=LLM_MODEL,
    base_url="https://openrouter.ai/api/v1",
    api_key=OPENROUTER_API_KEY,
    temperature=0,
)

agent = create_agent(
    model=llm,
    tools=[search_jobs],
    system_prompt=SYSTEM_PROMPT,
)


def trim_history(messages: list, max_messages: int = 12) -> list:
    """Keep recent conversation turns without orphaning tool messages."""
    if len(messages) <= max_messages:
        return messages
    trimmed = messages[-max_messages:]
    for idx, msg in enumerate(trimmed):
        if isinstance(msg, HumanMessage):
            return trimmed[idx:]
    for idx in range(len(messages) - 1, -1, -1):
        if isinstance(messages[idx], HumanMessage):
            return messages[idx:]
    return trimmed


def main() -> None:
    print("Universal Tech Job Search Agent (type 'reset' for a new search, 'exit' to quit)\n")

    # Start by asking the user's preferences upfront
    opening_question = (
        "Hi! Before I search, tell me:\n"
        "1. Which tech field or role(s) are you looking for? (e.g., Data Science, AI/ML, Backend, DevOps, Cybersecurity)\n"
        "2. Experience level / job type? (Intern, Junior, Mid, Senior, Full-time, Contract)\n"
        "3. Specific Pakistani city for physical jobs (e.g., Lahore, Karachi, Islamabad), or all Pakistan (physical) + Worldwide (remote)?"
    )
    print(f"Agent > {opening_question}\n")

    chat_history: list = [AIMessage(content=opening_question)]

    while True:
        user_input = input("You > ").strip()
        if not user_input:
            continue
        if user_input.lower() in {"exit", "quit", "q"}:
            break
        if user_input.lower() == "reset":
            _session_seen_links.clear()
            _query_cache.clear()
            chat_history = [AIMessage(content=opening_question)]
            print(f"\nSession reset.\nAgent > {opening_question}\n")
            continue

        _reset_turn_state()
        chat_history.append(HumanMessage(content=user_input))

        try:
            result = agent.invoke(
                {"messages": chat_history},
                config={"recursion_limit": 20},
            )
            # Keep only recent clean conversation messages for the next turn
            chat_history = trim_history(result["messages"], max_messages=12)
            final_output = result["messages"][-1].content

            print(f"\nAgent >\n{final_output}\n")
        except Exception as exc:
            print(f"Agent execution error: {exc}\n")


if __name__ == "__main__":
    main()