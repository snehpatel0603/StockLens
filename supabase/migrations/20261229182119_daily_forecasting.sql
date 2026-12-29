-- No client access to ticker choices, data feeds or queue contents.
create table stocklens_private.daily_jobs (
    session_day date not null,
    symbol text not null check (symbol ~ '^[A-Z][A-Z0-9-]{0,14}$'),
    personal boolean not null,
    priority int not null,
    attempts int not null default 0,
    leased timestamptz,
    completed boolean not null default false,
    primary key(session_day,symbol,personal)
);
alter table stocklens_private.daily_jobs enable row level security;
revoke all on stocklens_private.daily_jobs from public, anon, authenticated;

create function public.stocklens_daily(operation text, payload jsonb)
returns jsonb language plpgsql security definer set search_path = ''
as $$
declare
    token text := current_setting('request.headers',true)::jsonb ->> 'x-stocklens-tracker';
    today date := (now() at time zone 'America/New_York')::date;
    owner_feed boolean := (payload->>'owner_feed')::boolean;
    job stocklens_private.daily_jobs;
begin
    if token is null or not exists (
        select 1 from stocklens_private.writer where digest=sha256(convert_to(token,'UTF8'))
    ) then
        raise insufficient_privilege using message='Access denied';
    end if;
    if (payload->>'day')::date is distinct from today then
        raise exception 'Incorrect session';
    end if;
    if operation='complete' then
        update stocklens_private.daily_jobs set completed=true
        where session_day=today and symbol=payload->>'symbol'
          and personal=(payload->>'personal')::boolean and attempts>0;
        return to_jsonb(found);
    elsif operation<>'claim' then
        raise exception 'Unsupported operation';
    end if;

    perform pg_advisory_xact_lock(81507291);
    if not exists (select from stocklens_private.daily_jobs where session_day=today) then
        delete from stocklens_private.daily_jobs where session_day<today-30;
        -- First freeze the core and up to ten recent interactive forecasts per feed.
        with recent as (
            select f.symbol, f.source like 'Alpaca %' as personal, max(f.issued) as seen
            from stocklens_private.forecasts f
            where f.version='calendar-v2' and f.horizon=7 and f.origin>=today-14
              and (owner_feed or f.source not like 'Alpaca %')
              and not exists (
                 select from stocklens_private.daily_jobs j
                 where j.symbol=f.symbol and j.personal=(f.source like 'Alpaca %')
                 and ((j.session_day=f.origin and j.leased is not null and f.issued>=j.leased)
                     or j.session_day=today))
            group by 1,2
        ), ranked as (
            select *,row_number() over(partition by personal order by seen desc,symbol) as pos
            from recent
        )
        insert into stocklens_private.daily_jobs(session_day,symbol,personal,priority)
        select today,symbol,personal,pos from ranked where pos<=10;
        insert into stocklens_private.daily_jobs(session_day,symbol,personal,priority)
        select today,ticker,owner_feed,100+pos
        from jsonb_array_elements_text(payload->'core') with ordinality as t(ticker,pos)
        where pos<=50 on conflict do nothing;

    end if;
    select * into job from stocklens_private.daily_jobs
    where session_day=today and not completed and attempts<2
      and (leased is null or leased<now()-interval '35 minutes')
    order by attempts,priority,symbol,personal limit 1 for update skip locked;
    if not found then
        return jsonb_build_object('state','done','incomplete',
            (select count(*) from stocklens_private.daily_jobs where session_day=today and not completed));
    end if;
    update stocklens_private.daily_jobs set attempts=attempts+1,leased=now()
    where session_day=today and symbol=job.symbol and personal=job.personal;
    return jsonb_build_object('symbol',job.symbol,'personal',job.personal,'priority',job.priority);
end;
$$;
revoke all on function public.stocklens_daily(text,jsonb) from public,anon,authenticated;
grant execute on function public.stocklens_daily(text,jsonb) to anon;
