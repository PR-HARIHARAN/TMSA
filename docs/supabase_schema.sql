-- Source: https://github.com/Tghez/langgraph-checkpoint-supabase/blob/main/sql/schema.sql
-- Run this once in your Supabase project's SQL Editor before using CHECKPOINTER_BACKEND=supabase.

create table if not exists langgraph_checkpoints (
    thread_id text not null,
    checkpoint_ns text not null default '',
    checkpoint_id text not null,
    parent_checkpoint_id text,
    checkpoint jsonb not null,
    metadata jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now(),
    primary key (thread_id, checkpoint_ns, checkpoint_id)
);

create table if not exists langgraph_checkpoint_writes (
    thread_id text not null,
    checkpoint_ns text not null default '',
    checkpoint_id text not null,
    task_id text not null,
    task_path text not null default '',
    idx integer not null,
    channel text not null,
    write jsonb not null,
    created_at timestamptz not null default now(),
    primary key (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
);

create index if not exists langgraph_checkpoints_thread_idx
    on langgraph_checkpoints (thread_id, checkpoint_ns, checkpoint_id desc);

create index if not exists langgraph_checkpoint_writes_lookup_idx
    on langgraph_checkpoint_writes (thread_id, checkpoint_ns, checkpoint_id);

grant select, insert, update, delete on langgraph_checkpoints to service_role;
grant select, insert, update, delete on langgraph_checkpoint_writes to service_role;
