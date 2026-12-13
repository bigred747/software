create table if not exists schwab_tokens_v1 (
  owner_sub text primary key,
  payload jsonb not null,
  updated_at timestamptz not null default now()
);
