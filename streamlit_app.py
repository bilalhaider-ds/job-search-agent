import hmac
import os
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(
    page_title="RoleBridge — Local tech. Global remote.",
    page_icon="💼",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Sync Streamlit Community Cloud secrets into os.environ before importing agent modules
_SECRET_KEYS = (
    "JSEARCH_API_KEY",
    "OPENROUTER_API_KEY",
    "LLM_MODEL",
    "LLM_FALLBACK_MODEL",
    "OWNER_PASSKEY",
    "DAILY_SEARCH_LIMIT",
    "DAILY_REFINE_LIMIT",
    "QUOTA_DB_PATH",
)
try:
    for _key in _SECRET_KEYS:
        if _key in st.secrets and not os.environ.get(_key):
            os.environ[_key] = str(st.secrets[_key])
except Exception:
    pass

_missing_keys = [
    k for k in ("JSEARCH_API_KEY", "OPENROUTER_API_KEY") if not os.environ.get(k)
]
if _missing_keys:
    st.title("RoleBridge")
    st.error(
        f"Missing required configuration: {', '.join(_missing_keys)}. "
        "Add them to `.env` locally or to App Secrets in Streamlit Community Cloud."
    )
    st.stop()

import api_server  # noqa: E402
import search_agent_project as base_agent  # noqa: E402

COMPONENT_DIR = Path(__file__).resolve().parent / "streamlit_component"
if not (COMPONENT_DIR / "index.html").is_file():
    st.error(
        "Built RoleBridge frontend bundle is missing (`streamlit_component/index.html`). "
        "Run `cd frontend && npm run build:streamlit`."
    )
    st.stop()

_rolebridge_component = components.declare_component(
    "rolebridge_ui",
    path=COMPONENT_DIR,
)


def _inject_fullbleed_shell_css() -> None:
    st.markdown(
        """
        <style>
          #MainMenu, footer, [data-testid="stToolbar"], [data-testid="stDecoration"],
          [data-testid="collapsedControl"], header[data-testid="stHeader"] {
            display: none !important;
            height: 0 !important;
            min-height: 0 !important;
          }
          .stApp {
            background-color: #f3f4f6 !important;
          }
          @media (prefers-color-scheme: dark) {
            .stApp {
              background-color: #0d0e11 !important;
            }
          }
          .block-container {
            max-width: 100% !important;
            width: 100% !important;
            padding: 0 !important;
            margin: 0 !important;
          }
          [data-testid="stMainBlockContainer"],
          [data-testid="stVerticalBlock"],
          [data-testid="stElementContainer"] {
            gap: 0 !important;
            margin: 0 !important;
            padding: 0 !important;
          }
          iframe[data-testid="stCustomComponentV1"] {
            display: block !important;
            width: 100% !important;
            border: none !important;
            margin: 0 !important;
            padding: 0 !important;
          }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _get_client_key() -> str:
    if "rb_client_key" not in st.session_state:
        client_id = None
        try:
            headers = st.context.headers
            forwarded = (headers.get("X-Forwarded-For") or "").strip()
            if forwarded and api_server.TRUST_PROXY:
                client_id = forwarded.split(",")[0].strip()
        except Exception:
            client_id = None
        st.session_state["rb_client_key"] = client_id or f"st-{uuid.uuid4().hex[:16]}"
    return st.session_state["rb_client_key"]


def _init_state() -> None:
    if "rb_session" not in st.session_state:
        st.session_state["rb_session"] = api_server.SessionState(
            session_id=str(uuid.uuid4())
        )
    st.session_state.setdefault("rb_has_searched", False)
    st.session_state.setdefault("rb_is_owner", False)
    st.session_state.setdefault("rb_last_req_id", None)
    st.session_state.setdefault("rb_last_result", None)


def _build_quota_payload(client_key: str, is_owner: bool) -> dict[str, Any]:
    if is_owner:
        return {
            "unlimited": True,
            "limit": None,
            "used": 0,
            "remaining": None,
            "resets_at": None,
        }
    usage_date, resets_at, _ = api_server._utc_day_window()
    used, _ = api_server._read_usage_counts(client_key, usage_date)
    limit = api_server.DAILY_SEARCH_LIMIT
    return {
        "unlimited": False,
        "limit": limit,
        "used": used,
        "remaining": max(0, limit - used),
        "resets_at": resets_at,
    }


def _handle_unlock(client_key: str, passkey: str) -> tuple[bool, str | None, str | None]:
    if not api_server.OWNER_PASSKEY:
        return False, "OWNER_UNLOCK_DISABLED", "Owner unlock is not configured on the server."

    if not passkey.strip():
        return False, "INVALID_PASSKEY", "Enter your owner passkey."

    now_utc = datetime.now(timezone.utc)
    with api_server._quota_db_lock:
        api_server._init_quota_db(api_server.QUOTA_DB_PATH)
        with sqlite3.connect(api_server.QUOTA_DB_PATH) as conn:
            row = conn.execute(
                "SELECT failed_count, locked_until FROM unlock_attempts WHERE client_key = ?",
                (client_key,),
            ).fetchone()
            failed_count = int(row[0]) if row else 0
            locked_dt = api_server._parse_iso_utc(row[1]) if row else None

            if (
                failed_count >= api_server.UNLOCK_MAX_FAILURES
                and locked_dt
                and locked_dt > now_utc
            ):
                return (
                    False,
                    "UNLOCK_RATE_LIMITED",
                    "Too many failed unlock attempts. Try again later.",
                )

            if locked_dt and locked_dt <= now_utc:
                failed_count = 0

            is_match = hmac.compare_digest(
                passkey.encode("utf-8"),
                api_server.OWNER_PASSKEY.encode("utf-8"),
            )
            if not is_match:
                new_failed = failed_count + 1
                new_locked = (
                    (now_utc + timedelta(minutes=api_server.UNLOCK_LOCK_MINUTES))
                    .isoformat()
                    .replace("+00:00", "Z")
                    if new_failed >= api_server.UNLOCK_MAX_FAILURES
                    else None
                )
                conn.execute(
                    """
                    INSERT INTO unlock_attempts (client_key, failed_count, locked_until)
                    VALUES (?, ?, ?)
                    ON CONFLICT(client_key)
                    DO UPDATE SET failed_count = excluded.failed_count, locked_until = excluded.locked_until
                    """,
                    (client_key, new_failed, new_locked),
                )
                conn.commit()
                return False, "INVALID_PASSKEY", "Invalid passkey."

            conn.execute("DELETE FROM unlock_attempts WHERE client_key = ?", (client_key,))
            conn.commit()

    st.session_state["rb_is_owner"] = True
    return True, None, None


def _process_component_action(action_msg: dict[str, Any]) -> dict[str, Any]:
    req_id = str(action_msg.get("reqId") or "")
    action = str(action_msg.get("action") or "")
    payload = action_msg.get("payload") or {}
    if not isinstance(payload, dict):
        payload = {}

    client_key = _get_client_key()
    is_owner = bool(st.session_state["rb_is_owner"])
    session: api_server.SessionState = st.session_state["rb_session"]

    if action == "quota":
        return {
            "reqId": req_id,
            "ok": True,
            "action": "quota",
            "quota": _build_quota_payload(client_key, is_owner),
        }

    if action == "logout":
        st.session_state["rb_is_owner"] = False
        return {
            "reqId": req_id,
            "ok": True,
            "action": "logout",
            "unlimited": False,
            "quota": _build_quota_payload(client_key, False),
        }

    if action == "unlock":
        ok, code, msg = _handle_unlock(client_key, str(payload.get("passkey") or ""))
        owner_now = bool(st.session_state["rb_is_owner"])
        return {
            "reqId": req_id,
            "ok": ok,
            "action": "unlock",
            "code": code,
            "message": msg,
            "unlimited": owner_now,
            "quota": _build_quota_payload(client_key, owner_now),
        }

    if action == "reset_all":
        session = api_server.SessionState(session_id=str(uuid.uuid4()))
        st.session_state["rb_session"] = session
        st.session_state["rb_has_searched"] = False
        return {
            "reqId": req_id,
            "ok": True,
            "action": "reset_all",
            "quota": _build_quota_payload(client_key, is_owner),
        }

    if action == "search":
        query = str(payload.get("query") or "").strip()[:200]
        city_raw = payload.get("city")
        city = str(city_raw).strip()[:100] if city_raw else ""
        date_posted = str(payload.get("date_posted") or "week")
        if date_posted not in {"today", "3days", "week", "month", "all"}:
            date_posted = "week"
        location_mode = (
            "remote_only" if payload.get("location_mode") == "remote_only" else "dual"
        )
        raw_types = payload.get("job_types")
        job_types = (
            [str(t) for t in raw_types if t in {"FULLTIME", "CONTRACTOR", "PARTTIME", "INTERN"}]
            if isinstance(raw_types, list)
            else []
        )

        if not query:
            return {
                "reqId": req_id,
                "ok": False,
                "action": "search",
                "code": "MISSING_QUERY",
                "message": "Please enter a role, stack, or keyword before searching.",
                "quota": _build_quota_payload(client_key, is_owner),
            }

        usage_date, _, _ = api_server._utc_day_window()
        quota_before = _build_quota_payload(client_key, is_owner)
        if not is_owner and quota_before["used"] >= api_server.DAILY_SEARCH_LIMIT:
            return {
                "reqId": req_id,
                "ok": False,
                "action": "search",
                "code": "DAILY_QUOTA_EXCEEDED",
                "message": (
                    f"Daily search limit reached ({quota_before['used']}/{api_server.DAILY_SEARCH_LIMIT} used). "
                    "Your quota resets at 00:00 UTC."
                ),
                "quota": quota_before,
            }

        emp_type = job_types[0] if len(job_types) == 1 else None
        session.turn_call_count = 0
        session.last_upstream_error = None
        session.raw_pakistan_jobs = []
        session.raw_remote_jobs = []
        session.pakistan_jobs = []
        session.remote_jobs = []
        session.last_date_posted = date_posted

        pk_query = f"{query} {city}".strip() if city else query
        made_external_call = False

        if location_mode == "dual":
            _, called = api_server._fetch_jsearch_for_session(
                session,
                query=pk_query,
                country="pk",
                remote_only=False,
                employment_type=emp_type,
                date_posted=date_posted,
            )
            made_external_call = made_external_call or called

            if date_posted == "today" and len(session.pakistan_jobs) == 0:
                _, called = api_server._fetch_jsearch_for_session(
                    session,
                    query=pk_query,
                    country="pk",
                    remote_only=False,
                    employment_type=emp_type,
                    date_posted="week",
                )
                made_external_call = made_external_call or called

            if date_posted in {"today", "week"} and len(session.pakistan_jobs) < 5:
                _, called = api_server._fetch_jsearch_for_session(
                    session,
                    query=pk_query,
                    country="pk",
                    remote_only=False,
                    employment_type=emp_type,
                    date_posted="month",
                )
                made_external_call = made_external_call or called

        _, called = api_server._fetch_jsearch_for_session(
            session,
            query=query,
            country="all",
            remote_only=True,
            employment_type=emp_type,
            date_posted=date_posted,
        )
        made_external_call = made_external_call or called

        if (
            location_mode == "remote_only"
            and date_posted == "today"
            and len(session.remote_jobs) == 0
        ):
            _, called = api_server._fetch_jsearch_for_session(
                session,
                query=query,
                country="all",
                remote_only=True,
                employment_type=emp_type,
                date_posted="week",
            )
            made_external_call = made_external_call or called

        if (
            location_mode == "remote_only"
            and date_posted in {"today", "week"}
            and len(session.remote_jobs) == 0
        ):
            _, called = api_server._fetch_jsearch_for_session(
                session,
                query=query,
                country="all",
                remote_only=True,
                employment_type=emp_type,
                date_posted="month",
            )
            made_external_call = made_external_call or called

        if (
            len(session.remote_jobs) < 10
            and session.turn_call_count < base_agent.MAX_CALLS_PER_TURN
        ):
            _, called = api_server._fetch_jsearch_for_session(
                session,
                query=query,
                country="gb",
                remote_only=True,
                employment_type=emp_type,
                date_posted=date_posted,
            )
            made_external_call = made_external_call or called

        if session.last_upstream_error and not (
            session.pakistan_jobs or session.remote_jobs
        ):
            status_code, err_code, message = session.last_upstream_error
            return {
                "reqId": req_id,
                "ok": False,
                "action": "search",
                "code": err_code or ("JSEARCH_RATE_LIMITED" if status_code == 429 else "UPSTREAM_ERROR"),
                "message": message,
                "quota": _build_quota_payload(client_key, is_owner),
            }

        if not is_owner and made_external_call:
            api_server._increment_usage_count(client_key, usage_date, "search_count")

        st.session_state["rb_has_searched"] = True
        return {
            "reqId": req_id,
            "ok": True,
            "action": "search",
            "datePosted": session.last_date_posted,
            "pakistanJobs": session.pakistan_jobs,
            "remoteJobs": session.remote_jobs,
            "quota": _build_quota_payload(client_key, is_owner),
        }

    if action == "refine":
        reset_filters = bool(payload.get("reset_filters"))
        instruction = str(payload.get("instruction") or "").strip()[:500]

        if reset_filters:
            session.pakistan_jobs = list(session.raw_pakistan_jobs)
            session.remote_jobs = list(session.raw_remote_jobs)
            return {
                "reqId": req_id,
                "ok": True,
                "action": "refine",
                "datePosted": session.last_date_posted,
                "pakistanJobs": session.pakistan_jobs,
                "remoteJobs": session.remote_jobs,
                "quota": _build_quota_payload(client_key, is_owner),
            }

        if not instruction:
            return {
                "reqId": req_id,
                "ok": False,
                "action": "refine",
                "code": "MISSING_INSTRUCTION",
                "message": "Enter a refinement instruction first.",
                "quota": _build_quota_payload(client_key, is_owner),
            }

        if not session.raw_pakistan_jobs and not session.raw_remote_jobs:
            return {
                "reqId": req_id,
                "ok": False,
                "action": "refine",
                "code": "NO_ACTIVE_RESULTS",
                "message": "Run a job search before applying refinements.",
                "quota": _build_quota_payload(client_key, is_owner),
            }

        usage_date, _, _ = api_server._utc_day_window()
        _, refine_used = api_server._read_usage_counts(client_key, usage_date)
        if not is_owner and refine_used >= api_server.DAILY_REFINE_LIMIT:
            return {
                "reqId": req_id,
                "ok": False,
                "action": "refine",
                "code": "DAILY_REFINE_QUOTA_EXCEEDED",
                "message": (
                    f"Daily refinement limit reached ({refine_used}/{api_server.DAILY_REFINE_LIMIT} used). "
                    "Your quota resets at 00:00 UTC."
                ),
                "quota": _build_quota_payload(client_key, is_owner),
            }

        try:
            api_server._invoke_refine_with_retry(session, instruction)
        except api_server.ApiError as exc:
            return {
                "reqId": req_id,
                "ok": False,
                "action": "refine",
                "code": exc.code,
                "message": exc.message,
                "quota": _build_quota_payload(client_key, is_owner),
            }

        if not is_owner:
            api_server._increment_usage_count(client_key, usage_date, "refine_count")

        return {
            "reqId": req_id,
            "ok": True,
            "action": "refine",
            "datePosted": session.last_date_posted,
            "pakistanJobs": session.pakistan_jobs,
            "remoteJobs": session.remote_jobs,
            "quota": _build_quota_payload(client_key, is_owner),
        }

    return {
        "reqId": req_id,
        "ok": False,
        "action": action,
        "code": "UNKNOWN_ACTION",
        "message": "Unsupported action.",
        "quota": _build_quota_payload(client_key, is_owner),
    }


def main() -> None:
    _init_state()
    _inject_fullbleed_shell_css()

    client_key = _get_client_key()
    is_owner = bool(st.session_state["rb_is_owner"])
    session: api_server.SessionState = st.session_state["rb_session"]

    initial_state = {
        "quota": _build_quota_payload(client_key, is_owner),
        "hasSearched": bool(st.session_state["rb_has_searched"]),
        "datePosted": session.last_date_posted,
        "pakistanJobs": session.pakistan_jobs,
        "remoteJobs": session.remote_jobs,
        "lastResult": st.session_state["rb_last_result"],
    }

    action_msg = _rolebridge_component(
        state=initial_state,
        height=820,
        key="rb_app_component",
        default=None,
    )

    if isinstance(action_msg, dict) and action_msg.get("reqId"):
        req_id = str(action_msg["reqId"])
        if req_id != st.session_state["rb_last_req_id"]:
            st.session_state["rb_last_req_id"] = req_id
            st.session_state["rb_last_result"] = _process_component_action(action_msg)
            st.rerun()


if __name__ == "__main__":
    main()
