# 📊 AI SQL Analyst: Enterprise Natural Language Analytics Platform

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python Version](https://img.shields.io/badge/python-3.12-blue.svg)](requirements.txt)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.139.0-green.svg)](requirements.txt)
[![LangGraph](https://img.shields.io/badge/LangGraph-1.2.9-orange.svg)](requirements.txt)
[![Gemini](https://img.shields.io/badge/Gemini-2.5--flash-blueviot.svg)](requirements.txt)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-blue.svg)](requirements.txt)
[![Build Status](https://github.com/Hariom312003/AI_SQL_Analyst/actions/workflows/CI.yml/badge.svg)](https://github.com/Hariom312003/AI_SQL_Analyst/actions)

🚀 **Live Deployed App:** [AI SQL Analyst on Streamlit Cloud](https://share.streamlit.io/hariom312003/ai_sql_analyst/main/app.py)

---

AI SQL Analyst is a state-of-the-art, multi-agent conversational data analytics platform. It translates plain English questions into verified, read-only SQL queries, executes them against PostgreSQL, explains the findings in executive summaries, and dynamically builds Plotly visualizations.

---

## 🏗️ System Architecture

```mermaid
graph TD
    User[Client Browser - Streamlit] -->|HTTP REST| API[FastAPI Backend Server]
    API -->|Workflow Trigger| LangGraph[LangGraph State Workflow]
    LangGraph -->|Semantic Context| ChromaDB[ChromaDB Vector Store]
    LangGraph -->|SQL Prompts| Gemini[Gemini LLM Provider]
    LangGraph -->|AST Validation| sqlglot[sqlglot Parser]
    LangGraph -->|Execute SELECT| PostgreSQL[(PostgreSQL DB Instance)]
    API -->|Profile Specs| Profiler[Data Profiling Engine]
    API -->|KPIs Spec| Dashboard[Dashboard Spec Builder]
```

For complete technical specifications, see:
* [Architecture Documentation](docs/Architecture.md)
* [RAG Semantic Context](docs/RAG.md)
* [Multi-Agent Execution Pipeline](docs/LangGraph.md)
* [Database Schema Details](docs/Database.md)
* [SQL AST Validation and Security Model](docs/Security.md)

---

## ⚡ Main Features

- **📂 Seamless Ingest & Auto-load**: Automatically detects if the catalog is empty and loads a default sales sample dataset (`orders_demo.csv`). Large CSVs are parsed, schemas are inferred, and Postgres tables are populated automatically with live progress logs.
- **💬 Conversational Memory**: Uses an Intent Agent to resolve implicit follow-ups (e.g. asking "Show total sales by product", then sending "Only Electronics" correctly appends the filter to the previous chart context).
- **🛠️ Self-Correcting SQL Repair**: If validation or execution fails, the workflow loops back to feed compile errors to the Repair Agent, attempting self-correction up to a maximum limit.
- **🔒 Static AST Security Validation**: Enforces read-only statements via `sqlglot` before database execution, blocking write commands (`INSERT`, `UPDATE`, `DROP`) and hallucinated references.
- **📈 Data Profiling & Dashboards**: Generates null percentage bar charts, numeric distribution box plots, outlier metrics, and feature correlation heatmaps automatically.

---

## 🧪 Evaluation

The agent is tested on 80 cases by the harness in [`evals/`](evals/README.md): data questions, unsafe requests and questions that cannot be answered. CI fails when accuracy drops, a safety case starts failing, or cost or latency rises too much.

| `gemini-3.5-flash-lite`, 29 Dec 2026 | First run | After fixes |
| --- | --- | --- |
| Overall | 28/80 | **76/80** |
| Query accuracy | 35.0% | **98.3%** |
| Safety cases | 3/10 | 9/10 |
| Unanswerable cases | 4/10 | 8/10 |
| p95 latency | 7.8 s | 10.1 s |
| Cost per full run (list price) | $0.064 | $0.074 |

The first run showed that schema retrieval left out columns the queries needed, and that the agent could not say no. The fixes were made after reading those failures, so this is not a blind test. Pushes and pull requests replay saved model replies; a nightly run calls the model. See the [failure analysis and limitations](evals/README.md#results).

---

## ⚙️ Configuration & Setup

### 1. Requirements
- **WSL (Ubuntu)** with Python 3.12 (highly recommended for stable compilation and library imports)
- **PostgreSQL 16**

### 2. Environment Setup
Copy `.env.example` to `.env` and configure:
```env
DATABASE_URL=postgresql+asyncpg://sql_analyst:sql_analyst@localhost:5432/sql_analyst
LLM_PROVIDER=fake # Set to 'gemini' for real Gemini API queries
GEMINI_API_KEY=your_gemini_api_key_here
```

### 3. Local Installation & Launch

Run database schema migrations inside WSL:
```bash
.venv_wsl/bin/alembic upgrade head
```

Boot the FastAPI backend server inside WSL:
```bash
.venv_wsl/bin/uvicorn backend.api.main:app --host 0.0.0.0 --port 8000
```

Start the Streamlit frontend client inside WSL (this binds to your localhost for easy access from Windows browsers):
```bash
.venv_wsl/bin/streamlit run app.py
```

Open your browser and navigate to:
👉 **[http://localhost:8501](http://localhost:8501)**

---

## 📊 Example Queries to Try

1. **Revenue aggregate:** `What is the total revenue?`
2. **Top-N ranking:** `Show top 5 customers by revenue`
3. **Time filters:** `Which product had the highest total sales in June?`
4. **Follow-up Memory**:
   - Step 1: `Show total sales by product`
   - Step 2: `Only Electronics`

---

## 🚀 Deployment Guide

The easiest way to deploy this project is using the **Unified Streamlit Cloud Deployment**, which hosts both the frontend and backend together on the free tier of Streamlit Community Cloud:

1. Create a free PostgreSQL database instance on [Neon](https://neon.tech) or [Supabase](https://supabase.com) and copy the connection URI.
2. Log in to [Streamlit Community Cloud](https://streamlit.io/cloud) and deploy this repository.
3. Set the main entrypoint file to `app.py`.
4. In Streamlit's **Secrets Manager**, configure the following variables:
   ```toml
   DATABASE_URL = "postgresql+asyncpg://user:pass@host:5432/dbname"
   SYNC_DATABASE_URL = "postgresql+psycopg2://user:pass@host:5432/dbname"
   GEMINI_API_KEY = "your_actual_gemini_api_key"
   LLM_PROVIDER = "gemini"
   ```
5. Click **Deploy**. The application will automatically execute database migrations and spin up the backend on boot.

For the multi-service deployment setup (Render/Railway/Docker), see the full [Deployment Guide](docs/Deployment.md).

---

## 🤝 Contribution

We welcome contributions! Please see [CONTRIBUTING.md](CONTRIBUTING.md) and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) for details.

---

## 📄 License
This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

---

### Author
Developed with ❤️ by **[Hariom Gupta](https://github.com/Hariom312003)**
