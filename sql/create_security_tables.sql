create extension if not exists pgcrypto;

create table if not exists sakhi_pii_vault (
    id bigserial primary key,
    user_id uuid not null,
    value_hash varchar(64) not null,
    token_key varchar(64) not null,
    encrypted_value text not null,
    entity_type varchar(32) not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    constraint sakhi_pii_vault_user_hash_key unique (user_id, value_hash),
    constraint sakhi_pii_vault_user_token_key unique (user_id, token_key)
);

create index if not exists idx_sakhi_pii_vault_user_id
    on sakhi_pii_vault (user_id);

create index if not exists idx_sakhi_pii_vault_user_hash
    on sakhi_pii_vault (user_id, value_hash);

create index if not exists idx_sakhi_pii_vault_user_token
    on sakhi_pii_vault (user_id, token_key);

create table if not exists sakhi_medical_dictionary (
    id bigserial primary key,
    term_hash varchar(64) not null unique,
    token_key varchar(64),
    encrypted_term text not null,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

create index if not exists idx_sakhi_medical_dictionary_term_hash
    on sakhi_medical_dictionary (term_hash);
