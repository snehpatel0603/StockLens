-- Dedicated private ledger. The public API has no table grants.
create schema stocklens_private;
revoke all on schema stocklens_private from public, anon, authenticated;
create table stocklens_private.writer (
    singleton boolean primary key default true check (singleton),
    digest bytea not null check (octet_length(digest) = 32)
);
create table stocklens_private.forecasts (
    id bigint generated always as identity primary key,
    issued timestamptz not null default clock_timestamp(),
    symbol text not null check (symbol ~ '^[A-Z][A-Z0-9-]{0,14}$'),
    source text not null check (source in ('Alpaca SIP','Alpaca IEX','Finviz','Nasdaq','EODHD','Tiingo')),
    basis text not null check (basis in ('price','total')),
    version text not null,
    origin date not null,
    horizon smallint not null check (horizon in (7,30,90)),
    target date not null check (target >= origin + horizon),
    close_price double precision not null check (close_price > 0),
    estimate double precision not null,
    probability double precision not null check (probability between 0 and 1),
    verdict text check (verdict in ('Buy','Wait','No Buy')),
    actual double precision,
    spy double precision,
    checked timestamptz,
    unique(symbol,source,basis,origin,horizon,version)
);
create index forecast_due on stocklens_private.forecasts (target, checked)
where actual is null or spy is null;
alter table stocklens_private.forecasts enable row level security;
alter table stocklens_private.writer enable row level security;
revoke all on all tables in schema stocklens_private from public, anon, authenticated;

-- The server sends a dedicated, random key in an HTTPS request header.
-- Only its SHA-256 digest is provisioned, separately from this migration.
create function public.stocklens_tracker(operation text, payload jsonb)
returns jsonb language plpgsql security definer set search_path = ''
as $$
declare
    token text := current_setting('request.headers',true)::jsonb ->> 'x-stocklens-tracker';
    today date := (now() at time zone 'America/New_York')::date;
    result jsonb;
begin
    if token is null or not exists (
        select 1 from stocklens_private.writer where digest=sha256(convert_to(token,'UTF8'))
    ) then
        raise insufficient_privilege using message='Access denied';
    end if;
    if operation='record' then
        insert into stocklens_private.forecasts
            (symbol,source,basis,version,origin,horizon,target,close_price,estimate,probability,verdict)
        select payload->>'symbol', payload->>'source',payload->>'basis',payload->>'version',
            (payload->>'origin')::date, f.days,f.target,(payload->>'close')::float8,
            f.estimated_return, f.positive_probability, payload->>'verdict'
        from jsonb_to_recordset(payload->'forecasts') as f(
            days int,target date,estimated_return float8,positive_probability float8)
        where f.target>today and (payload->>'origin')::date between today-6 and today
        on conflict do nothing;
    elsif operation='due' then
        -- Lease a bounded batch and rotate failures behind untouched symbols.
        with due as (
            select id from stocklens_private.forecasts
            where target <= least(today,(payload->>'through')::date)
              and (actual is null or spy is null)
              and (checked is null or checked < now()-interval '4 hours')
            order by checked nulls first,target,id limit 30 for update skip locked
        ), leased as (
            update stocklens_private.forecasts set checked=now()
            where id in (select id from due)
            returning id,symbol,source,basis,origin,target,actual,spy
        ) select jsonb_agg(leased) into result from leased;
        return coalesce(result,'[]'::jsonb);
    elsif operation='settle' then
        update stocklens_private.forecasts as f
        set actual=coalesce(f.actual,r.actual),spy=coalesce(f.spy,r.spy),checked=now()
        from jsonb_to_recordset(payload->'results') as r(id bigint,actual float8,spy float8)
        where f.id=r.id and f.target<=today and (f.actual is null or f.spy is null);
        return 'true'::jsonb;
    elsif operation<>'history' then
        raise exception 'Unsupported operation';
    end if;
    select jsonb_agg(r order by r.origin desc,r.horizon) into result from (
        select id,issued,origin,horizon,target,estimate,probability,verdict,actual,spy,close_price
        from stocklens_private.forecasts
        where symbol=payload->>'symbol' and source=payload->>'source'
          and basis=payload->>'basis' and version=payload->>'version'
          and origin>=today-365
    ) r;
    return coalesce(result,'[]'::jsonb);
end;
$$;
revoke all on function public.stocklens_tracker(text,jsonb) from public, anon, authenticated;
grant execute on function public.stocklens_tracker(text,jsonb) to anon;
