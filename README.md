<div align="center">

# RoleBridge

**Local tech. Global remote.** — Find verified technology jobs in Pakistan (on-site & hybrid) and worldwide remote roles across a Streamlit web app, React + FastAPI workspace, or terminal CLI.

[![Live App](https://img.shields.io/badge/Streamlit-Live%20App-FF4B4B?logo=streamlit&logoColor=white)](https://rolebridge.streamlit.app)
[![Python](https://img.shields.io/badge/Python-3.12+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/Backend-FastAPI-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![React](https://img.shields.io/badge/Frontend-React%20%2B%20Tailwind-61DAFB?logo=react&logoColor=111111)](https://react.dev/)
[![uv](https://img.shields.io/badge/Package%20Manager-uv-DE5FE9?logo=uv&logoColor=white)](https://docs.astral.sh/uv/)

**Live Streamlit App:** [https://rolebridge.streamlit.app](https://rolebridge.streamlit.app)

[Features](#-features) • [Quick Start](#-quick-start) • [Architecture](#-architecture) • [Configuration](#-configuration) • [Project Structure](#-project-structure) • [Troubleshooting](#-troubleshooting)

</div>

---

## Overview

**RoleBridge** helps software engineers, data/AI practitioners, cloud/DevOps engineers, and cybersecurity specialists search live tech openings without repetitive query juggling.

It pairs a deterministic **OpenWebNinja JSearch** search pipeline (Pakistan physical/hybrid + worldwide remote) with an optional **LangChain + OpenRouter** natural-language refinement tool, session-isolated caching, SQLite daily quota enforcement, and a revocable owner passkey bypass.

> **Live Deployment:** Open [rolebridge.streamlit.app](https://rolebridge.streamlit.app) to use the hosted Streamlit app directly.

---

## ✨ Features

| | Feature | Description |
|---:|---|---|
| 🌐 | **Live Streamlit App** | Hosted at [rolebridge.streamlit.app](https://rolebridge.streamlit.app) with two-phase Launchpad, KPI metrics, tabs, and saved bookmarks |
| 🌍 | **Dual-location strategy** | Searches Pakistan on-site/hybrid listings (`country="pk"`) alongside worldwide remote roles (`country="all"`, `gb`) |
| ⚡ | **Deterministic fast search** | `POST /api/search` and Streamlit search call JSearch directly with smart recency fallbacks (`today` → `week` → `month`) |
| 🔎 | **In-session refinements** | Natural-language filtering (`filter_current_jobs`) plus client-side Location Mode and Job Type controls |
| 🛡️ | **Daily quota & owner bypass** | SQLite-backed `5` searches/day and `15` refinements/day limits with `HMAC` passkey unlock and brute-force lockout |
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
    S -->|Structured Search| J[Deterministic JSearch Pipeline]
    J --> PK[Pakistan On-site & Hybrid]
    J --> RM[Worldwide Remote]
    S -->|Natural-Language Refine| R[LangChain filter_current_jobs Tool]
    J --> Q[(SQLite usage_quota.db)]
    R --> Q
    PK --> D[Deduplicated 9-Field Listings]
    RM --> D
```

### Default Search Strategy

- **Pakistan (`country="pk"`, `remote_only=False`):** Searches physical, on-site, and hybrid roles, automatically falling back from `today` → `week` (if 0 jobs) → `month` (if fewer than 5 jobs).
- **Remote (`remote_only=True`):** Searches `country="all"` (plus `country="gb"` when results are sparse) with the same recency fallback in Remote-Only mode.
- **Deduplication & Caps:** Deduplicates by `apply_link` (with title/company/location fallback) and caps each bucket at `60` listings (`24` displayed initially with **Show more**).

---

## ⚙️ Configuration

| Variable | Required | Default | Purpose |
|---|:---:|---|---|
| `JSEARCH_API_KEY` | Yes | — | Authenticates requests to OpenWebNinja JSearch |
| `OPENROUTER_API_KEY` | Yes | — | Authenticates OpenRouter requests for refinements / CLI |
| `LLM_MODEL` | No | `nvidia/nemotron-3.5-lightning:free` | Primary OpenRouter model |
| `LLM_FALLBACK_MODEL` | No | — | Optional fallback OpenRouter model on HTTP `429` |
| `OWNER_PASSKEY` | No | — | Enables unlimited Owner Unlock (`503` if unset) |
| `DAILY_SEARCH_LIMIT` | No | `5` | Daily JSearch quota per user (UTC day) |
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
├── api_server.py                     # Session-isolated FastAPI backend + SQLite quota/auth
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
