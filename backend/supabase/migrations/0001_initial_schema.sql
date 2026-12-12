-- 0001_initial_schema.sql
-- Talent Market Scout Agent application tables, indexes, and Row-Level Security.

create extension if not exists pgcrypto;

create table if not exists conversations (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null,
    title text not null,
    archived boolean not null default false,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create index if not exists conversations_user_updated_idx
    on conversations (user_id, updated_at desc);

create table if not exists runs (
    id uuid primary key default gen_random_uuid(),
    conversation_id uuid not null references conversations(id) on delete cascade,
    user_id uuid not null,
    status text not null check (
        status in (
            'queued',
            'running',
            'awaiting_input',
            'completed',
            'failed',
            'cancelled',
            'interrupted'
        )
    ),
    request jsonb not null,
    idempotency_key text not null,
    error jsonb,
    usage jsonb not null default '{}'::jsonb,
    worker_id text,
    heartbeat_at timestamptz,
    parent_run_id uuid references runs(id) on delete set null,
    created_at timestamptz not null default now(),
    started_at timestamptz,
    finished_at timestamptz,
    unique (user_id, idempotency_key)
);

create index if not exists runs_status_heartbeat_idx
    on runs (status, heartbeat_at);

create index if not exists runs_conversation_created_idx
    on runs (conversation_id, created_at desc);

create table if not exists messages (
    id uuid primary key default gen_random_uuid(),
    conversation_id uuid not null references conversations(id) on delete cascade,
    user_id uuid not null,
    run_id uuid references runs(id) on delete set null,
    role text not null check (role in ('user', 'assistant')),
    parts jsonb not null default '[]'::jsonb,
    position bigint not null,
    created_at timestamptz not null default now()
);

create index if not exists messages_conversation_pos_idx
    on messages (conversation_id, position);

create table if not exists run_events (
    run_id uuid not null references runs(id) on delete cascade,
    user_id uuid not null,
    seq bigint not null,
    type text not null,
    data jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now(),
    primary key (run_id, seq)
);

create index if not exists run_events_created_at_idx
    on run_events (created_at);

create table if not exists tool_calls (
    id text primary key,
    run_id uuid not null references runs(id) on delete cascade,
    user_id uuid not null,
    node text not null,
    name text not null,
    args jsonb not null default '{}'::jsonb,
    status text not null,
    attempts integer not null default 1,
    cache_hit boolean not null default false,
    started_at timestamptz not null default now(),
    finished_at timestamptz,
    duration_ms double precision,
    result_summary jsonb,
    error jsonb
);

create index if not exists tool_calls_run_started_idx
    on tool_calls (run_id, started_at);

create table if not exists interrupts (
    id uuid primary key default gen_random_uuid(),
    run_id uuid not null references runs(id) on delete cascade,
    user_id uuid not null,
    node text not null,
    payload jsonb not null,
    response_schema jsonb not null default '{}'::jsonb,
    answer jsonb,
    status text not null default 'pending' check (status in ('pending', 'resolved', 'expired')),
    created_at timestamptz not null default now(),
    resolved_at timestamptz
);

create index if not exists interrupts_run_status_idx
    on interrupts (run_id, status);

create table if not exists postings (
    run_id uuid not null references runs(id) on delete cascade,
    user_id uuid not null,
    posting_id text not null,
    title text not null,
    company text not null default '',
    location text not null default '',
    salary_min double precision,
    salary_max double precision,
    currency text not null default '',
    salary_is_predicted boolean not null default false,
    posted_at timestamptz,
    url text not null default '',
    snippet text not null default '',
    fingerprint text not null default '',
    relevant boolean not null default false,
    relevance_score double precision not null default 0.0,
    extraction jsonb,
    primary key (run_id, posting_id)
);

create index if not exists postings_run_relevant_idx
    on postings (run_id, relevant);

create table if not exists briefs (
    run_id uuid primary key references runs(id) on delete cascade,
    user_id uuid not null,
    brief jsonb not null,
    markdown text not null,
    stats jsonb not null,
    created_at timestamptz not null default now()
);

-- Enable Row-Level Security on every app table
alter table conversations enable row level security;
alter table runs enable row level security;
alter table messages enable row level security;
alter table run_events enable row level security;
alter table tool_calls enable row level security;
alter table interrupts enable row level security;
alter table postings enable row level security;
alter table briefs enable row level security;

-- Owner policies: authenticated users can only access their own rows
drop policy if exists conversations_owner_policy on conversations;
create policy conversations_owner_policy on conversations
    using (user_id = auth.uid())
    with check (user_id = auth.uid());

drop policy if exists runs_owner_policy on runs;
create policy runs_owner_policy on runs
    using (user_id = auth.uid())
    with check (user_id = auth.uid());

drop policy if exists messages_owner_policy on messages;
create policy messages_owner_policy on messages
    using (user_id = auth.uid())
    with check (user_id = auth.uid());

drop policy if exists run_events_owner_policy on run_events;
create policy run_events_owner_policy on run_events
    using (user_id = auth.uid())
    with check (user_id = auth.uid());

drop policy if exists tool_calls_owner_policy on tool_calls;
create policy tool_calls_owner_policy on tool_calls
    using (user_id = auth.uid())
    with check (user_id = auth.uid());

drop policy if exists interrupts_owner_policy on interrupts;
create policy interrupts_owner_policy on interrupts
    using (user_id = auth.uid())
    with check (user_id = auth.uid());

drop policy if exists postings_owner_policy on postings;
create policy postings_owner_policy on postings
    using (user_id = auth.uid())
    with check (user_id = auth.uid());

drop policy if exists briefs_owner_policy on briefs;
create policy briefs_owner_policy on briefs
    using (user_id = auth.uid())
    with check (user_id = auth.uid());
