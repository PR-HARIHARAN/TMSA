# TMSA — Talent Market Scout Agent

Human-in-the-loop **LangGraph** agent that turns a hiring request (`role`, `location`, optional `seniority`, `remote`, `currency`) into an evidence-backed talent market brief (JSON & Markdown).

---

## What It Does
1. **Clarity Assessment & Human-in-the-Loop Pause (`interrupt()` / `Command(resume=...)`):**
   - Clear requests (e.g., `Data Analyst, Bangalore`) flow straight through to search planning.
   - Ambiguous requests (e.g., `Engineer, Texas`) pause via LangGraph `interrupt()`, ask up to 3 targeted clarifying questions, and resume on the **same `thread_id`** (persisted via Supabase, SQLite, or in-memory checkpointer). Vague answers cap at 2 rounds and proceed with explicit recorded assumptions.
2. **Tool-Bound Job Fetching & 2-Step Broaden Loop (`Adzuna /search`):**
   - Adzuna `/search` is wrapped as a `@tool(response_format="content_and_artifact")` so the model sees compact summaries while full normalized postings flow into state.
   - Deduplicates by Adzuna ID and content fingerprint (`title + company + location + snippet hash`).
   - Broadens up to 2 times when relevant postings are too few, then proceeds with a thin-data caveat.
3. **Parallel Batch Analysis & Deterministic Statistics:**
   - Analyses `<= 200` postings in a single pass and fans out `> 200` postings into parallel `Send` batches (`ceil(n / 100)`).
   - **All numbers are computed deterministically in Python** (predicted salaries excluded, hourly/daily/monthly rates normalized to annual with assumptions, IQR outlier trimming, skill alias merging, once-per-posting skill counting).
4. **Structured Brief, Confidence Tags & Validation:**
   - Produces a Pydantic `MarketBrief` with `High | Medium | Low` confidence tags, deterministic `HiringOutlook` (`Favourable | Competitive | Hard to fill`), `evidence_index`, `run_notes`, and Markdown output.

---

## Architecture
See [docs/architecture.md](docs/architecture.md) and [docs/graph.jpg](docs/graph.jpg).

---

## Quickstart (under 10 minutes)

### 1. Prerequisites
- Python `3.12+`
- [`uv`](https://docs.astral.sh/uv/)

### 2. Install dependencies
```bash
uv sync --locked
```

### 3. Configure environment
```bash
cp .env.example .env
```
Fill in `.env`:
- `GROQ_API_KEY`
- `ADZUNA_APP_ID` / `ADZUNA_APP_KEY`
- `CHECKPOINTER_BACKEND` (`supabase`, `sqlite`, or `memory`)
  - If using `supabase`, run [docs/supabase_schema.sql](docs/supabase_schema.sql) once in your Supabase SQL Editor and set `SUPABASE_URL` and `SUPABASE_KEY` (service role / secret key).
- `JOBS_API_MODE=replay` (offline fixture mode) or `live` (real Adzuna API).

### 4. Run the CLI
```bash
uv run talent-scout --role "Data Analyst" --location "Bangalore"
uv run talent-scout --role "Engineer" --location "Texas"
```

### 5. Run tests & quality checks
```bash
uv run ruff check src tests
uv run ruff format --check src tests
uv run mypy src tests
uv run pytest -v
```

---

## Sample Outputs
Pre-generated live sample runs are saved under:
- [samples/clear-data-analyst-bangalore/](samples/clear-data-analyst-bangalore/brief.md)
- [samples/ambiguous-engineer-texas/](samples/ambiguous-engineer-texas/brief.md)

---

## Known Limitations
- **Demand-side data only:** Adzuna provides job postings, not candidate supply; "hiring outlook" is a demand-side proxy.
- **Snippet-only descriptions:** Adzuna `/search` returns truncated description snippets (~500 chars), so skill extraction may miss skills mentioned later in full job descriptions (reflected in skill confidence downgrades).
- **Predicted salaries excluded:** Postings with `salary_is_predicted=1` are excluded from pay statistics and disclosure rates.
- **Country coverage & rate limits:** Adzuna free-tier quotas vary by key; use `JOBS_API_MODE=replay` for offline development and CI.

---

## Attribution
Job postings and salary data powered by [The Adzuna API](https://www.adzuna.com).
