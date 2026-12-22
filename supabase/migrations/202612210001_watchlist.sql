begin;

create table public.watchlist (
    user_id uuid not null default auth.uid() references auth.users(id) on delete cascade,
    symbol text not null check (symbol ~ '^[A-Z][A-Z0-9-]{0,14}$'),
    added_at timestamptz not null default now(),
    primary key (user_id, symbol)
);

alter table public.watchlist enable row level security;
revoke all on public.watchlist from public, anon, authenticated;
grant select (symbol, added_at), insert (symbol) on public.watchlist to authenticated;
grant delete on public.watchlist to authenticated;

create policy read_own on public.watchlist for select to authenticated
    using (user_id = (select auth.uid()));
create policy save_own on public.watchlist for insert to authenticated
    with check (user_id = (select auth.uid()));
create policy remove_own on public.watchlist for delete to authenticated
    using (user_id = (select auth.uid()));

commit;
