# Job Search Agent

A conversational, terminal-based assistant for finding technology jobs. Describe the roles and locations you care about, and the agent searches live listings, applies practical filters, removes duplicate application links, and presents the results in a readable format.

It covers software engineering, data and AI, cloud and infrastructure, cybersecurity, QA, product, and other technology roles.

## What it can do

- Search by role, country, remote preference, employment type, and posting date.
- Look for both on-site or hybrid jobs in Pakistan and remote opportunities worldwide when that fits your request.
- Return useful listing details, including company, location, work mode, salary when available, posting time, source, and application link.
- Ask for missing search criteria instead of searching without a role.
- Retry transient API failures, cache repeated searches during a session, and limit duplicate application links.

Job availability and listing details depend on the search API. The agent reports returned listings; it does not guarantee that a job is still open.

## Requirements

- Python 3.12 or newer
- [uv](https://docs.astral.sh/uv/)
- An API key for [OpenWebNinja JSearch](https://www.openwebninja.com/) and an API key for [OpenRouter](https://openrouter.ai/)

## Quick start

```bash
git clone https://github.com/bilalhaider-ds/job-search-agent.git
cd job-search-agent
uv sync
```

Create a `.env` file in the project root:

```dotenv
JSEARCH_API_KEY=your_openwebninja_api_key
OPENROUTER_API_KEY=your_openrouter_api_key
# Optional; defaults to nvidia/nemotron-3.5-lightning:free
LLM_MODEL=nvidia/nemotron-3.5-lightning:free
```

Start the agent:

```bash
uv run python search_agent_project.py
```

The agent opens with questions about your target role, experience or job type, and preferred location. For example, you can ask for **mid-level data engineering roles in Lahore**, **remote AI/ML jobs**, or **full-time DevOps roles**. Type `reset` to start a fresh search or `exit` to quit.

## Search behavior

When you have not specified a tech role, the agent asks what you are looking for before searching. Unless you request a different location or only one work mode, it aims to search both physical/on-site or hybrid opportunities in Pakistan and remote jobs worldwide. You can narrow a search to a city, country, remote work, employment type, or posting date.

The search tool supports full-time, contract, part-time, and internship filters, and posting-date filters for today, the last three days, the last week, or the last month. Individual searches return up to 30 listings. Searches are subject to an eight-call limit per conversation turn.

## Configuration and privacy

Keep API keys in `.env`; do not commit them. The repository's `.gitignore` excludes `.env` files. Search requests go to OpenWebNinja JSearch, and model requests go to OpenRouter. Review those providers' terms and privacy policies before use.

## Troubleshooting

- **Missing API key:** Check that `.env` is in the repository root and that both `JSEARCH_API_KEY` and `OPENROUTER_API_KEY` are set.
- **No results:** Try a broader role name or a less restrictive posting-date filter. Results vary with the search provider's data.
- **Model/tool errors:** Check your OpenRouter key and access to the model configured in `LLM_MODEL`.

## Project layout

```text
.
├── search_agent_project.py   # Interactive agent and job-search tool
├── src/job_search_agent/     # Python package
├── pyproject.toml            # Project metadata and dependencies
└── uv.lock                  # Locked dependency versions
```

## License

No license is currently specified in this repository. Contact the repository owner before redistributing or reusing this project.
