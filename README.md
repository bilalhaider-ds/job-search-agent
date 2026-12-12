<div align="center">

# Job Search Agent

**Find technology jobs in Pakistan and worldwide — through a simple terminal conversation.**

[![Python](https://img.shields.io/badge/Python-3.12+-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![uv](https://img.shields.io/badge/Package%20Manager-uv-DE5FE9?logo=uv&logoColor=white)](https://docs.astral.sh/uv/)
[![LangChain](https://img.shields.io/badge/Powered%20by-LangChain-1C3C3C)](https://www.langchain.com/)
[![License](https://img.shields.io/badge/License-Unspecified-lightgrey)](#license)

[Features](#-features) • [Quick Start](#-quick-start) • [How It Works](#-how-it-works) • [Configuration](#-configuration) • [Troubleshooting](#-troubleshooting)

</div>

---

## Overview

**Job Search Agent** is a conversational, terminal-based assistant that helps you discover technology jobs with less repetitive searching.

Tell it the role, experience level, work mode, and location you want. It searches live listings through JSearch, adds practical filters, removes duplicate application links, and presents clear, grounded results without inventing listings.

> **Best for:** software developers, data professionals, cloud engineers, cybersecurity specialists, QA engineers, and anyone exploring technology careers.

## ✨ Features

| | Feature | Description |
|---:|---|---|
| 🎯 | **Role-aware search** | Supports software, data and AI, cloud, cybersecurity, QA, product, and specialized technology roles |
| 🌍 | **Dual-location strategy** | Finds Pakistan-based on-site or hybrid jobs and remote opportunities worldwide |
| 🔎 | **Flexible filters** | Narrow searches by country, city, remote work, employment type, and posting date |
| 🔗 | **Clean results** | Removes duplicate application links and includes apply links from returned listings |
| 💬 | **Interactive intake** | Asks for missing search details instead of running an unclear query |
| ⚡ | **Reliable retrieval** | Uses retries for transient failures and caches repeated searches during a session |
| 🛡️ | **Grounded output** | Lists only jobs returned by the search API — no fabricated listings |

## 🚀 Quick Start

### Prerequisites

- Python **3.12+**
- [uv](https://docs.astral.sh/uv/getting-started/installation/) package manager
- An [OpenWebNinja JSearch API key](https://www.openwebninja.com/)
- An [OpenRouter API key](https://openrouter.ai/)

### Installation

```bash
git clone https://github.com/bilalhaider-ds/job-search-agent.git
cd job-search-agent
uv sync
```

### Environment Setup

Create a `.env` file in the project root:

```dotenv
JSEARCH_API_KEY=your_openwebninja_api_key
OPENROUTER_API_KEY=your_openrouter_api_key

# Optional — this is the default model
LLM_MODEL=nvidia/nemotron-3.5-lightning:free
```

> 🔐 Never commit `.env` or share API keys. The repository ignores `.env` and `.env.*` files.

### Run the Agent

```bash
uv run python search_agent_project.py
```

The agent will ask for:

1. The technology field or role you want
2. Experience level or employment type
3. Your preferred Pakistani city or a remote/global search

## 💬 Example Conversations

```text
You > I am looking for junior Python developer jobs in Karachi.

You > Find remote AI and machine learning roles worldwide.

You > Search for full-time DevOps and cloud engineering jobs in Pakistan.

You > Show me cybersecurity internships.
```

| Command | Action |
|---|---|
| `reset` | Clear the session search history and start again |
| `exit` | Close the agent |
| `quit` | Close the agent |
| `q` | Close the agent |

## 🧭 How It Works

```mermaid
flowchart LR
    A[You describe your search] --> B[Agent gathers role and location]
    B --> C{Search mode}
    C -->|Pakistan| D[Physical / on-site / hybrid search]
    C -->|Global| E[Remote job search]
    D --> F[JSearch API]
    E --> F
    F --> G[Clean, deduplicate, and format results]
    G --> H[Terminal response]
```

### Default Search Strategy

- **Pakistan:** searches physical, on-site, and hybrid opportunities with `country="pk"`
- **Remote:** searches worldwide and major regions unless you specify another location
- **Recency:** defaults to the last week, with fallbacks to broader date ranges
- **Results:** returns up to 30 listings per search
- **Budget:** limits searches to eight tool calls per conversation turn

For a clearer search, include a city or country, an experience level, and a work mode in your request.

## ⚙️ Configuration

| Variable | Required | Default | Purpose |
|---|:---:|---|---|
| `JSEARCH_API_KEY` | Yes | — | Authenticates requests to OpenWebNinja JSearch |
| `OPENROUTER_API_KEY` | Yes | — | Authenticates model requests through OpenRouter |
| `LLM_MODEL` | No | `nvidia/nemotron-3.5-lightning:free` | Selects the OpenRouter model |

Supported job-type filters:

```text
FULLTIME  CONTRACTOR  PARTTIME  INTERN
```

Supported posting-date filters:

```text
all  today  3days  week  month
```

## 🗂️ Project Structure

```text
.
├── search_agent_project.py       # Interactive agent and JSearch tool
├── src/
│   └── job_search_agent/
│       └── __init__.py           # Package entry placeholder
├── pyproject.toml                # Project metadata and dependencies
├── uv.lock                       # Reproducible dependency versions
├── .python-version               # Python version
└── .gitignore                    # Local secrets and generated files
```

## 🔧 Troubleshooting

<details>
<summary><strong>Missing API key error</strong></summary>

Confirm that `.env` is in the repository root and both required variables are set:

```dotenv
JSEARCH_API_KEY=your_key
OPENROUTER_API_KEY=your_key
```

</details>

<details>
<summary><strong>No jobs returned</strong></summary>

Try a broader role title, remove a restrictive city or country, or use `date_posted="month"`. Availability depends on the JSearch provider's live data.

</details>

<details>
<summary><strong>OpenRouter or model error</strong></summary>

Verify that your OpenRouter key is valid and that the model in `LLM_MODEL` is available to your account.

</details>

<details>
<summary><strong>The package command does not start the interactive agent</strong></summary>

The current package entry is a placeholder. Start the implemented agent explicitly:

```bash
uv run python search_agent_project.py
```

</details>

## Privacy and API Services

The agent sends search queries to **OpenWebNinja JSearch** and model prompts to **OpenRouter**. Do not include confidential or sensitive information in prompts. Review both providers' terms and privacy policies before use.

## License

<div align="center">

No license is currently specified in this repository. **Contact the repository owner before redistributing or reusing the project.**

</div>
