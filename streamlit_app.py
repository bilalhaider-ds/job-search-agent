import hmac
import html
import os
import re
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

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

LIGHT_TOKENS = {
    "canvas": "#f3f4f6",
    "card": "#ffffff",
    "subtle": "#f7f8fa",
    "inverse": "#141518",
    "inverse_subtle": "#24262b",
    "text_primary": "#141518",
    "text_muted": "#5c626d",
    "text_inverse": "#ffffff",
    "text_inverse_muted": "#b8bec9",
    "border_subtle": "#e2e5eb",
    "border_strong": "#c5cbd6",
    "border_inverse": "#2d3036",
    "accent": "#141518",
    "accent_hover": "#2a2d33",
    "accent_text": "#ffffff",
    "danger": "#b91c1c",
    "danger_subtle": "#fef2f2",
    "danger_border": "#fecaca",
    "dot_pattern": "rgba(20, 21, 24, 0.08)",
    "shadow_card": "0 1px 3px rgba(20, 21, 24, 0.04), 0 1px 2px rgba(20, 21, 24, 0.03)",
    "shadow_elevated": "0 10px 28px rgba(20, 21, 24, 0.12)",
}

DARK_TOKENS = {
    "canvas": "#0d0e11",
    "card": "#15171c",
    "subtle": "#1d2027",
    "inverse": "#f5f6f8",
    "inverse_subtle": "#e4e7ec",
    "text_primary": "#f3f4f6",
    "text_muted": "#9ca3af",
    "text_inverse": "#111317",
    "text_inverse_muted": "#4b5563",
    "border_subtle": "#262a33",
    "border_strong": "#3a404d",
    "border_inverse": "#d4d8e0",
    "accent": "#f3f4f6",
    "accent_hover": "#e2e5eb",
    "accent_text": "#111317",
    "danger": "#f87171",
    "danger_subtle": "#2a1518",
    "danger_border": "#5c262b",
    "dot_pattern": "rgba(243, 244, 246, 0.07)",
    "shadow_card": "0 1px 3px rgba(0, 0, 0, 0.35)",
    "shadow_elevated": "0 12px 30px rgba(0, 0, 0, 0.55)",
}


def _safe_http_url(url: str) -> bool:
    trimmed = (url or "").strip()
    if not trimmed:
        return False
    try:
        parsed = urlparse(trimmed)
        return parsed.scheme in {"http", "https"} and bool(parsed.netloc)
    except ValueError:
        return False


def _esc(val: str) -> str:
    return html.escape((val or "").strip(), quote=True)


def _stable_job_id(job: dict[str, str]) -> str:
    link = (job.get("apply_link") or "").strip()
    if _safe_http_url(link):
        return link
    return f"{job.get('job_title', '')}::{job.get('company_name', '')}::{job.get('location', '')}::{job.get('posted_time', '')}"


def _company_initials(company_name: str) -> str:
    cleaned = (company_name or "").strip()
    if not cleaned or cleaned.lower() == "not specified":
        return "CO"
    words = [w for w in cleaned.split() if w]
    if len(words) >= 2:
        return (words[0][0] + words[1][0]).upper()
    return cleaned[:2].upper()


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


def _format_compact_salary(raw: str) -> tuple[str, bool]:
    trimmed = (raw or "").strip()
    if not trimmed or trimmed.lower() == "not specified":
        return "Salary not listed", False

    def _compact_num(match: re.Match[str]) -> str:
        num = float(match.group(0).replace(",", ""))
        if num >= 1000 and num % 1000 == 0:
            return f"{int(num // 1000)}k"
        if num >= 1000:
            return f"{round(num / 100) / 10}k"
        return str(int(num)) if num.is_integer() else str(num)

    formatted = re.sub(r"\b(\d{1,3}(?:,\d{3})+|\d{4,})\b", _compact_num, trimmed)
    formatted = re.sub(r"\s*-\s*", " – ", formatted)
    formatted = re.sub(r"\bMONTH\b", "/ mo", formatted, flags=re.IGNORECASE)
    formatted = re.sub(r"\bYEAR\b", "/ yr", formatted, flags=re.IGNORECASE)
    formatted = re.sub(r"\bHOUR\b", "/ hr", formatted, flags=re.IGNORECASE)
    formatted = re.sub(r"\s+", " ", formatted).strip()
    formatted = re.sub(r"\s+/\s+", " / ", formatted)
    return formatted, True


def _inject_theme_css(theme: str) -> None:
    t = DARK_TOKENS if theme == "dark" else LIGHT_TOKENS
    css = f"""
    <style>
      :root {{
        --rb-canvas: {t['canvas']};
        --rb-card: {t['card']};
        --rb-subtle: {t['subtle']};
        --rb-inverse: {t['inverse']};
        --rb-inverse-subtle: {t['inverse_subtle']};
        --rb-text: {t['text_primary']};
        --rb-muted: {t['text_muted']};
        --rb-text-inv: {t['text_inverse']};
        --rb-muted-inv: {t['text_inverse_muted']};
        --rb-border: {t['border_subtle']};
        --rb-border-strong: {t['border_strong']};
        --rb-border-inv: {t['border_inverse']};
        --rb-accent: {t['accent']};
        --rb-accent-hover: {t['accent_hover']};
        --rb-accent-text: {t['accent_text']};
        --rb-danger: {t['danger']};
        --rb-danger-subtle: {t['danger_subtle']};
        --rb-danger-border: {t['danger_border']};
        --rb-dot: {t['dot_pattern']};
        --rb-shadow: {t['shadow_card']};
        --rb-shadow-elev: {t['shadow_elevated']};
      }}

      /* Hide Streamlit chrome clutter while keeping app responsive */
      #MainMenu, footer, [data-testid="stToolbar"], [data-testid="stDecoration"],
      [data-testid="collapsedControl"] {{
        display: none !important;
      }}
      header[data-testid="stHeader"] {{
        background: transparent !important;
        height: 0 !important;
        min-height: 0 !important;
      }}

      /* Architectural dot-grid canvas */
      .stApp {{
        background-color: var(--rb-canvas) !important;
        background-image: radial-gradient(var(--rb-dot) 1px, transparent 1px) !important;
        background-size: 20px 20px !important;
        color: var(--rb-text) !important;
        font-family: ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif !important;
      }}

      .block-container {{
        max-width: 1240px !important;
        padding-top: 1.25rem !important;
        padding-bottom: 2.5rem !important;
        padding-left: 1.5rem !important;
        padding-right: 1.5rem !important;
      }}

      /* Global typography & widget styling */
      .stApp p, .stApp span, .stApp label, .stApp h1, .stApp h2, .stApp h3 {{
        color: var(--rb-text);
      }}

      /* Elevated Bento Containers */
      div[data-testid="stVerticalBlockBorderWrapper"] {{
        background-color: var(--rb-card) !important;
        border: 1px solid var(--rb-border) !important;
        border-radius: 22px !important;
        box-shadow: var(--rb-shadow) !important;
      }}

      /* Inputs & Selectboxes */
      div[data-baseweb="input"] > div,
      div[data-baseweb="select"] > div,
      div[data-baseweb="textarea"] > div {{
        background-color: var(--rb-card) !important;
        border-color: var(--rb-border) !important;
        border-radius: 10px !important;
        color: var(--rb-text) !important;
      }}
      div[data-baseweb="input"] input,
      div[data-baseweb="textarea"] textarea {{
        color: var(--rb-text) !important;
      }}
      div[data-baseweb="input"] input::placeholder,
      div[data-baseweb="textarea"] textarea::placeholder {{
        color: var(--rb-muted) !important;
      }}

      /* Pill Buttons */
      .stButton > button {{
        border-radius: 9999px !important;
        font-weight: 500 !important;
        transition: opacity 150ms ease-out, transform 150ms ease-out !important;
      }}
      .stButton > button[kind="primary"] {{
        background-color: var(--rb-accent) !important;
        color: var(--rb-accent-text) !important;
        border: 1px solid transparent !important;
      }}
      .stButton > button[kind="primary"] p {{
        color: var(--rb-accent-text) !important;
      }}
      .stButton > button[kind="primary"]:hover {{
        background-color: var(--rb-accent-hover) !important;
      }}
      .stButton > button[kind="secondary"] {{
        background-color: var(--rb-card) !important;
        color: var(--rb-text) !important;
        border: 1px solid var(--rb-border) !important;
      }}
      .stButton > button[kind="secondary"]:hover {{
        border-color: var(--rb-border-strong) !important;
        background-color: var(--rb-subtle) !important;
      }}
      .stButton > button[kind="tertiary"] {{
        background: transparent !important;
        border: none !important;
        padding-left: 0 !important;
        padding-right: 0 !important;
        font-weight: 700 !important;
        font-size: 1.0625rem !important;
      }}

      /* Segmented control pill styling */
      div[data-testid="stSegmentedControl"] {{
        background-color: var(--rb-subtle) !important;
        border: 1px solid var(--rb-border) !important;
        border-radius: 9999px !important;
        padding: 3px !important;
      }}
      div[data-testid="stSegmentedControl"] button {{
        border-radius: 9999px !important;
        color: var(--rb-muted) !important;
        font-size: 0.875rem !important;
      }}
      div[data-testid="stSegmentedControl"] button[aria-checked="true"] {{
        background-color: var(--rb-accent) !important;
        color: var(--rb-accent-text) !important;
      }}
      div[data-testid="stSegmentedControl"] button[aria-checked="true"] p {{
        color: var(--rb-accent-text) !important;
      }}

      /* RoleBridge custom structural classes */
      .rb-topbar {{
        background: var(--rb-card);
        border: 1px solid var(--rb-border);
        border-radius: 18px;
        padding: 12px 20px;
        box-shadow: var(--rb-shadow);
        margin-bottom: 18px;
      }}
      .rb-launchpad-hero {{
        max-width: 720px;
        margin: 2.25rem auto 1.5rem auto;
        text-align: center;
      }}
      .rb-eyebrow {{
        font-size: 0.75rem;
        font-weight: 600;
        letter-spacing: 0.06em;
        text-transform: uppercase;
        color: var(--rb-muted);
        margin-bottom: 0.5rem;
      }}
      .rb-display-title {{
        font-size: clamp(1.75rem, 3.6vw, 2.5rem);
        font-weight: 700;
        line-height: 1.15;
        letter-spacing: -0.025em;
        color: var(--rb-text);
        margin: 0 0 0.75rem 0;
      }}
      .rb-subtitle {{
        font-size: 0.9375rem;
        color: var(--rb-muted);
        margin: 0;
      }}
      .rb-quota-line {{
        font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
        font-variant-numeric: tabular-nums;
        font-size: 0.75rem;
        color: var(--rb-muted);
        text-align: center;
        margin-top: 0.6rem;
      }}
      .rb-quota-pill {{
        display: inline-flex;
        align-items: center;
        gap: 6px;
        font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
        font-variant-numeric: tabular-nums;
        font-size: 0.75rem;
        color: var(--rb-muted);
        background: var(--rb-subtle);
        border: 1px solid var(--rb-border);
        border-radius: 9999px;
        padding: 4px 12px;
      }}
      .rb-quota-pill.danger {{
        color: var(--rb-danger);
        background: var(--rb-danger-subtle);
        border-color: var(--rb-danger-border);
        font-weight: 600;
      }}
      .rb-kpi-card {{
        background: var(--rb-card);
        border: 1px solid var(--rb-border);
        border-radius: 22px;
        padding: 16px 20px;
        box-shadow: var(--rb-shadow);
      }}
      .rb-kpi-label {{
        font-size: 0.75rem;
        font-weight: 500;
        color: var(--rb-muted);
        margin: 0;
      }}
      .rb-kpi-value {{
        font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
        font-variant-numeric: tabular-nums;
        font-size: 1.75rem;
        font-weight: 700;
        color: var(--rb-text);
        margin: 4px 0 0 0;
        line-height: 1.2;
      }}
      .rb-bento-card {{
        border-radius: 22px;
        border: 1px solid var(--rb-border);
        background: var(--rb-card);
        color: var(--rb-text);
        padding: 20px;
        box-shadow: var(--rb-shadow);
        min-height: 224px;
        display: flex;
        flex-direction: column;
        justify-content: space-between;
        margin-bottom: 12px;
      }}
      .rb-bento-card.inverse {{
        background: var(--rb-inverse);
        border-color: var(--rb-border-inv);
        color: var(--rb-text-inv);
        box-shadow: var(--rb-shadow-elev);
      }}
      .rb-avatar {{
        width: 40px;
        height: 40px;
        border-radius: 9999px;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        font-size: 0.75rem;
        font-weight: 700;
        background: var(--rb-subtle);
        border: 1px solid var(--rb-border);
        color: var(--rb-text);
      }}
      .rb-bento-card.inverse .rb-avatar {{
        background: var(--rb-inverse-subtle);
        border-color: var(--rb-border-inv);
        color: var(--rb-text-inv);
      }}
      .rb-pill {{
        display: inline-block;
        border-radius: 9999px;
        padding: 3px 10px;
        font-size: 0.75rem;
        font-weight: 500;
        background: var(--rb-subtle);
        color: var(--rb-text);
      }}
      .rb-bento-card.inverse .rb-pill {{
        background: var(--rb-inverse-subtle);
        color: var(--rb-text-inv);
      }}
      .rb-apply-btn {{
        display: inline-flex;
        align-items: center;
        gap: 4px;
        border-radius: 9999px;
        padding: 6px 16px;
        font-size: 0.75rem;
        font-weight: 600;
        text-decoration: none !important;
        background: var(--rb-accent);
        color: var(--rb-accent-text) !important;
        white-space: nowrap;
      }}
      .rb-bento-card.inverse .rb-apply-btn {{
        background: var(--rb-text-inv);
        color: var(--rb-inverse) !important;
      }}
      .rb-footer {{
        margin-top: 2.5rem;
        border-top: 1px solid var(--rb-border);
        background: var(--rb-card);
        border-radius: 18px;
        padding: 16px 22px;
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        justify-content: space-between;
        gap: 12px;
        font-size: 0.75rem;
        color: var(--rb-muted);
      }}
      .rb-footer-link {{
        display: inline-flex;
        align-items: center;
        gap: 6px;
        border-radius: 9999px;
        border: 1px solid var(--rb-border);
        background: var(--rb-subtle);
        color: var(--rb-text) !important;
        padding: 6px 12px;
        font-size: 0.75rem;
        font-weight: 500;
        text-decoration: none !important;
      }}
    </style>
    """
    st.markdown(css, unsafe_allow_html=True)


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
    st.session_state.setdefault("rb_theme", "dark")
    st.session_state.setdefault("rb_tab", "Pakistan")
    st.session_state.setdefault("rb_query", "")
    st.session_state.setdefault("rb_city", "")
    st.session_state.setdefault("rb_date_posted", "week")
    st.session_state.setdefault("rb_location_mode", "dual")
    st.session_state.setdefault("rb_job_types", [])
    st.session_state.setdefault("rb_has_searched", False)
    st.session_state.setdefault("rb_error", None)
    st.session_state.setdefault("rb_refinements", [])
    st.session_state.setdefault("rb_saved_jobs", {})
    st.session_state.setdefault("rb_selected_job_id", None)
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
    st.session_state["rb_tab"] = "Pakistan"
    st.session_state["rb_query"] = ""
    st.session_state["rb_city"] = ""
    st.session_state["rb_date_posted"] = "week"
    st.session_state["rb_location_mode"] = "dual"
    st.session_state["rb_job_types"] = []
    st.session_state["rb_has_searched"] = False
    st.session_state["rb_error"] = None
    st.session_state["rb_refinements"] = []
    st.session_state["rb_selected_job_id"] = None
    st.session_state["rb_visible_pk"] = PAGE_SIZE
    st.session_state["rb_visible_remote"] = PAGE_SIZE
    st.session_state["rb_visible_saved"] = PAGE_SIZE


def _attempt_owner_unlock(passkey: str) -> bool:
    if not api_server.OWNER_PASSKEY:
        st.session_state["rb_unlock_error"] = "Owner unlock is not configured on the server."
        return False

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
                return False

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
                return False

            conn.execute("DELETE FROM unlock_attempts WHERE client_key = ?", (client_key,))
            conn.commit()

    st.session_state["rb_is_owner"] = True
    st.session_state["rb_unlock_error"] = None
    return True


@st.dialog("Owner Unlock")
def _owner_unlock_dialog() -> None:
    st.caption(
        "Enter the server passkey to enable unlimited daily searches for this session."
    )
    with st.form("owner_unlock_modal_form", clear_on_submit=True):
        passkey = st.text_input("Passkey", type="password", placeholder="Enter passkey")
        submitted = st.form_submit_button("Unlock", type="primary", use_container_width=True)
        if submitted:
            if not passkey.strip():
                st.session_state["rb_unlock_error"] = "Enter your owner passkey."
            elif _attempt_owner_unlock(passkey):
                st.rerun()
    if st.session_state["rb_unlock_error"]:
        st.error(st.session_state["rb_unlock_error"])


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
    if location_mode == "remote_only":
        st.session_state["rb_tab"] = "Remote"
    elif st.session_state["rb_tab"] == "Saved":
        st.session_state["rb_tab"] = "Pakistan"

    active_list = (
        session.remote_jobs
        if st.session_state["rb_tab"] == "Remote"
        else session.pakistan_jobs
    )
    st.session_state["rb_selected_job_id"] = (
        _stable_job_id(active_list[0]) if active_list else None
    )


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
    selected_id = st.session_state.get("rb_selected_job_id")
    if not any(_stable_job_id(j) == selected_id for j in visible_jobs):
        selected_id = _stable_job_id(visible_jobs[0])

    cols = st.columns(3, gap="medium")
    for idx, job in enumerate(visible_jobs):
        col = cols[idx % 3]
        job_id = _stable_job_id(job)
        is_saved = job_id in saved_map
        is_selected = job_id == selected_id

        initials = _esc(_company_initials(job.get("company_name", "")))
        posted = _esc(job.get("posted_time", "Not specified"))
        company = _esc(job.get("company_name", "Not specified"))
        source = _esc(job.get("source", "Not specified"))
        title = _esc(job.get("job_title", "Not specified"))
        work_mode = _esc(_format_work_mode(job.get("work_mode", "")))
        job_type = _esc(_format_job_type(job.get("job_type", "")))
        location = _esc(job.get("location", "Not specified"))
        salary_text, salary_disclosed = _format_compact_salary(job.get("salary", ""))
        salary_esc = _esc(salary_text)
        apply_link = (job.get("apply_link") or "").strip()
        has_link = _safe_http_url(apply_link)

        card_cls = "rb-bento-card inverse" if is_selected else "rb-bento-card"
        muted_style = "color: var(--rb-muted-inv);" if is_selected else "color: var(--rb-muted);"
        salary_weight = "font-weight:600;" if salary_disclosed else f"font-weight:400;{muted_style}"
        border_top = "border-top: 1px solid var(--rb-border-inv);" if is_selected else "border-top: 1px solid var(--rb-border);"

        apply_html = (
            f'<a class="rb-apply-btn" href="{html.escape(apply_link, quote=True)}" '
            f'target="_blank" rel="noopener noreferrer">Apply ↗</a>'
            if has_link
            else f'<span style="font-size:0.75rem;{muted_style}">Link unavailable</span>'
        )

        card_html = f"""
        <div class="{card_cls}">
          <div>
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
              <div style="display:flex;align-items:center;gap:8px;">
                <span class="rb-avatar">{initials}</span>
                <span class="rb-pill" style="font-family:ui-monospace,Menlo,monospace;{muted_style}">{posted}</span>
              </div>
            </div>
            <p style="font-size:0.75rem;margin:14px 0 4px 0;{muted_style}">
              <strong style="color:inherit;">{company}</strong> · {source}
            </p>
            <h3 style="font-size:1.05rem;font-weight:700;line-height:1.3;margin:0 0 10px 0;">
              {title}
            </h3>
            <div style="display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px;">
              <span class="rb-pill">{work_mode}</span>
              <span class="rb-pill">{job_type}</span>
            </div>
            <p style="font-family:ui-monospace,Menlo,monospace;font-size:0.875rem;margin:0;{salary_weight}">
              {salary_esc}
            </p>
          </div>
          <div style="margin-top:14px;padding-top:12px;{border_top}display:flex;align-items:center;justify-content:space-between;gap:8px;">
            <span style="font-size:0.75rem;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;{muted_style}">
              {location}
            </span>
            {apply_html}
          </div>
        </div>
        """

        with col:
            st.markdown(card_html, unsafe_allow_html=True)
            b1, b2 = st.columns(2)
            with b1:
                if st.button(
                    "Highlight" if not is_selected else "Selected",
                    key=f"sel_{tab_prefix}_{idx}",
                    disabled=is_selected,
                    use_container_width=True,
                ):
                    st.session_state["rb_selected_job_id"] = job_id
                    st.rerun()
            with b2:
                if st.button(
                    "Saved ★" if is_saved else "Save ☆",
                    key=f"save_{tab_prefix}_{idx}",
                    use_container_width=True,
                ):
                    if is_saved:
                        saved_map.pop(job_id, None)
                    else:
                        saved_map[job_id] = job
                    st.rerun()

    if len(jobs) > limit:
        remaining = len(jobs) - limit
        if st.button(f"Show more ({remaining} remaining)", key=f"more_{tab_prefix}"):
            st.session_state[visible_key] += PAGE_SIZE
            st.rerun()


def main() -> None:
    _init_state()
    _inject_theme_css(st.session_state["rb_theme"])

    is_owner = bool(st.session_state["rb_is_owner"])
    client_key = _get_client_key()
    usage_date, _, _ = api_server._utc_day_window()
    search_used, _ = api_server._read_usage_counts(client_key, usage_date)
    search_limit = api_server.DAILY_SEARCH_LIMIT
    remaining = max(0, search_limit - search_used)
    is_exhausted = (not is_owner) and (remaining == 0)

    has_searched = bool(st.session_state["rb_has_searched"])
    session: api_server.SessionState = st.session_state["rb_session"]
    selected_types = st.session_state["rb_job_types"]
    pk_jobs = (
        []
        if st.session_state["rb_location_mode"] == "remote_only"
        else _filter_by_job_types(session.pakistan_jobs, selected_types)
    )
    remote_jobs = _filter_by_job_types(session.remote_jobs, selected_types)
    saved_jobs = list(st.session_state["rb_saved_jobs"].values())

    # Top Navigation Bar (Wordmark + Slogan | Segmented Tabs | Theme + Reset)
    with st.container():
        nav_l, nav_c, nav_r = st.columns([3.2, 3.6, 2.2], vertical_alignment="center")
        with nav_l:
            b_col, s_col = st.columns([1.4, 2.2], vertical_alignment="center")
            with b_col:
                st.button(
                    "💼 RoleBridge",
                    on_click=_reset_all_callback,
                    type="tertiary",
                    help="Go to Home",
                )
            with s_col:
                st.markdown(
                    '<span style="font-size:0.75rem;color:var(--rb-muted);border-left:1px solid var(--rb-border);padding-left:10px;">Local tech. Global remote.</span>',
                    unsafe_allow_html=True,
                )

        with nav_c:
            tab_labels = {
                "Pakistan": f"Pakistan ({len(pk_jobs)})",
                "Remote": f"Remote ({len(remote_jobs)})",
                "Saved": f"Saved ({len(saved_jobs)})",
            }
            chosen_tab = st.segmented_control(
                "Workspace tabs",
                options=["Pakistan", "Remote", "Saved"],
                format_func=lambda k: tab_labels[k],
                default=st.session_state["rb_tab"],
                key="rb_tab_control",
                label_visibility="collapsed",
            )
            if chosen_tab and chosen_tab != st.session_state["rb_tab"]:
                st.session_state["rb_tab"] = chosen_tab
                st.rerun()

        with nav_r:
            t_col, r_col = st.columns(2)
            with t_col:
                theme_icon = "☀️" if st.session_state["rb_theme"] == "dark" else "🌙"
                if st.button(
                    theme_icon,
                    key="theme_toggle_btn",
                    help="Toggle light/dark mode",
                    use_container_width=True,
                ):
                    st.session_state["rb_theme"] = (
                        "light" if st.session_state["rb_theme"] == "dark" else "dark"
                    )
                    st.rerun()
            with r_col:
                st.button(
                    "Reset",
                    on_click=_reset_all_callback,
                    use_container_width=True,
                )

    active_tab = st.session_state["rb_tab"]
    is_launchpad = (not has_searched) and (active_tab != "Saved")

    # Search Command Bar Helper
    def _render_search_bar(centered_launchpad: bool) -> None:
        outer = st.columns([1, 6, 1])[1] if centered_launchpad else st.container()
        with outer:
            with st.container(border=True):
                c_role, c_city, c_recency, c_btn = st.columns([4.2, 2.5, 2, 1.5])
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

            if is_owner:
                align = "center" if centered_launchpad else "left"
                st.markdown(
                    f'<p style="text-align:{align};margin-top:8px;"><span class="rb-quota-pill">Owner mode · Unlimited</span></p>',
                    unsafe_allow_html=True,
                )
            elif centered_launchpad:
                if is_exhausted:
                    st.markdown(
                        f'<p class="rb-quota-line" style="color:var(--rb-danger);">You\'ve used all {search_limit} searches allowed for today. Check back at 00:00 UTC.</p>',
                        unsafe_allow_html=True,
                    )
                else:
                    st.markdown(
                        f'<p class="rb-quota-line">Limit: {search_limit} searches allowed per day · {remaining} remaining today</p>',
                        unsafe_allow_html=True,
                    )
            else:
                if is_exhausted:
                    st.markdown(
                        f'<p style="margin-top:8px;"><span class="rb-quota-pill danger">Daily limit reached ({search_used}/{search_limit} used) · Resets at 00:00 UTC</span></p>',
                        unsafe_allow_html=True,
                    )
                else:
                    st.markdown(
                        f'<p style="margin-top:8px;"><span class="rb-quota-pill">{remaining} of {search_limit} daily searches left</span></p>',
                        unsafe_allow_html=True,
                    )

    if is_launchpad:
        st.markdown(
            """
            <div class="rb-launchpad-hero">
              <p class="rb-eyebrow">Local tech. Global remote.</p>
              <h1 class="rb-display-title">Find verified tech roles in Pakistan &amp; remote</h1>
              <p class="rb-subtitle">
                Search live on-site and hybrid roles across Pakistan alongside worldwide remote opportunities.
              </p>
            </div>
            """,
            unsafe_allow_html=True,
        )
        _render_search_bar(centered_launchpad=True)

        if st.session_state["rb_error"]:
            st.error(st.session_state["rb_error"])

        _, chips_mid, _ = st.columns([1.2, 5.6, 1.2])
        with chips_mid:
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
        if active_tab != "Saved":
            _render_search_bar(centered_launchpad=False)

        if st.session_state["rb_error"]:
            st.error(st.session_state["rb_error"])

        if has_searched and active_tab != "Saved":
            total = len(pk_jobs) + len(remote_jobs)
            salary_count = sum(
                1
                for j in (pk_jobs + remote_jobs)
                if (j.get("salary") or "").strip().lower() not in {"", "not specified"}
            )
            k1, k2, k3, k4 = st.columns(4, gap="medium")
            kpis = [
                ("Total Listings", total),
                ("Pakistan On-site / Hybrid", len(pk_jobs)),
                ("Worldwide Remote", len(remote_jobs)),
                ("Salary Listed", salary_count),
            ]
            for col, (lbl, val) in zip((k1, k2, k3, k4), kpis):
                with col:
                    st.markdown(
                        f'<div class="rb-kpi-card"><p class="rb-kpi-label">{lbl}</p><p class="rb-kpi-value">{val}</p></div>',
                        unsafe_allow_html=True,
                    )
            win_label = RECENCY_OPTIONS.get(session.last_date_posted, session.last_date_posted)
            st.markdown(
                f'<div style="display:flex;justify-content:flex-end;margin:8px 0 14px 0;"><span class="rb-pill">Window: {_esc(win_label)}</span></div>',
                unsafe_allow_html=True,
            )

        if active_tab == "Saved":
            _render_job_grid(saved_jobs, "saved", "rb_visible_saved")
        else:
            left_rail, right_grid = st.columns([1.15, 3.0], gap="large")
            with left_rail:
                with st.container(border=True):
                    f_top, f_rst = st.columns([2, 1.4], vertical_alignment="center")
                    with f_top:
                        st.markdown("**Filters**")
                    with f_rst:
                        if st.button("Reset Filters", use_container_width=True):
                            sess: api_server.SessionState = st.session_state["rb_session"]
                            sess.pakistan_jobs = list(sess.raw_pakistan_jobs)
                            sess.remote_jobs = list(sess.raw_remote_jobs)
                            st.session_state["rb_refinements"] = []
                            st.session_state["rb_job_types"] = []
                            st.session_state["rb_location_mode"] = "dual"
                            st.session_state["rb_error"] = None
                            st.rerun()

                    mode_choice = st.segmented_control(
                        "Location Mode",
                        options=["dual", "remote_only"],
                        format_func=lambda m: "PK + Remote" if m == "dual" else "Remote Only",
                        default=st.session_state["rb_location_mode"],
                        key="rb_mode_rail",
                    )
                    if mode_choice and mode_choice != st.session_state["rb_location_mode"]:
                        st.session_state["rb_location_mode"] = mode_choice
                        if mode_choice == "remote_only":
                            st.session_state["rb_tab"] = "Remote"
                        st.rerun()

                    type_pills = st.pills(
                        "Job Type",
                        options=list(JOB_TYPE_LABELS.keys()),
                        format_func=lambda k: JOB_TYPE_LABELS[k],
                        selection_mode="multi",
                        default=st.session_state["rb_job_types"],
                        key="rb_job_type_pills",
                    )
                    if type_pills is not None and list(type_pills) != st.session_state["rb_job_types"]:
                        st.session_state["rb_job_types"] = list(type_pills)
                        st.rerun()

                with st.container(border=True):
                    st.markdown("**Refine Results**")
                    st.caption("Filter active listings in plain text without re-searching.")
                    refine_text = st.text_area(
                        "Refinement instruction",
                        placeholder="e.g., Lahore only, no internships",
                        label_visibility="collapsed",
                        height=80,
                    )
                    if st.button("Update Results", type="primary", use_container_width=True):
                        _execute_refine(refine_text)
                        st.rerun()
                    if st.session_state["rb_refinements"]:
                        st.caption("Active refinements:")
                        for ref in st.session_state["rb_refinements"]:
                            st.text(f"• {ref}")

            with right_grid:
                if active_tab == "Pakistan":
                    _render_job_grid(pk_jobs, "pk", "rb_visible_pk")
                else:
                    _render_job_grid(remote_jobs, "rem", "rb_visible_remote")

    # Footer
    f_l, f_r = st.columns([3.5, 2.5], vertical_alignment="center")
    with f_l:
        st.markdown(
            '<div class="rb-footer" style="margin-top:2rem;">'
            '<span><strong>RoleBridge</strong> · Local tech. Global remote. · Made by <strong>BilalHaider</strong></span>'
            '<div style="display:flex;gap:8px;flex-wrap:wrap;">'
            '<a class="rb-footer-link" href="https://github.com/bilalhaider-ds" target="_blank" rel="noopener noreferrer">GitHub</a>'
            '<a class="rb-footer-link" href="https://www.linkedin.com/in/bilalhaider-ds" target="_blank" rel="noopener noreferrer">LinkedIn</a>'
            '</div></div>',
            unsafe_allow_html=True,
        )
    with f_r:
        st.write("")
        if is_owner:
            if st.button("🔒 Lock (Sign out)", key="footer_owner_logout"):
                st.session_state["rb_is_owner"] = False
                st.rerun()
        else:
            if st.button("🔒 Owner", key="footer_owner_unlock"):
                _owner_unlock_dialog()


if __name__ == "__main__":
    main()
