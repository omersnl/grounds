-- Things that change while the app runs. The campus itself ships as a data file.
create table if not exists scenario_run (
    key        text primary key,               -- hash of the inputs and the model version
    scenario   jsonb not null,
    result     bytea not null,                 -- gzipped JSON, sent to browsers as is
    hits       integer not null default 1,
    created_at timestamptz not null default now(),
    last_used  timestamptz not null default now()
);
create index if not exists scenario_run_last_used on scenario_run (last_used);

create table if not exists question (          -- what people ask, to grow the evaluation set. No identity stored.
    id         bigint generated always as identity primary key,
    asked_at   timestamptz not null default now(),
    text       text not null,
    answered_by text not null,
    tools      text[] not null default '{}',
    ms         integer not null
);
