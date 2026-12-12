import hmac
import os
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

import streamlit as st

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

# Guard missing API keys cleanly instead of crashing on Streamlit Cloud before secrets are added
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

PAGE_SIZE = 24
QUICK_ROLES = [
    "Python Developer",
    "Data Scientist",
    "DevOps Engineer",
    "Full-Stack Engineer",
    "Cybersecurity",
]
RECENCY_OPTIONS = {
    "today": "Past 24 hours",
    "3days": "Past 3 days",
    "week": "Past 7 days",
    "month": "Past 30 days",
    "all": "All time",
}
JOB_TYPE_LABELS = {
    "FULLTIME": "Full-time",
    "CONTRACTOR": "Contract",
    "PARTTIME": "Part-time",
    "INTERN": "Intern",
}


def _safe_http_url(url: str) -> bool:
    stripped = (url or "").strip().lower()
    return stripped.startswith(("http://", "https://"))


def _stable_job_id(job: dict[str, str]) -> str:
    link = (job.get("apply_link") or "").strip()
    if _safe_http_url(link):
        return link
    return f"{job.get('job_title', '')}::{job.get('company_name', '')}::{job.get('location', '')}::{job.get('posted_time', '')}"


def _format_job_type(raw: str) -> str:
    upper = (raw or "").strip().upper()
    if not upper or upper == "NOT SPECIFIED":
        return "Unspecified"
    for code, label in JOB_TYPE_LABELS.items():
        if code in upper:
            return label
    return raw.strip()


def _format_work_mode(raw: str) -> str:
    lower = (raw or "").strip().lower()
    if not lower or lower == "not specified":
        return "Unspecified"
    if "remote" in lower:
        return "Remote"
    if "hybrid" in lower or "on-site" in lower or "onsite" in lower:
        return "Hybrid / On-site"
    return raw.strip()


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
    st.session_state.setdefault("rb_query", "")
    st.session_state.setdefault("rb_city", "")
    st.session_state.setdefault("rb_date_posted", "week")
    st.session_state.setdefault("rb_location_mode", "dual")
    st.session_state.setdefault("rb_job_types", [])
    st.session_state.setdefault("rb_has_searched", False)
    st.session_state.setdefault("rb_error", None)
    st.session_state.setdefault("rb_refinements", [])
    st.session_state.setdefault("rb_saved_jobs", {})
    st.session_state.setdefault("rb_visible_pk", PAGE_SIZE)
    st.session_state.setdefault("rb_visible_remote", PAGE_SIZE)
    st.session_state.setdefault("rb_visible_saved", PAGE_SIZE)
    st.session_state.setdefault("rb_is_owner", False)
    st.session_state.setdefault("rb_unlock_error", None)


def _fill_role_callback(role: str) -> None:
    st.session_state["rb_query"] = role
    st.session_state["rb_error"] = None


def _reset_all_callback() -> None:
    st.session_state["rb_session"] = api_server.SessionState(
        session_id=str(uuid.uuid4())
    )
    st.session_state["rb_query"] = ""
    st.session_state["rb_city"] = ""
    st.session_state["rb_date_posted"] = "week"
    st.session_state["rb_location_mode"] = "dual"
    st.session_state["rb_job_types"] = []
    st.session_state["rb_has_searched"] = False
    st.session_state["rb_error"] = None
    st.session_state["rb_refinements"] = []
    st.session_state["rb_visible_pk"] = PAGE_SIZE
    st.session_state["rb_visible_remote"] = PAGE_SIZE
    st.session_state["rb_visible_saved"] = PAGE_SIZE


def _attempt_owner_unlock(passkey: str) -> None:
    if not api_server.OWNER_PASSKEY:
        st.session_state["rb_unlock_error"] = "Owner unlock is not configured on the server."
        return

    client_key = _get_client_key()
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

            if failed_count >= api_server.UNLOCK_MAX_FAILURES and locked_dt and locked_dt > now_utc:
                st.session_state["rb_unlock_error"] = (
                    "Too many failed unlock attempts. Try again later."
                )
                return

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
                st.session_state["rb_unlock_error"] = "Invalid passkey."
                return

            conn.execute("DELETE FROM unlock_attempts WHERE client_key = ?", (client_key,))
            conn.commit()

    st.session_state["rb_is_owner"] = True
    st.session_state["rb_unlock_error"] = None


def _execute_search() -> None:
    query = st.session_state["rb_query"].strip()
    if not query:
        st.session_state["rb_error"] = "Please enter a role, stack, or keyword before searching."
        return

    is_owner = bool(st.session_state["rb_is_owner"])
    client_key = _get_client_key()
    usage_date, _, _ = api_server._utc_day_window()
    search_used, _ = api_server._read_usage_counts(client_key, usage_date)

    if not is_owner and search_used >= api_server.DAILY_SEARCH_LIMIT:
        st.session_state["rb_error"] = (
            f"Daily search limit reached ({search_used}/{api_server.DAILY_SEARCH_LIMIT} used). "
            "Your quota resets at 00:00 UTC."
        )
        return

    session: api_server.SessionState = st.session_state["rb_session"]
    city = st.session_state["rb_city"].strip()
    date_posted = st.session_state["rb_date_posted"]
    location_mode = st.session_state["rb_location_mode"]
    selected_types = st.session_state["rb_job_types"]
    emp_type = selected_types[0] if len(selected_types) == 1 else None

    session.turn_call_count = 0
    session.last_upstream_error = None
    session.raw_pakistan_jobs = []
    session.raw_remote_jobs = []
    session.pakistan_jobs = []
    session.remote_jobs = []
    session.last_date_posted = date_posted

    pk_query = f"{query} {city}".strip() if city else query
    made_external_call = False

    with st.spinner("Searching Pakistan & remote listings..."):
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

        if location_mode == "remote_only" and date_posted == "today" and len(session.remote_jobs) == 0:
            _, called = api_server._fetch_jsearch_for_session(
                session,
                query=query,
                country="all",
                remote_only=True,
                employment_type=emp_type,
                date_posted="week",
            )
            made_external_call = made_external_call or called

        if location_mode == "remote_only" and date_posted in {"today", "week"} and len(session.remote_jobs) == 0:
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

    if session.last_upstream_error and not (session.pakistan_jobs or session.remote_jobs):
        _, _, message = session.last_upstream_error
        st.session_state["rb_error"] = message
        return

    if not is_owner and made_external_call:
        api_server._increment_usage_count(client_key, usage_date, "search_count")

    st.session_state["rb_has_searched"] = True
    st.session_state["rb_error"] = None
    st.session_state["rb_refinements"] = []
    st.session_state["rb_visible_pk"] = PAGE_SIZE
    st.session_state["rb_visible_remote"] = PAGE_SIZE
    st.session_state["rb_visible_saved"] = PAGE_SIZE


def _execute_refine(instruction: str) -> None:
    clean = instruction.strip()
    if not clean:
        st.session_state["rb_error"] = "Enter a refinement instruction first."
        return

    session: api_server.SessionState = st.session_state["rb_session"]
    if not session.raw_pakistan_jobs and not session.raw_remote_jobs:
        st.session_state["rb_error"] = "Run a job search before applying refinements."
        return

    is_owner = bool(st.session_state["rb_is_owner"])
    client_key = _get_client_key()
    usage_date, _, _ = api_server._utc_day_window()
    _, refine_used = api_server._read_usage_counts(client_key, usage_date)

    if not is_owner and refine_used >= api_server.DAILY_REFINE_LIMIT:
        st.session_state["rb_error"] = (
            f"Daily refinement limit reached ({refine_used}/{api_server.DAILY_REFINE_LIMIT} used). "
            "Your quota resets at 00:00 UTC."
        )
        return

    try:
        with st.spinner("Updating results..."):
            api_server._invoke_refine_with_retry(session, clean)
        if not is_owner:
            api_server._increment_usage_count(client_key, usage_date, "refine_count")
        st.session_state["rb_refinements"].append(clean)
        st.session_state["rb_error"] = None
    except api_server.ApiError as exc:
        st.session_state["rb_error"] = exc.message


def _filter_by_job_types(jobs: list[dict[str, str]], selected_types: list[str]) -> list[dict[str, str]]:
    if not selected_types:
        return jobs
    return [
        job
        for job in jobs
        if any(jt in job.get("job_type", "").upper() for jt in selected_types)
    ]


def _render_job_grid(jobs: list[dict[str, str]], tab_prefix: str, visible_key: str) -> None:
    if not jobs:
        st.info("No matching jobs in this view. Try adjusting filters or recency.")
        return

    limit = st.session_state[visible_key]
    visible_jobs = jobs[:limit]
    saved_map: dict[str, dict[str, str]] = st.session_state["rb_saved_jobs"]

    cols = st.columns(3)
    for idx, job in enumerate(visible_jobs):
        col = cols[idx % 3]
        job_id = _stable_job_id(job)
        is_saved = job_id in saved_map

        with col:
            with st.container(border=True):
                top_left, top_right = st.columns([4, 1])
                with top_left:
                    st.caption(
                        f"{job.get('company_name', 'Not specified')} · {job.get('source', 'Not specified')}"
                    )
                with top_right:
                    btn_label = "★" if is_saved else "☆"
                    if st.button(
                        btn_label,
                        key=f"save_{tab_prefix}_{idx}",
                        help="Remove from Saved" if is_saved else "Save job",
                    ):
                        if is_saved:
                            saved_map.pop(job_id, None)
                        else:
                            saved_map[job_id] = job
                        st.rerun()

                st.markdown(f"**{job.get('job_title', 'Not specified')}**")
                st.text(
                    f"{_format_work_mode(job.get('work_mode', ''))} · "
                    f"{_format_job_type(job.get('job_type', ''))}"
                )
                st.text(f"Location: {job.get('location', 'Not specified')}")
                st.text(f"Salary: {job.get('salary', 'Not specified')}")
                st.caption(f"Posted: {job.get('posted_time', 'Not specified')}")

                apply_link = job.get("apply_link", "")
                if _safe_http_url(apply_link):
                    st.link_button("Apply ↗", apply_link, use_container_width=True)
                else:
                    st.button(
                        "Link unavailable",
                        key=f"unavail_{tab_prefix}_{idx}",
                        disabled=True,
                        use_container_width=True,
                    )

    if len(jobs) > limit:
        remaining = len(jobs) - limit
        if st.button(f"Show more ({remaining} remaining)", key=f"more_{tab_prefix}"):
            st.session_state[visible_key] += PAGE_SIZE
            st.rerun()


def main() -> None:
    _init_state()

    is_owner = bool(st.session_state["rb_is_owner"])
    client_key = _get_client_key()
    usage_date, _, _ = api_server._utc_day_window()
    search_used, _ = api_server._read_usage_counts(client_key, usage_date)
    search_limit = api_server.DAILY_SEARCH_LIMIT
    remaining = max(0, search_limit - search_used)
    is_exhausted = (not is_owner) and (remaining == 0)

    # Top Header
    h_left, h_right = st.columns([5, 1])
    with h_left:
        st.button(
            "💼 RoleBridge",
            on_click=_reset_all_callback,
            type="tertiary",
            help="Go to Home",
        )
        st.caption("Local tech. Global remote.")
    with h_right:
        st.button("Reset", on_click=_reset_all_callback, use_container_width=True)

    # Sidebar (Filters, Refine, Owner Unlock)
    with st.sidebar:
        st.subheader("Filters")
        mode_choice = st.radio(
            "Location Mode",
            options=["dual", "remote_only"],
            format_func=lambda m: "PK + Remote" if m == "dual" else "Remote Only",
            key="rb_location_mode",
        )
        _ = mode_choice

        st.multiselect(
            "Job Type",
            options=list(JOB_TYPE_LABELS.keys()),
            format_func=lambda k: JOB_TYPE_LABELS[k],
            key="rb_job_types",
        )

        if st.session_state["rb_has_searched"]:
            st.divider()
            st.subheader("Refine Results")
            st.caption("Filter current listings in plain text without re-searching.")
            refine_text = st.text_area(
                "Refinement instruction",
                placeholder="e.g., Lahore only, no internships",
                label_visibility="collapsed",
                height=85,
            )
            c1, c2 = st.columns(2)
            with c1:
                if st.button("Update Results", use_container_width=True):
                    _execute_refine(refine_text)
                    st.rerun()
            with c2:
                if st.button("Clear Filters", use_container_width=True):
                    sess: api_server.SessionState = st.session_state["rb_session"]
                    sess.pakistan_jobs = list(sess.raw_pakistan_jobs)
                    sess.remote_jobs = list(sess.raw_remote_jobs)
                    st.session_state["rb_refinements"] = []
                    st.session_state["rb_job_types"] = []
                    st.session_state["rb_error"] = None
                    st.rerun()

            if st.session_state["rb_refinements"]:
                st.caption("Active refinements:")
                for ref in st.session_state["rb_refinements"]:
                    st.text(f"• {ref}")

        st.divider()
        with st.expander("Owner Access"):
            if is_owner:
                st.success("Owner mode · Unlimited")
                if st.button("Sign out", use_container_width=True):
                    st.session_state["rb_is_owner"] = False
                    st.rerun()
            else:
                with st.form("owner_unlock_form", clear_on_submit=True):
                    passkey = st.text_input("Owner passkey", type="password")
                    submitted_unlock = st.form_submit_button("Unlock", use_container_width=True)
                    if submitted_unlock:
                        if not passkey.strip():
                            st.session_state["rb_unlock_error"] = "Enter your owner passkey."
                        else:
                            _attempt_owner_unlock(passkey)
                        st.rerun()
                if st.session_state["rb_unlock_error"]:
                    st.error(st.session_state["rb_unlock_error"])

    # Search Command Bar
    has_searched = bool(st.session_state["rb_has_searched"])
    if not has_searched:
        st.markdown("## Find verified tech roles in Pakistan & remote")
        st.caption(
            "Search live on-site and hybrid roles across Pakistan alongside worldwide remote opportunities."
        )

    with st.container(border=True):
        c_role, c_city, c_recency, c_btn = st.columns([4, 2.5, 2, 1.5])
        with c_role:
            st.text_input(
                "Role or Keywords",
                key="rb_query",
                placeholder="Search roles or stack (e.g., Python Developer)",
                label_visibility="collapsed",
            )
        with c_city:
            st.text_input(
                "Pakistan City",
                key="rb_city",
                placeholder="Pakistan city (optional)",
                disabled=(st.session_state["rb_location_mode"] == "remote_only"),
                label_visibility="collapsed",
            )
        with c_recency:
            st.selectbox(
                "Recency",
                options=list(RECENCY_OPTIONS.keys()),
                format_func=lambda k: RECENCY_OPTIONS[k],
                key="rb_date_posted",
                label_visibility="collapsed",
            )
        with c_btn:
            if st.button(
                "Search",
                type="primary",
                disabled=is_exhausted,
                use_container_width=True,
            ):
                _execute_search()
                st.rerun()

    # Quota status indicator
    if is_owner:
        st.caption("Owner mode · Unlimited")
    elif not has_searched:
        st.caption(
            f"Limit: {search_limit} searches allowed per day · {remaining} remaining today"
        )
    elif is_exhausted:
        st.error(
            f"Daily limit reached ({search_used}/{search_limit} used) · Resets at 00:00 UTC. "
            "You can still filter current listings or check back at 00:00 UTC."
        )
    else:
        st.caption(
            f"{remaining} of {search_limit} daily searches left "
            f"(Only {search_limit} live searches allowed per day; sidebar filters and Saved jobs do not use quota)"
        )

    if st.session_state["rb_error"]:
        st.error(st.session_state["rb_error"])

    # Phase 1: Launchpad Popular Roles (fill-only)
    if not has_searched:
        chip_cols = st.columns(len(QUICK_ROLES))
        for idx, role in enumerate(QUICK_ROLES):
            with chip_cols[idx]:
                st.button(
                    role,
                    key=f"chip_{idx}",
                    disabled=is_exhausted,
                    on_click=_fill_role_callback,
                    args=(role,),
                    use_container_width=True,
                )
    else:
        # Phase 2: Active Workspace
        session: api_server.SessionState = st.session_state["rb_session"]
        selected_types = st.session_state["rb_job_types"]
        pk_jobs = (
            []
            if st.session_state["rb_location_mode"] == "remote_only"
            else _filter_by_job_types(session.pakistan_jobs, selected_types)
        )
        remote_jobs = _filter_by_job_types(session.remote_jobs, selected_types)
        saved_jobs = list(st.session_state["rb_saved_jobs"].values())

        total = len(pk_jobs) + len(remote_jobs)
        salary_count = sum(
            1
            for j in (pk_jobs + remote_jobs)
            if (j.get("salary") or "").strip().lower() not in {"", "not specified"}
        )

        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Total Listings", total)
        k2.metric("Pakistan On-site / Hybrid", len(pk_jobs))
        k3.metric("Worldwide Remote", len(remote_jobs))
        k4.metric("Salary Listed", salary_count)

        tab_pk, tab_rem, tab_saved = st.tabs(
            [
                f"Pakistan ({len(pk_jobs)})",
                f"Remote ({len(remote_jobs)})",
                f"Saved ({len(saved_jobs)})",
            ]
        )
        with tab_pk:
            _render_job_grid(pk_jobs, "pk", "rb_visible_pk")
        with tab_rem:
            _render_job_grid(remote_jobs, "rem", "rb_visible_remote")
        with tab_saved:
            _render_job_grid(saved_jobs, "saved", "rb_visible_saved")

    # Footer
    st.divider()
    f_left, f_right = st.columns([3, 2])
    with f_left:
        st.caption("RoleBridge · Local tech. Global remote. · Made by BilalHaider")
    with f_right:
        st.markdown(
            "[GitHub](https://github.com/bilalhaider-ds) · "
            "[LinkedIn](https://www.linkedin.com/in/bilalhaider-ds)"
        )


if __name__ == "__main__":
    main()
