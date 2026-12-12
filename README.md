# RoleBridge

**Local tech. Global remote.** — Tech job search workspace covering physical/hybrid roles in Pakistan alongside worldwide remote roles.

## Ship on Streamlit Community Cloud

1. Push this repository to GitHub (make sure `.env`, `.streamlit/secrets.toml`, and `usage_quota.db` are **not** committed — they are already in `.gitignore`).
2. Go to [share.streamlit.io](https://share.streamlit.io/) and create a new app:
   - **Repository:** `<your-username>/job-search-agent`
   - **Branch:** `main`
   - **Main file path:** `streamlit_app.py`
3. In **App Settings → Secrets**, paste the keys from [`.streamlit/secrets.toml.example`](.streamlit/secrets.toml.example) with your real values (`JSEARCH_API_KEY`, `OPENROUTER_API_KEY`, `OWNER_PASSKEY`).

## Run Streamlit Locally

```bash
uv run streamlit run streamlit_app.py
```

## Optional: FastAPI + React Workspace

- Backend: `uv run uvicorn api_server:app --host 127.0.0.1 --port 8000`
- Frontend: `cd frontend && npm install && npm run dev`
- CLI Agent: `uv run python search_agent_project.py`

Made by [BilalHaider](https://github.com/bilalhaider-ds) · [LinkedIn](https://www.linkedin.com/in/bilalhaider-ds)
