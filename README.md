<div align="center">

# RoleBridge

**Local tech. Global remote.** — Find verified technology jobs in Pakistan (on-site & hybrid) and worldwide remote roles across a Streamlit web app, React + FastAPI workspace, or terminal CLI.

[![Live App](https://img.shields.io/badge/Streamlit-Live%20App-FF4B4B?logo=streamlit&logoColor=white)](https://rolebridge.streamlit.app)
[![Python](https://img.shields.io/badge/Python-3.12+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/Frontend-React%20%2B%20Tailwind-61DAFB?logo=react&logoColor=111111)](https://react.dev/)
[![uv](https://img.shields.io/badge/Package%20Manager-uv-DE5FE9?logo=uv&logoColor=white)](https://docs.astral.sh/uv/)

**Live Streamlit App:** [https://rolebridge.streamlit.app](https://rolebridge.streamlit.app)

[Features](#-features) • [Data Sources & APIs](#-data-sources--apis) • [Quick Start](#-quick-start) • [Architecture](#-architecture) • [Configuration](#-configuration) • [Project Structure](#-project-structure) • [Troubleshooting](#-troubleshooting)

</div>

---

## Overview

**RoleBridge** helps software engineers, data/AI practitioners, cloud/DevOps engineers, and cybersecurity specialists search live tech openings without repetitive query juggling.

It pairs a fast multi-provider job aggregation pipeline (**OpenWebNinja JSearch**, **SkillzDunya Pakistan Jobs**, **Remotive**, **Jobicy**, **Arbeitnow**, plus optional **SearchApi.io** and **SerpApi** Google Jobs) with an **OpenRouter + LangChain** natural-language refinement tool, 30-minute SQLite response caching, burst + daily quota protection, and a revocable owner passkey bypass.

> **Live Deployment:** Open [rolebridge.streamlit.app](https://rolebridge.streamlit.app) to use the hosted Streamlit app directly.

---

## 🔌 Data Sources & APIs

RoleBridge automatically routes searches across primary and free no-key APIs so both **Pakistan physical/hybrid** and **Worldwide remote** listings keep working even if primary quotas hit `429`:

| Platform | Coverage | Mode | API Key / Auth | Purpose in RoleBridge |
|---|---|---|---|---|
| **OpenWebNinja JSearch** | Pakistan + Worldwide Remote | Primary | `JSEARCH_API_KEY` | Main Google-for-Jobs aggregator with 5-min cooldown circuit breaker on `429` |
| **SkillzDunya Jobs API** | Pakistan (Lahore, Karachi, Islamabad, etc.) | Automatic PK Fallback | **Free · No Key Needed** | Physical & hybrid Pakistan listings (`?status=open`, city & IT tech-role relevance filtering, `Load more` pagination) |
| **Remotive API** | Worldwide Remote | Automatic Remote Fallback | **Free · No Key Needed** | Live curated remote engineering, data, DevOps & security jobs |
| **Jobicy API** | Worldwide Remote | Automatic Remote Fallback | **Free · No Key Needed** | Tag-filtered remote tech roles with salary & job-type metadata |
| **Arbeitnow API** | Europe & Global Remote | Automatic Remote Fallback | **Free · No Key Needed** | Remote engineering & tech listings with multi-page `Load more` pagination |
| **SearchApi.io** (`google_jobs`) | Pakistan + Global Remote | Optional Google Jobs | `SEARCHAPI_KEY` *(optional)* | Optional extra Google Jobs fallback (email/GitHub signup, no phone OTP) |
| **SerpApi** (`google_jobs`) | Pakistan + Global Remote | Optional Google Jobs | `SERPAPI_KEY` *(optional)* | Optional extra Google Jobs fallback |
| **OpenRouter API** | Natural-language reasoning | Refine & CLI | `OPENROUTER_API_KEY` | Powers LangChain natural-language refinement & terminal CLI (`filter_current_jobs` fallback handles simple rules locally) |

---

## ✨ Features

| | Feature | Description |
|---:|---|---|
| 🌐 | **Live Streamlit App** | Hosted at [rolebridge.streamlit.app](https://rolebridge.streamlit.app) with two-phase Launchpad, KPI metrics, tabs, and saved bookmarks |
| 🌍 | **Dual-location strategy** | Searches Pakistan on-site/hybrid listings (`country="pk"` + SkillzDunya) alongside worldwide remote roles (`country="all"`, Remotive, Jobicy, Arbeitnow) |
| ⚡ | **Chunked fast search** | Loads `10` JSearch listings per initial bucket (with recency fallback `today` → `week` → `month`) + **Load more** on-demand pagination |
| 🔄 | **Zero-key resilience** | Automatic fallback to **SkillzDunya** (Pakistan) and **Remotive / Jobicy / Arbeitnow** (Remote) + 30-min SQLite `search_cache` |
| 🔎 | **In-session refinements** | Hybrid fast local parser + OpenRouter LangChain `filter_current_jobs` tool, plus sidebar Location Mode & Job Type filters |
| 🛡️ | **Quota, burst & owner bypass** | Per-IP burst guard (`5` writes / `25` reads per `10s`), SQLite `5` searches/day & `15` refinements/day limits, and `HMAC` passkey unlock |
| 🔒 | **Security & XSS hygiene** | Plain-text rendering only, strict `http://`/`https://` `apply_link` checks, `HttpOnly` owner session cookies, and parameterized SQL |
| 🖥️ | **Three interfaces** | Run as a **Streamlit app**, a **React + FastAPI** web workspace, or an interactive **CLI** agent |

---

## 🚀 Quick Start

### Prerequisites

- Python **3.12+**
- [uv](https://docs.astral.sh/uv/getting-started/installation/) package manager
- Node.js **20+** (only needed for the optional React frontend)
- An [OpenWebNinja JSearch API key](https://www.openwebninja.com/)
- An [OpenRouter API key](https://openrouter.ai/)

### Installation

```bash
git clone https://github.com/bilalhaider-ds/job-search-agent.git
cd job-search-agent
uv sync
```

### Environment Setup

Copy [`.env.example`](.env.example) to `.env` in the repository root and add your keys:

```dotenv
JSEARCH_API_KEY=your_openwebninja_api_key
OPENROUTER_API_KEY=your_openrouter_api_key
OWNER_PASSKEY=your_strong_owner_passkey
DAILY_SEARCH_LIMIT=5
DAILY_REFINE_LIMIT=15
TRUST_PROXY=false
COOKIE_SECURE=false

# Free Fallback URLs (no API key needed)
SKILLZDUNYA_URL=https://skillzdunya.com/api/v1/jobs
REMOTIVE_URL=https://remotive.com/api/remote-jobs
JOBICY_URL=https://jobicy.com/api/v2/remote-jobs
ARBEITNOW_URL=https://www.arbeitnow.com/api/job-board-api

# Optional Google Jobs Fallbacks
SEARCHAPI_URL=https://www.searchapi.io/api/v1/search
SEARCHAPI_KEY=
SERPAPI_URL=https://serpapi.com/search.json
SERPAPI_KEY=
```

> Never commit `.env`, `.env.*`, `.streamlit/secrets.toml`, or `usage_quota.db*` — all are ignored in [`.gitignore`](.gitignore).

### Run Option 1: Streamlit App (Local & Cloud)

```bash
uv run streamlit run streamlit_app.py
```

For **Streamlit Community Cloud** deployment:
1. Select `bilalhaider-ds/job-search-agent` (`main` branch), **Main file path:** `streamlit_app.py`, **Python version:** `3.12`.
2. Paste your keys into **App Settings → Secrets** using [`.streamlit/secrets.toml.example`](.streamlit/secrets.toml.example).

### Run Option 2: FastAPI Backend + React Frontend

Start the FastAPI backend:

```bash
uv run uvicorn api_server:app --host 127.0.0.1 --port 8000
```

Start the React + Tailwind + Framer Motion frontend in another terminal:

```bash
cd frontend
npm install
npm run dev
```

### Run Option 3: Terminal CLI Agent

```bash
uv run python search_agent_project.py
```

CLI commands: `reset` (clears session history & cache), `exit` / `quit` / `q` (exits).

---

## 🧭 Architecture

```mermaid
flowchart LR
    U[User: Streamlit / React / CLI] --> S{Search or Refine}
    S -->|Initial Search / Load More| C[(30m SQLite search_cache)]
    C -->|Cache Miss| J[Primary: OpenWebNinja JSearch]
    J -->|PK + Remote Results| D[Deduplicated 9-Field Listings]
    J -->|429 Cooldown / Empty| FB[Free Fallback APIs]
    FB -->|Pakistan Physical| SD[SkillzDunya + Optional SearchApi / SerpApi]
    FB -->|Worldwide Remote| RM[Remotive + Jobicy + Arbeitnow]
    SD --> D
    RM --> D
    S -->|Natural-Language Refine| R[Local Parser + OpenRouter LangChain]
    C --> Q[(SQLite usage_quota.db + Burst Limit)]
    R --> Q
```

### Default Search & Resilience Strategy

- **Pakistan (`country="pk"`, `remote_only=False`):** Queries physical, on-site, and hybrid roles (`today` → `week` → `month` fallback). If JSearch hits `429` or returns empty, automatically pulls IT/tech listings from **SkillzDunya** (plus optional **SearchApi.io** / **SerpApi**).
- **Remote (`remote_only=True`):** Searches `country="all"` first and expands via **Load more** (`/api/search/more`) or free public feeds (**Remotive**, **Jobicy**, **Arbeitnow**).
- **Caching, Deduplication & Caps:** Caches normalized API responses in SQLite `search_cache` for `30` minutes (`1800s`), deduplicates by `apply_link` (with title/company/location fallback), and caps each bucket at `90` listings (`24` displayed initially with **Show more** and **Load more** expansion up to stage `2`).

---

## ⚙️ Configuration

| Variable | Required | Default | Purpose |
|---|:---:|---|---|
| `JSEARCH_API_KEY` | Yes | — | Authenticates requests to OpenWebNinja JSearch |
| `OPENROUTER_API_KEY` | Yes | — | Authenticates OpenRouter requests for refinements / CLI |
| `SKILLZDUNYA_URL` | No | `https://skillzdunya.com/api/v1/jobs` | Free zero-key Pakistan jobs API endpoint (`https://` only) |
| `REMOTIVE_URL` | No | `https://remotive.com/api/remote-jobs` | Free zero-key Remotive remote jobs endpoint (`https://` only) |
| `JOBICY_URL` | No | `https://jobicy.com/api/v2/remote-jobs` | Free zero-key Jobicy remote jobs endpoint (`https://` only) |
| `ARBEITNOW_URL` | No | `https://www.arbeitnow.com/api/job-board-api` | Free zero-key Arbeitnow remote jobs endpoint (`https://` only) |
| `SEARCHAPI_URL` | No | `https://www.searchapi.io/api/v1/search` | Optional SearchApi.io Google Jobs endpoint |
| `SEARCHAPI_KEY` | No | — | Optional SearchApi.io API key (no phone verification required) |
| `SERPAPI_URL` | No | `https://serpapi.com/search.json` | Optional SerpApi Google Jobs endpoint |
| `SERPAPI_KEY` | No | — | Optional SerpApi API key |
| `JSEARCH_COOLDOWN_SECONDS` | No | `300` | Circuit-breaker cooldown in seconds after JSearch `429` |
| `LLM_MODEL` | No | `nvidia/nemotron-3.5-lightning:free` | Primary OpenRouter model |
| `LLM_FALLBACK_MODEL` | No | — | Optional fallback OpenRouter model on HTTP `429` |
| `OWNER_PASSKEY` | No | — | Enables unlimited Owner Unlock (`503` if unset) |
| `DAILY_SEARCH_LIMIT` | No | `5` | Daily search quota per user (UTC day) |
| `DAILY_REFINE_LIMIT` | No | `15` | Daily refinement quota per user (UTC day) |
| `OWNER_SESSION_DAYS` | No | `30` | FastAPI owner cookie session lifetime in days |
| `COOKIE_SECURE` | No | `false` | Set `true` in HTTPS production |
| `TRUST_PROXY` | No | `false` | Set `true` behind a trusted reverse proxy (`X-Forwarded-For`) |
| `FRONTEND_ORIGIN` | No | — | Optional extra CORS origin alongside `localhost:5173` / `127.0.0.1:5173` |

---

## 🗂️ Project Structure

```text
.
├── streamlit_app.py                  # Streamlit Community Cloud entry point
├── streamlit_component/              # Built Vite bundle served inside Streamlit Cloud
├── api_server.py                     # FastAPI backend + SQLite quota/cache/auth + fallbacks
├── search_agent_project.py           # Interactive terminal CLI job search agent
├── frontend/                         # React + TypeScript + Tailwind CSS + Framer Motion UI
│   ├── src/
│   │   ├── components/               # Header, Launchpad, SearchFilterBar, KpiStrip, LeftSidebar, JobCard, OwnerUnlockModal, Footer
│   │   ├── services/jobSearchService.ts
│   │   ├── styles/tokens.css         # Light & Dark semantic CSS tokens
│   │   ├── types/job.ts
│   │   └── utils/jobHelpers.ts
│   └── package.json
├── .streamlit/
│   ├── config.toml                   # Streamlit light theme & headless server config
│   └── secrets.toml.example          # Template for Streamlit Cloud Secrets
├── requirements.txt                  # Exported dependencies for Streamlit Cloud
├── pyproject.toml                    # Python metadata & uv dependencies
├── uv.lock                           # Locked Python dependencies
├── .env.example                      # Local environment variable template
├── .python-version                   # Python 3.12
└── .gitignore                        # Ignores .env, .streamlit/secrets.toml, usage_quota.db*
```

---

## 🔧 Troubleshooting

<details>
<summary><strong>Missing API key error</strong></summary>

Ensure `JSEARCH_API_KEY` and `OPENROUTER_API_KEY` are set in `.env` (for local runs) or in **App Settings → Secrets** on Streamlit Community Cloud.

</details>

<details>
<summary><strong>Daily search limit reached (5/5 used)</strong></summary>

Non-owner users are limited to `5` live searches per UTC day (`00:00 UTC` reset). Sidebar filters, job type filters, and the `Saved` tab remain usable without consuming quota.

</details>

<details>
<summary><strong>Owner unlock returns 503 or 429</strong></summary>

`503` means `OWNER_PASSKEY` is not set on the server. `429` means `5` consecutive failed passkey attempts triggered the 15-minute lockout.

</details>

---

<div align="center">

Made by **BilalHaider** · [GitHub](https://github.com/bilalhaider-ds) · [LinkedIn](https://www.linkedin.com/in/bilalhaider-ds)

</div>
