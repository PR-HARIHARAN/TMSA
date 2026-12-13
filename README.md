# TMSA — Talent Market Scout Agent

A human-in-the-loop **LangGraph** agent that takes a hiring request (`role`, `location`, optional `seniority`, `remote`, `currency`) and builds an evidence-backed talent market brief in JSON and Markdown.

---

## How It Works

1. **General Chat & Intake (`general_chat`, `intake_request`):** Accepts either a plain chat message (calling `start_market_scout`) or a structured `HiringRequest`.
2. **Clarity Check & Pause (`assess_request`, `ask_user`):** If role or location is too broad (for example `Engineer` or `Texas`), the graph pauses using `interrupt()` and asks up to 3 targeted questions (about role, city/work mode, or years of experience — never salary). Vague answers are capped at 2 rounds with recorded assumptions.
3. **Search Plan & Approval (`plan_search`, `approve_plan`):** Builds `title_variants` and resolves the Adzuna country code. When `APPROVE_PLAN=true` (default), pauses so the user can review or edit role, experience, city, work mode, variants, lookback days, or send chat edit instructions before fetching.
4. **Job Search & Broaden Loop (`fetch_postings`, `check_sufficiency`, `broaden_search`):** Calls Adzuna `/search` via a LangChain `@tool(response_format="content_and_artifact")`, deduplicates by ID and content fingerprint, and broadens up to 2 times if relevant postings are low.
5. **Pre-Filter, Parallel Batch Analysis & Stats (`dispatch_batches`, `analyse_batch`, `merge_analysis`, `compute_stats`):** Filters off-role postings before dispatching batches, runs extraction over `Send` batches with Groq rate-limit waiting/rotation, and computes all counts, medians, quartiles, skills, and employer shares in Python.
6. **Brief, Validation & Output (`write_brief`, `validate_brief`, `finalize`):** Generates a Pydantic `MarketBrief` with deterministic `HiringOutlook` and `ConfidenceLevel` tags, validates numbers against `MarketStats`, and renders Markdown.

See [docs/architecture.md](docs/architecture.md), [docs/graph.jpg](docs/graph.jpg), and [docs/writeup.txt](docs/writeup.txt).

---

## Evaluation Checklist

| Area | What we look for | How it is built in this repo |
|---|---|---|
| **Graph architecture & state design** | Clear state, sensible nodes and edges, routing decisions made in the graph | Typed `AgentState` in [backend/src/talent_scout/state.py](backend/src/talent_scout/state.py) with reducers (`merge_postings`, `operator.add`); graph and conditional routers (`route_after_chat`, `route_after_assess`, `route_after_sufficiency`, `make_route_to_batches`, `route_after_validate`) in [backend/src/talent_scout/graph/builder.py](backend/src/talent_scout/graph/builder.py) and [backend/src/talent_scout/graph/routing.py](backend/src/talent_scout/graph/routing.py). |
| **Human-in-the-loop & robustness** | The pause happens at the right moment, resumes correctly, and edge cases don't crash the run | `interrupt()` and `Command(resume=...)` on the same `thread_id` in [clarify.py](backend/src/talent_scout/graph/nodes/clarify.py) and [approve.py](backend/src/talent_scout/graph/nodes/approve.py); durable Supabase/Postgres/SQLite checkpointer in [persistence.py](backend/src/talent_scout/persistence.py); retries, 30s rate-limit wait/recovery, circuit breaker, and deterministic fallbacks in [factory.py](backend/src/talent_scout/llm/factory.py) and [adzuna.py](backend/src/talent_scout/tools/adzuna.py). |
| **Output quality** | Briefs are specific, and every number traces back to real postings | All numbers, quartiles, disclosure share, skills, outlook, and confidence tags are computed in Python ([analysis/](backend/src/talent_scout/analysis/)); predicted salaries are excluded; `validate_brief` checks number-to-stats match and `MarketBrief.evidence_index` links back to Adzuna posting IDs and URLs ([brief.py](backend/src/talent_scout/graph/nodes/brief.py)). |
| **Prompting & structured output** | Reliable prompts and well-designed output schemas | Pydantic schemas (`RequestAssessment`, `SearchPlanDraft`, `BatchExtractionResult`, `BriefDraft`, `MarketBrief`); prompt-injection XML escaping in [extraction.py](backend/src/talent_scout/llm/prompts/extraction.py); `json_schema` primary with `json_mode` + `function_calling` fallbacks in [factory.py](backend/src/talent_scout/llm/factory.py). |
| **Code quality & README** | Readable code; someone else can set it up and run it | Strict `ruff`, `mypy`, `pytest` (101 passed, 1 skipped without live DB), Vitest + TypeScript build, [backend/.env.example](backend/.env.example), [frontend/.env.example](frontend/.env.example), [backend/Makefile](backend/Makefile), and [dev.ps1](dev.ps1). |
| **Good to have & stretch** | Each well-integrated extra adds here | FastAPI SSE streaming backend ([backend/src/talent_scout/api/](backend/src/talent_scout/api/)), React + Tailwind web UI ([frontend/](frontend/)) with BYOK key modal and live timeline, second `approve_plan` pause (editable form + chat), `Send` parallel batches, multi-key Groq rotation, and Render/Vercel/Supabase deployment setup ([render.yaml](render.yaml), [frontend/vercel.json](frontend/vercel.json)). |
| **Write-up** | Clear reasoning and honest self-assessment | Plain-English write-up in [docs/writeup.txt](docs/writeup.txt) explaining state, HITL, deterministic math vs LLM prose, honest limitations, and next steps. |

---

## Project Layout

- `backend/` — LangGraph agent, Adzuna client, analysis modules, FastAPI SSE server, Supabase migrations, and tests (`uv` + Python 3.12+)
- `frontend/` — Vite + React + TypeScript + Tailwind UI
- `docs/` — Graph diagram, Supabase SQL schema, API/SSE event docs, and [writeup.txt](docs/writeup.txt)
- `samples/` — Saved outputs for `Data Analyst, Bangalore` and `Engineer, Texas`
- `render.yaml` & `frontend/vercel.json` — Render backend + Vercel frontend deployment configs
- `dev.ps1` — Starts both backend and frontend locally on Windows

---

## Setup & Run Locally

### 1. Prerequisites
- Python `3.12+` and [`uv`](https://docs.astral.sh/uv/)
- Node.js + `npm` (for the web UI)
- Supabase Postgres connection URL (`DATABASE_URL`) for the FastAPI API & durable checkpointer (or `CHECKPOINTER_BACKEND=memory` / `sqlite` for CLI runs)

### 2. Configure environment
```bash
cp backend/.env.example backend/.env
cp frontend/.env.example frontend/.env
```
Key settings in `backend/.env`:
- `GROQ_API_KEY` (supports comma-separated keys) and optional `GROQ_API_KEYS` (optional on server if `ALLOW_CLIENT_KEYS=true`, where users enter keys in the UI modal)
- `ADZUNA_APP_ID` and `ADZUNA_APP_KEY` (optional on server if `ALLOW_CLIENT_KEYS=true`)
- `JOBS_API_MODE=live` (or `replay` for offline fixture data)
- `DATABASE_URL` (run [docs/supabase_schema.sql](docs/supabase_schema.sql) and `backend/supabase/migrations/` first when using Supabase)
- `APPROVE_PLAN=true` (enables the pre-fetch plan approval pause)

### 3. Run backend + frontend together (Windows)
```powershell
.\dev.ps1
```
Or run separately:
```bash
# Backend API
cd backend
uv sync --locked
uv run uvicorn talent_scout.api.main:create_app --factory --host 127.0.0.1 --port 8000 --loop asyncio:SelectorEventLoop

# Frontend UI (new terminal)
cd frontend
npm install
npm run dev
```

### 4. Run CLI directly
```bash
cd backend
uv run talent-scout --role "Data Analyst" --location "Bangalore"
uv run talent-scout --role "Engineer" --location "Texas"
```

---

## Checks & Tests

```bash
# Backend (offline, uses replay fixtures and fake models)
cd backend
uv run ruff check src tests scripts
uv run ruff format --check src tests scripts
uv run mypy src tests scripts
uv run pytest -v

# Frontend
cd frontend
npm test -- --run
npm run build
```

---

## Samples & Docs
- Clear flow sample: [samples/clear-data-analyst-bangalore/brief.md](samples/clear-data-analyst-bangalore/brief.md)
- Ambiguous flow sample: [samples/ambiguous-engineer-texas/brief.md](samples/ambiguous-engineer-texas/brief.md)
- Simple write-up: [docs/writeup.txt](docs/writeup.txt)
- Backend & event contracts: [docs/BACKEND.md](docs/BACKEND.md), [docs/EVENTS.md](docs/EVENTS.md)

---

## Attribution
Job postings and salary data powered by [The Adzuna API](https://www.adzuna.com).
