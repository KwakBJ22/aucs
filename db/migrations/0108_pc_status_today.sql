-- 0108 수집 상태표: 지난 날짜 값을 오늘처럼 보이지 않게(12/30 — 1번이 안 올린 아침에 어제의 3일 합 376 이 그대로 보임).
--   PC 가 장부 날짜 · 날짜별 받은 수를 함께 올리고, 뷰가 오늘(한국) 기준으로 다시 셈. kapa_left · state_age · stale 새 칸(지우는 것 없음).
alter table ops.pc_status add column if not exists budget_date date;
alter table ops.pc_status add column if not exists hist jsonb;  -- {"YYYY-MM-DD": 받은 수}

create or replace view ops.collect_status with (security_invoker = true) as
select p.hostname, p.pc, p.role,
       coalesce(p.kapa_on and (p.updated_at at time zone 'Asia/Seoul')::date = d.today, false) as kapa_on_today,
       coalesce(p.role in ('main', 'docs'), false) as docs_on,
       p.last_seen_at, p.last_rev, p.last_ip,
       coalesce(a.level, 3) as level,  -- 3 = 새 주소 처음 단계(polite.DEFAULT_LEVEL)
       coalesce(a.last_block_date = d.today, false) as blocked_today,
       coalesce((a.days -> d.today::text ->> 'n')::int, 0) as req_today,
       coalesce((a.days -> d.today::text ->> 'peak')::int, 0) as peak_min,
       -- 핫스팟인데 집 · 회사 주소로 나감(핫스팟 통신망은 106.101.…)
       coalesce(t.is_hotspot and p.last_ip not like '106.101.%', false) as warn_hotspot_ip,
       -- 같은 주소에 켜진 PC 둘(90분 — pc_settings.PEER_FRESH_MIN)
       coalesce(p.role is distinct from 'off' and p.last_seen_at > now() - interval '90 minutes' and exists (
         select 1 from ops.pc_settings o
         where o.hostname <> p.hostname and o.last_ip = p.last_ip and o.role is distinct from 'off'
           and o.last_seen_at > now() - interval '90 minutes'), false) as warn_same_ip,
       n.kapa_today, n.kapa_3day, t.kapa_cap,
       case when not coalesce(p.kapa_on and (p.updated_at at time zone 'Asia/Seoul')::date = d.today, false) then '꺼짐'
            when (t.state_at at time zone 'Asia/Seoul')::date = d.today then t.kapa_state
            else '아직 안 올림' end as kapa_state,
       t.queue_n, t.queue_mb, t.ssid, t.is_hotspot, t.ocr_left, t.state_at,
       -- 오늘 더 받을 수 있는 수(하루 한도 · 3일 400 — kapa_pdf.SUM_MAX 중 작은 것)
       case when t.kapa_cap is not null and n.kapa_3day is not null
            then greatest(0, least(t.kapa_cap - n.kapa_today, 400 - n.kapa_3day)) end as kapa_left,
       floor(extract(epoch from now() - t.state_at) / 60)::int as state_age,
       -- 상태 칸 값이 오늘 것이 아니거나 90분 넘게 묵음(올린 적 없어도)
       coalesce((t.state_at at time zone 'Asia/Seoul')::date <> d.today or t.state_at < now() - interval '90 minutes', true) as stale
from ops.pc_settings p
cross join (select (now() at time zone 'Asia/Seoul')::date as today) d
left join ops.addr_pace a on a.ip = p.last_ip
left join ops.pc_status t on t.hostname = p.hostname
-- 장부 날짜(옛 코드가 올린 줄은 올린 날)가 오늘이 아니면 오늘 받은 수는 0
cross join lateral (select case when t.state_at is null then null
       when coalesce(t.budget_date, (t.state_at at time zone 'Asia/Seoul')::date) = d.today then coalesce(t.kapa_today, 0)
       else 0 end as got) g
-- 최근 3일 = 지난 이틀(hist) + 오늘. hist 가 없는 옛 줄은 오늘 올린 것만 믿음
cross join lateral (select g.got as kapa_today,
       case when t.hist is not null then g.got + (select coalesce(sum(h.value::int), 0) from jsonb_each_text(t.hist) h
                                                  where h.key::date between d.today - 2 and d.today - 1)::int
            when (t.state_at at time zone 'Asia/Seoul')::date = d.today then t.kapa_3day end as kapa_3day) n
order by p.pc nulls last, p.hostname;
