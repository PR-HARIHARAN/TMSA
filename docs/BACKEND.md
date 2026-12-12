# Talent Market Scout Agent — FastAPI Streaming Backend

## 1. Architecture Overview

The backend is an async FastAPI service (Python 3.12, managed via `uv`) designed around execution decoupled from HTTP connections:

- **API Layer (`src/talent_scout/api/main.py`)**: Authenticated REST and SSE endpoints under `/api` (plus `/healthz` and `/readyz`), CORS, security headers, and uniform error responses (`{"error": {"code", "message", "retryable", "request_id"}}`).
- **Auth (`src/talent_scout/api/auth.py`)**: Supabase JWT verification (JWKS with caching or legacy HS256 secret configured via settings), supporting both standard and anonymous Supabase sign-ins with tighter quotas for anonymous users.
- **Run Lifecycle (`src/talent_scout/api/run_manager.py`)**: Owns background `asyncio` tasks for runs, enforces `MAX_CONCURRENT_RUNS` and per-user concurrency caps, executes compare-and-swap (CAS) SQL state transitions, tracks heartbeats, recovers stale `running` runs on startup as `interrupted`, and flushes buffers on graceful shutdown.
- **Agent Runtimes (`src/talent_scout/api/runtime.py`, `src/talent_scout/api/langgraph_runtime.py`)**:
  - `SimulatedRuntime` (`AGENT_MODE=simulated`): deterministic scripted event sequence for offline testing, failure injection, and UI development without live API keys.
  - `LangGraphRuntime`: wraps the compiled LangGraph agent (compiled once during FastAPI `lifespan`), sharing the Postgres pool via `AsyncPostgresSaver`, global Adzuna rate limiter/circuit breaker, and per-tier LLM semaphores (`src/talent_scout/api/globals.py`).
- **Event Pipeline (`src/talent_scout/api/events.py`, `src/talent_scout/api/event_bus.py`, `src/talent_scout/api/stream.py`)**:
  - Nodes and tools emit typed events via a `contextvar`-bound `EventEmitter`.
  - Per-run monotonic `seq` numbers are assigned, pushed to bounded in-memory subscriber queues, and flushed in batches to `run_events`.

## 2. Database Schema & Supabase Connection Mode

### Migrations
SQL migrations live in [`supabase/migrations/`](../supabase/migrations/):
- [`../backend/supabase/migrations/0001_initial_schema.sql`](../backend/supabase/migrations/0001_initial_schema.sql): Core tables, indexes, and Row Level Security (`user_id = auth.uid()`).
- [`../backend/supabase/migrations/0002_retention_helper.sql`](../backend/supabase/migrations/0002_retention_helper.sql): Retention helper index/function support for pruning aged `run_events`.

Apply migrations from `backend/` with [`../backend/scripts/apply_migrations.py`](../backend/scripts/apply_migrations.py).

### Core Tables
| Table | Purpose | Key Indexes / Constraints |
|---|---|---|
| `conversations` | Sidebar chat threads (`title` generated deterministically from role + location) | `(user_id, updated_at desc)` |
| `runs` | Graph executions (`id` = LangGraph `thread_id`), status, usage, error, heartbeat | Unique `(user_id, idempotency_key)`, `(status, heartbeat_at)` |
| `messages` | Ordered chat items (`user`, `assistant`) with structured `parts` JSONB | `(conversation_id, position)` |
| `run_events` | Append-only persisted event log (coalesced text; no per-token rows) | PK `(run_id, seq)` |
| `tool_calls` | Redacted tool arguments, attempts, cache hits, duration, result summaries | `(run_id, started_at)` |
| `interrupts` | Pending/resolved HITL prompts and `response_schema` for idempotent resume | `(run_id, created_at)` |
| `postings` | Deduplicated evidence index of normalized job postings and batch extractions | PK `(run_id, posting_id)`, `(run_id, relevant)` |
| `briefs` | Final structured brief JSON, rendered Markdown, and deterministic stats | PK `run_id` |
| LangGraph checkpoints | `AsyncPostgresSaver.setup()` checkpoint state tables | Created once on setup/startup |

All repository queries (`src/talent_scout/api/repositories.py`) use parameterized psycopg 3 SQL and enforce `user_id` scoping alongside database RLS policies.

### Supabase Connection Mode
- **Driver:** `psycopg` 3 async + `psycopg_pool.AsyncConnectionPool` shared between app repositories and LangGraph's `AsyncPostgresSaver`.
- **Pool configuration:** `autocommit=True`, `prepare_threshold=None` (disables prepared statements so the pooler works cleanly with Supabase transaction/session poolers and satisfies `AsyncPostgresSaver`), and `row_factory=dict_row`.
- **Recommended Supabase mode:** **Session pooler** (or Transaction pooler with `prepare_threshold=None`) with a conservative `max_size` suited to Supabase free-tier connection limits, idle timeouts, and connection health checks.

## 3. Event Streaming & Replay Flow

See [`docs/EVENTS.md`](./EVENTS.md) (generated from [`../backend/src/talent_scout/api/events.py`](../backend/src/talent_scout/api/events.py) via [`../backend/scripts/generate_events_doc.py`](../backend/scripts/generate_events_doc.py)) for the full Pydantic discriminated union contract and examples.

### Reconnect & Backpressure Guarantees
1. Client connects to `GET /api/runs/{run_id}/stream` with optional `?after_seq=` or `Last-Event-ID`.
2. Server subscribes to the in-memory `EventBus` **before** querying `run_events` so no live events are missed across the boundary.
3. Server replays persisted events with `seq > after_seq`, tracks the highest replayed `seq`, and deduplicates incoming live events against that watermark.
4. Heartbeat comments (`: heartbeat`) are emitted every 15 seconds; `Cache-Control: no-cache`, `X-Accel-Buffering: no`, and compression bypass are applied.
5. Streams close automatically after `interrupt.requested` (`awaiting_input`) or any terminal `run.status` (`completed`, `failed`, `cancelled`, `interrupted`).
6. Slow subscribers hit a bounded queue: non-essential progress events are dropped and `message.delta` chunks are coalesced so one slow client never stalls the run or other subscribers.

## 4. Security & Redaction

- Secrets (`app_id`, `app_key`, query credentials, authorization headers) are redacted before logging, tool-call persistence, error payloads, or SSE emission.
- Job titles, snippets, and descriptions from Adzuna are treated as untrusted text (control-character stripped, length-bounded) and must be rendered by clients as plain text (never unescaped HTML).
- Per-user and per-IP rate limits, daily run quotas (stricter for anonymous sessions), and bounded request/event sizes protect upstream quotas and memory.

## 5. HTTP API Summary & `curl` Examples

### Endpoints
- Health: `GET /healthz`, `GET /readyz`, `GET /api/me`
- Conversations: `POST /api/conversations`, `GET /api/conversations`, `GET /api/conversations/{conversation_id}`, `PATCH /api/conversations/{conversation_id}`, `DELETE /api/conversations/{conversation_id}`
- Runs & Control: `POST /api/conversations/{conversation_id}/runs`, `GET /api/runs/{run_id}`, `POST /api/runs/{run_id}/resume`, `POST /api/runs/{run_id}/cancel`, `POST /api/runs/{run_id}/retry`
- Streaming & Evidence: `GET /api/runs/{run_id}/stream`, `GET /api/runs/{run_id}/events`, `GET /api/runs/{run_id}/brief?format=json|md`, `GET /api/runs/{run_id}/postings`, `GET /api/tools`

### `curl` Examples

```bash
export API_BASE="http://127.0.0.1:8000"
export TOKEN="<supabase-jwt>"

# 1. Readiness check
curl -sS "$API_BASE/readyz"

# 2. Create conversation
CONV_ID=$(curl -sS -X POST "$API_BASE/api/conversations" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"title": "Data Analyst — Bangalore"}' | jq -r '.id')

# 3. Start a run (202 Accepted)
RUN_JSON=$(curl -sS -X POST "$API_BASE/api/conversations/$CONV_ID/runs" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "idempotency_key": "req-001",
    "request": {
      "role": "Data Analyst",
      "location": "Bangalore",
      "seniority": "mid",
      "remote": "hybrid",
      "currency": "INR"
    }
  }')
RUN_ID=$(echo "$RUN_JSON" | jq -r '.run_id')

# 4. Stream live SSE events (supports Last-Event-ID / ?after_seq=)
curl -N -H "Authorization: Bearer $TOKEN" "$API_BASE/api/runs/$RUN_ID/stream"

# 5. Resume after interrupt.requested
curl -sS -X POST "$API_BASE/api/runs/$RUN_ID/resume" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"interrupt_id": "<interrupt-uuid>", "value": {"answer": "Senior backend roles in Bengaluru"}}'

# 6. Fetch final brief (JSON or Markdown) and paginated evidence
curl -sS -H "Authorization: Bearer $TOKEN" "$API_BASE/api/runs/$RUN_ID/brief?format=json"
curl -sS -H "Authorization: Bearer $TOKEN" "$API_BASE/api/runs/$RUN_ID/postings?relevant=true"
```

## 6. Operations, Retention & Container Deployment

### Event Retention (`run_events`)
- `prune_old_run_events` in [`../backend/src/talent_scout/api/retention.py`](../backend/src/talent_scout/api/retention.py) deletes aged `run_events` rows in bounded chunks (default: 30-day retention).
- Run from `backend/` on a schedule (e.g., daily cron or platform scheduler) via:
  ```bash
  cd backend && uv run python scripts/cleanup_events.py --retention-days 30
  ```

### Container Build & Run (Render / Local)
The multi-stage [`../backend/Dockerfile`](../backend/Dockerfile) installs locked production dependencies via `uv sync --locked --no-dev --no-editable` and runs as a non-root user with a single `uvicorn` worker binding `${PORT:-8000}`:

```bash
docker build -t talent-scout-api:latest ./backend
docker run --rm -p 8000:8000 --env-file .env talent-scout-api:latest
```

For Render deployment, use [`../render.yaml`](../render.yaml) (`rootDir: backend`, Docker runtime). Common developer targets are available in [`../backend/Makefile`](../backend/Makefile).

## 7. Single-Process Constraint & Scaling Path

- **Current deployment model:** **Single process (`--workers 1`)**. Both the in-memory `EventBus` and `RunManager` (and in-memory fallback store when `DATABASE_URL` is unset) hold per-process state for live SSE fan-out and active background task ownership.
- **Horizontal scaling path:**
  1. Replace the in-process `EventBus` backend with Postgres `LISTEN/NOTIFY` or Redis Streams/PubSub so SSE clients connected to instance A receive live events produced on instance B (keeping DB `run_events` replay unchanged).
  2. Move run ownership/heartbeats to a worker queue or lease lock so any worker instance can claim `queued` runs and safely recover expired leases without duplicate execution.
  3. Share rate-limiter and circuit-breaker state in Redis/Postgres instead of process-local memory.
