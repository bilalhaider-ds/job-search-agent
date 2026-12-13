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


def _html_block(markup: str) -> str:
    return re.sub(r">\s+<", "><", re.sub(r"\s+", " ", markup)).strip()


def _svg_data_uri(svg: str) -> str:
    from urllib.parse import quote

    return f"url(\"data:image/svg+xml,{quote(svg, safe='')}\")"


def _inject_theme_css(theme: str) -> None:
    t = DARK_TOKENS if theme == "dark" else LIGHT_TOKENS

    briefcase_svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{t["accent_text"]}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        f'<path d="M16 20V4a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/>'
        f'<rect width="20" height="14" x="2" y="6" rx="2"/>'
        f'</svg>'
    )
    if theme == "dark":
        theme_svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
            f'stroke="{t["text_primary"]}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
            f'<circle cx="12" cy="12" r="4"/>'
            f'<path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/>'
            f'<path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/>'
            f'<path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/>'
            f'</svg>'
        )
    else:
        theme_svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
            f'stroke="{t["text_primary"]}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
            f'<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>'
            f'</svg>'
        )
    reset_svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{t["text_primary"]}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        f'<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/>'
        f'<path d="M3 3v5h5"/>'
        f'</svg>'
    )
    lock_svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{t["text_muted"]}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
        f'<rect width="18" height="11" x="3" y="11" rx="2" ry="2"/>'
        f'<path d="M7 11V7a5 5 0 0 1 10 0v4"/>'
        f'</svg>'
    )

    briefcase_uri = _svg_data_uri(briefcase_svg)
    theme_uri = _svg_data_uri(theme_svg)
    reset_uri = _svg_data_uri(reset_svg)
    lock_uri = _svg_data_uri(lock_svg)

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

      /* Hide Streamlit chrome clutter while keeping layout responsive */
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
        padding-top: 0.9rem !important;
        padding-bottom: 2.25rem !important;
        padding-left: 1.5rem !important;
        padding-right: 1.5rem !important;
      }}

      /* Consistent dark/light popover menus & dialogs */
      div[data-baseweb="popover"],
      ul[data-baseweb="menu"],
      div[role="listbox"] {{
        background-color: var(--rb-card) !important;
        border: 1px solid var(--rb-border) !important;
        color: var(--rb-text) !important;
      }}
      li[data-baseweb="menu-item"],
      li[role="option"] {{
        color: var(--rb-text) !important;
        background-color: var(--rb-card) !important;
      }}
      li[data-baseweb="menu-item"]:hover,
      li[role="option"]:hover {{
        background-color: var(--rb-subtle) !important;
      }}
      div[role="dialog"] {{
        background-color: var(--rb-card) !important;
        border: 1px solid var(--rb-border) !important;
        color: var(--rb-text) !important;
        border-radius: 22px !important;
      }}
      div[role="dialog"] p, div[role="dialog"] label, div[role="dialog"] h2 {{
        color: var(--rb-text) !important;
      }}

      /* Global typography defaults (overridden explicitly per class below) */
      .stApp h1, .stApp h2, .stApp h3, .stApp label, .stApp p, .stApp span {{
        color: var(--rb-text);
      }}

      /* Top Header Card Bar */
      .st-key-rb_header {{
        background-color: var(--rb-card) !important;
        border: 1px solid var(--rb-border) !important;
        border-radius: 18px !important;
        padding: 10px 18px !important;
        box-shadow: var(--rb-shadow) !important;
        margin-bottom: 18px !important;
      }}
      .st-key-rb_header [data-testid="stElementContainer"],
      .st-key-rb_search_card [data-testid="stElementContainer"],
      .st-key-rb_popular_roles [data-testid="stElementContainer"],
      .st-key-rb_filters_head [data-testid="stElementContainer"] {{
        margin-bottom: 0 !important;
      }}

      /* Brand Home Button with crisp circular briefcase icon */
      .st-key-nav_home_btn button {{
        display: inline-flex !important;
        align-items: center !important;
        gap: 10px !important;
        background: transparent !important;
        border: none !important;
        padding: 2px 4px 2px 0 !important;
        min-height: 36px !important;
        box-shadow: none !important;
      }}
      .st-key-nav_home_btn button::before {{
        content: "";
        display: inline-block;
        width: 34px;
        height: 34px;
        flex-shrink: 0;
        border-radius: 9999px;
        background-color: var(--rb-accent);
        background-image: {briefcase_uri};
        background-repeat: no-repeat;
        background-position: center;
        background-size: 16px 16px;
      }}
      .st-key-nav_home_btn button p {{
        font-size: 1.0625rem !important;
        font-weight: 700 !important;
        letter-spacing: -0.015em !important;
        color: var(--rb-text) !important;
        margin: 0 !important;
      }}
      .rb-nav-slogan {{
        display: inline-block;
        border-left: 1px solid var(--rb-border);
        padding-left: 12px;
        font-size: 0.75rem !important;
        color: var(--rb-muted) !important;
        white-space: nowrap;
      }}
      @media (max-width: 960px) {{
        .rb-nav-slogan {{
          display: none !important;
        }}
      }}

      /* Circular Theme Toggle & Sleek Reset Header Buttons */
      .st-key-theme_toggle_btn button {{
        width: 38px !important;
        min-width: 38px !important;
        height: 38px !important;
        min-height: 38px !important;
        padding: 0 !important;
        border-radius: 9999px !important;
        border: 1px solid var(--rb-border) !important;
        background-color: var(--rb-card) !important;
        display: inline-flex !important;
        align-items: center !important;
        justify-content: center !important;
      }}
      .st-key-theme_toggle_btn button::before {{
        content: "";
        width: 16px;
        height: 16px;
        display: inline-block;
        background-image: {theme_uri};
        background-repeat: no-repeat;
        background-position: center;
        background-size: 16px 16px;
      }}
      .st-key-theme_toggle_btn button p {{
        display: none !important;
      }}

      .st-key-header_reset_btn button {{
        height: 38px !important;
        min-height: 38px !important;
        padding: 0 14px !important;
        border-radius: 9999px !important;
        display: inline-flex !important;
        align-items: center !important;
        gap: 6px !important;
      }}
      .st-key-header_reset_btn button::before {{
        content: "";
        width: 14px;
        height: 14px;
        flex-shrink: 0;
        background-image: {reset_uri};
        background-repeat: no-repeat;
        background-position: center;
        background-size: 14px 14px;
      }}
      .st-key-header_reset_btn button p {{
        font-size: 0.8125rem !important;
        margin: 0 !important;
      }}

      /* True Pill Segmented Controls (Header Tabs & Rail Location Mode) */
      div[data-testid="stSegmentedControl"] [data-baseweb="button-group"] {{
        background-color: var(--rb-subtle) !important;
        border: 1px solid var(--rb-border) !important;
        border-radius: 9999px !important;
        padding: 3px !important;
        gap: 2px !important;
      }}
      div[data-testid="stSegmentedControl"] button {{
        border-radius: 9999px !important;
        border: none !important;
        background: transparent !important;
        color: var(--rb-muted) !important;
        padding: 5px 14px !important;
        min-height: 30px !important;
      }}
      div[data-testid="stSegmentedControl"] button p {{
        font-size: 0.8125rem !important;
        font-weight: 500 !important;
        color: inherit !important;
        margin: 0 !important;
      }}
      div[data-testid="stSegmentedControl"] button[aria-checked="true"] {{
        background-color: var(--rb-accent) !important;
        color: var(--rb-accent-text) !important;
        box-shadow: var(--rb-shadow) !important;
      }}
      div[data-testid="stSegmentedControl"] button[aria-checked="true"] p {{
        color: var(--rb-accent-text) !important;
        font-weight: 600 !important;
      }}

      /* Job Type Pills in Left Rail */
      div[data-testid="stPills"] button {{
        border-radius: 9999px !important;
        border: 1px solid var(--rb-border) !important;
        background-color: var(--rb-subtle) !important;
        color: var(--rb-text) !important;
      }}
      div[data-testid="stPills"] button[aria-pressed="true"],
      div[data-testid="stPills"] button[aria-checked="true"] {{
        background-color: var(--rb-accent) !important;
        border-color: var(--rb-accent) !important;
        color: var(--rb-accent-text) !important;
      }}
      div[data-testid="stPills"] button[aria-pressed="true"] p,
      div[data-testid="stPills"] button[aria-checked="true"] p {{
        color: var(--rb-accent-text) !important;
      }}

      /* Elevated Bento Containers */
      div[data-testid="stVerticalBlockBorderWrapper"] {{
        background-color: var(--rb-card) !important;
        border: 1px solid var(--rb-border) !important;
        border-radius: 22px !important;
        box-shadow: var(--rb-shadow) !important;
      }}
      .st-key-rb_search_card {{
        background-color: var(--rb-card) !important;
        border: 1px solid var(--rb-border) !important;
        border-radius: 20px !important;
        padding: 10px 14px !important;
        box-shadow: var(--rb-shadow) !important;
      }}
      .st-key-rb_launchpad_wrap {{
        max-width: 880px !important;
        margin-left: auto !important;
        margin-right: auto !important;
      }}

      /* Inputs & Selectboxes normalized height & colors */
      div[data-baseweb="input"] > div,
      div[data-baseweb="select"] > div {{
        min-height: 42px !important;
        background-color: var(--rb-card) !important;
        border-color: var(--rb-border) !important;
        border-radius: 10px !important;
        color: var(--rb-text) !important;
      }}
      div[data-baseweb="textarea"] > div {{
        background-color: var(--rb-card) !important;
        border-color: var(--rb-border) !important;
        border-radius: 10px !important;
        color: var(--rb-text) !important;
      }}
      div[data-baseweb="input"] input,
      div[data-baseweb="textarea"] textarea {{
        font-size: 0.875rem !important;
        color: var(--rb-text) !important;
      }}
      div[data-baseweb="select"] span {{
        font-size: 0.875rem !important;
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
        min-height: 42px !important;
      }}
      .stButton > button[kind="primary"] p {{
        color: var(--rb-accent-text) !important;
        font-size: 0.875rem !important;
        font-weight: 600 !important;
      }}
      .stButton > button[kind="primary"]:hover {{
        background-color: var(--rb-accent-hover) !important;
      }}
      .stButton > button[kind="secondary"] {{
        background-color: var(--rb-card) !important;
        color: var(--rb-text) !important;
        border: 1px solid var(--rb-border) !important;
      }}
      .stButton > button[kind="secondary"] p {{
        color: var(--rb-text) !important;
        font-size: 0.8125rem !important;
      }}
      .stButton > button[kind="secondary"]:hover {{
        border-color: var(--rb-border-strong) !important;
        background-color: var(--rb-subtle) !important;
      }}
      .st-key-rb_popular_roles .stButton > button {{
        min-height: 32px !important;
        padding: 4px 14px !important;
        box-shadow: var(--rb-shadow) !important;
      }}
      .st-key-rb_popular_roles .stButton > button p {{
        font-size: 0.78rem !important;
      }}

      /* Launchpad Hero Typography (high specificity to beat .stMarkdown p defaults) */
      .stApp .rb-launchpad-hero {{
        max-width: 760px;
        margin: 2.25rem auto 1.35rem auto;
        text-align: center;
      }}
      .stApp .rb-eyebrow {{
        font-size: 0.75rem !important;
        font-weight: 600 !important;
        letter-spacing: 0.08em !important;
        text-transform: uppercase !important;
        color: var(--rb-muted) !important;
        margin: 0 0 0.55rem 0 !important;
      }}
      .stApp .rb-display-title {{
        font-size: clamp(1.75rem, 2.85vw, 2.25rem) !important;
        font-weight: 700 !important;
        line-height: 1.18 !important;
        letter-spacing: -0.025em !important;
        color: var(--rb-text) !important;
        margin: 0 0 0.65rem 0 !important;
      }}
      .stApp .rb-subtitle {{
        font-size: 0.9rem !important;
        line-height: 1.5 !important;
        color: var(--rb-muted) !important;
        margin: 0 !important;
      }}
      .stApp .rb-quota-line {{
        font-size: 0.78rem !important;
        font-variant-numeric: tabular-nums !important;
        color: var(--rb-muted) !important;
        text-align: center !important;
        margin: 0.65rem 0 0.35rem 0 !important;
      }}
      .stApp .rb-popular-label {{
        font-size: 0.78rem !important;
        font-weight: 500 !important;
        color: var(--rb-muted) !important;
        white-space: nowrap !important;
      }}
      .stApp .rb-quota-pill {{
        display: inline-flex;
        align-items: center;
        gap: 6px;
        font-variant-numeric: tabular-nums;
        font-size: 0.75rem !important;
        color: var(--rb-muted) !important;
        background: var(--rb-subtle);
        border: 1px solid var(--rb-border);
        border-radius: 9999px;
        padding: 4px 12px;
      }}
      .stApp .rb-quota-pill.danger {{
        color: var(--rb-danger) !important;
        background: var(--rb-danger-subtle);
        border-color: var(--rb-danger-border);
        font-weight: 600;
      }}

      /* KPI Cards & Bento Job Cards */
      .rb-kpi-card {{
        background: var(--rb-card);
        border: 1px solid var(--rb-border);
        border-radius: 22px;
        padding: 16px 20px;
        box-shadow: var(--rb-shadow);
      }}
      .stApp .rb-kpi-label {{
        font-size: 0.75rem !important;
        font-weight: 500 !important;
        color: var(--rb-muted) !important;
        margin: 0 !important;
      }}
      .stApp .rb-kpi-value {{
        font-family: ui-monospace, SFMono-Regular, Menlo, monospace !important;
        font-variant-numeric: tabular-nums !important;
        font-size: 1.75rem !important;
        font-weight: 700 !important;
        color: var(--rb-text) !important;
        margin: 4px 0 0 0 !important;
        line-height: 1.2 !important;
      }}
      .rb-bento-card {{
        border-radius: 22px;
        border: 1px solid var(--rb-border);
        background: var(--rb-card);
        color: var(--rb-text);
        padding: 20px;
        box-shadow: var(--rb-shadow);
        min-height: 228px;
        display: flex;
        flex-direction: column;
        justify-content: space-between;
        margin-bottom: 8px;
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
        font-size: 0.75rem !important;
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
        font-size: 0.75rem !important;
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
        font-size: 0.75rem !important;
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

      /* Unified Full-Width Footer Bar */
      .st-key-rb_footer {{
        margin-top: 3rem !important;
        background-color: var(--rb-card) !important;
        border: 1px solid var(--rb-border) !important;
        border-radius: 18px !important;
        padding: 12px 20px !important;
        box-shadow: var(--rb-shadow) !important;
      }}
      .st-key-rb_footer [data-testid="stElementContainer"] {{
        margin-bottom: 0 !important;
      }}
      .stApp .rb-footer-copy {{
        font-size: 0.75rem !important;
        color: var(--rb-muted) !important;
        margin: 0 !important;
      }}
      .stApp .rb-footer-copy strong {{
        color: var(--rb-text) !important;
      }}
      .rb-footer-sep {{
        margin: 0 6px;
        opacity: 0.45;
      }}
      .rb-footer-links {{
        display: inline-flex;
        align-items: center;
        gap: 8px;
        flex-wrap: wrap;
      }}
      .rb-footer-link {{
        display: inline-flex;
        align-items: center;
        gap: 6px;
        border-radius: 9999px;
        border: 1px solid var(--rb-border);
        background: var(--rb-subtle);
        color: var(--rb-text) !important;
        padding: 5px 12px;
        font-size: 0.75rem !important;
        font-weight: 500;
        text-decoration: none !important;
      }}
      .rb-footer-link:hover {{
        border-color: var(--rb-border-strong);
      }}
      .st-key-footer_owner_btn button {{
        min-height: 31px !important;
        padding: 4px 12px !important;
        border-radius: 9999px !important;
        border: 1px solid var(--rb-border) !important;
        background-color: var(--rb-card) !important;
        display: inline-flex !important;
        align-items: center !important;
        gap: 5px !important;
      }}
      .st-key-footer_owner_btn button::before {{
        content: "";
        width: 13px;
        height: 13px;
        flex-shrink: 0;
        background-image: {lock_uri};
        background-repeat: no-repeat;
        background-position: center;
        background-size: 13px 13px;
      }}
      .st-key-footer_owner_btn button p {{
        font-size: 0.75rem !important;
        color: var(--rb-muted) !important;
        margin: 0 !important;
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
            st.markdown(_html_block(card_html), unsafe_allow_html=True)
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
    with st.container(key="rb_header"):
        with st.container(
            horizontal=True,
            horizontal_alignment="distribute",
            vertical_alignment="center",
            gap="medium",
            key="rb_header_inner",
        ):
            with st.container(
                horizontal=True,
                vertical_alignment="center",
                gap="small",
                width="content",
                key="rb_brand_grp",
            ):
                st.button(
                    "RoleBridge",
                    key="nav_home_btn",
                    on_click=_reset_all_callback,
                    type="tertiary",
                    width="content",
                    help="Go to Home",
                )
                st.markdown(
                    '<span class="rb-nav-slogan">Local tech. Global remote.</span>',
                    unsafe_allow_html=True,
                    width="content",
                )

            with st.container(width="content", key="rb_tab_wrap"):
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

            with st.container(
                horizontal=True,
                horizontal_alignment="right",
                vertical_alignment="center",
                gap="small",
                width="content",
                key="rb_header_actions",
            ):
                toggle_help = (
                    "Switch to light mode"
                    if st.session_state["rb_theme"] == "dark"
                    else "Switch to dark mode"
                )
                if st.button(
                    " ",
                    key="theme_toggle_btn",
                    width="content",
                    help=toggle_help,
                ):
                    st.session_state["rb_theme"] = (
                        "light" if st.session_state["rb_theme"] == "dark" else "dark"
                    )
                    st.rerun()

                st.button(
                    "Reset",
                    key="header_reset_btn",
                    width="content",
                    on_click=_reset_all_callback,
                )

    active_tab = st.session_state["rb_tab"]
    is_launchpad = (not has_searched) and (active_tab != "Saved")

    # Search Command Bar Helper
    def _render_search_bar(centered_launchpad: bool) -> None:
        wrapper = (
            st.container(key="rb_launchpad_wrap")
            if centered_launchpad
            else st.container(key="rb_workspace_search_wrap")
        )
        with wrapper:
            with st.container(key="rb_search_card"):
                c_role, c_city, c_recency, c_btn = st.columns(
                    [4.3, 2.5, 2.1, 1.35],
                    vertical_alignment="center",
                    gap="small",
                )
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
                        key="search_submit_btn",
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
                        f'<p class="rb-quota-line" style="color:var(--rb-danger) !important;">You\'ve used all {search_limit} searches allowed for today. Check back at 00:00 UTC.</p>',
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
            _html_block(
                """
                <div class="rb-launchpad-hero">
                  <p class="rb-eyebrow">Local tech. Global remote.</p>
                  <h1 class="rb-display-title">Find verified tech roles in Pakistan &amp; remote</h1>
                  <p class="rb-subtitle">
                    Search live on-site and hybrid roles across Pakistan alongside worldwide remote opportunities.
                  </p>
                </div>
                """
            ),
            unsafe_allow_html=True,
        )
        _render_search_bar(centered_launchpad=True)

        if st.session_state["rb_error"]:
            st.error(st.session_state["rb_error"])

        with st.container(
            horizontal=True,
            horizontal_alignment="center",
            vertical_alignment="center",
            wrap=True,
            gap="small",
            key="rb_popular_roles",
        ):
            st.markdown(
                '<span class="rb-popular-label">Popular roles:</span>',
                unsafe_allow_html=True,
                width="content",
            )
            for idx, role in enumerate(QUICK_ROLES):
                st.button(
                    role,
                    key=f"chip_{idx}",
                    width="content",
                    disabled=is_exhausted,
                    on_click=_fill_role_callback,
                    args=(role,),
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
                    with st.container(
                        horizontal=True,
                        horizontal_alignment="distribute",
                        vertical_alignment="center",
                        key="rb_filters_head",
                    ):
                        st.markdown("**Filters**", width="content")
                        if st.button("Reset Filters", key="rail_reset_filters_btn", width="content"):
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

    # Unified Full-Width Footer Bar
    github_svg = (
        '<svg viewBox="0 0 24 24" fill="currentColor" width="14" height="14" aria-hidden="true">'
        '<path fill-rule="evenodd" clip-rule="evenodd" '
        'd="M12 2C6.477 2 2 6.484 2 12.017c0 4.425 2.865 8.18 6.839 9.504.5.092.682-.217.682-.483 '
        '0-.237-.008-.868-.013-1.703-2.782.605-3.369-1.343-3.369-1.343-.454-1.158-1.11-1.466-1.11-1.466-'
        '.908-.62.069-.608.069-.608 1.003.07 1.53 1.032 1.53 1.032.892 1.53 2.341 1.088 2.91.832.092-.647.'
        '35-1.088.636-1.338-2.22-.253-4.555-1.113-4.555-4.951 0-1.093.39-1.988 1.029-2.688-.103-.253-.446-'
        '1.272.098-2.65 0 0 .84-.27 2.75 1.026A9.564 9.564 0 0 1 12 6.844a9.59 9.59 0 0 1 2.504.337c1.909-'
        '1.296 2.747-1.027 2.747-1.027.546 1.379.202 2.398.1 2.651.64.7 1.028 1.595 1.028 2.688 0 3.848-'
        '2.339 4.695-4.566 4.943.359.309.678.92.678 1.855 0 1.338-.012 2.419-.012 2.747 0 .268.18.58.688.'
        '482A10.019 10.019 0 0 0 22 12.017C22 6.484 17.522 2 12 2Z"/></svg>'
    )
    linkedin_svg = (
        '<svg viewBox="0 0 24 24" fill="currentColor" width="14" height="14" aria-hidden="true">'
        '<path d="M19 3a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h14m-.5 '
        '15.5v-5.3a3.26 3.26 0 0 0-3.26-3.26c-.85 0-1.84.52-2.28 1.3v-1.11h-2.79v8.37h2.79v-4.93c0-.77.'
        '62-1.4 1.39-1.4a1.4 1.4 0 0 1 1.4 1.4v4.93h2.75M6.88 8.56a1.68 1.68 0 0 0 1.68-1.68c0-.93-.75-'
        '1.69-1.68-1.69a1.69 1.69 0 0 0-1.69 1.69c0 .93.76 1.68 1.69 1.68m1.39 9.94v-8.37H5.5v8.37h2.77Z"/>'
        '</svg>'
    )
    with st.container(key="rb_footer"):
        with st.container(
            horizontal=True,
            horizontal_alignment="distribute",
            vertical_alignment="center",
            wrap=True,
            gap="medium",
            key="rb_footer_inner",
        ):
            st.markdown(
                _html_block(
                    '<p class="rb-footer-copy">'
                    '<strong>RoleBridge</strong>'
                    '<span class="rb-footer-sep">·</span>'
                    'Local tech. Global remote.'
                    '<span class="rb-footer-sep">·</span>'
                    'Made by <strong>BilalHaider</strong>'
                    '</p>'
                ),
                unsafe_allow_html=True,
                width="content",
            )
            with st.container(
                horizontal=True,
                horizontal_alignment="right",
                vertical_alignment="center",
                gap="small",
                width="content",
                key="rb_footer_actions",
            ):
                st.markdown(
                    _html_block(
                        f'<div class="rb-footer-links">'
                        f'<a class="rb-footer-link" href="https://github.com/bilalhaider-ds" '
                        f'target="_blank" rel="noopener noreferrer">{github_svg}<span>GitHub</span></a>'
                        f'<a class="rb-footer-link" href="https://www.linkedin.com/in/bilalhaider-ds" '
                        f'target="_blank" rel="noopener noreferrer">{linkedin_svg}<span>LinkedIn</span></a>'
                        f'</div>'
                    ),
                    unsafe_allow_html=True,
                    width="content",
                )
                if is_owner:
                    if st.button("Lock", key="footer_owner_btn", width="content", help="Sign out of owner mode"):
                        st.session_state["rb_is_owner"] = False
                        st.rerun()
                else:
                    if st.button("Owner", key="footer_owner_btn", width="content", help="Owner unlock"):
                        _owner_unlock_dialog()


if __name__ == "__main__":
    main()
