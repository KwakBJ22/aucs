-- 0107 수집 상태표(12/28 대표님 — PC · 주소마다 한 줄): PC 가 자기 상태를 ops.pc_status 에 올리고, 뷰 ops.collect_status 한 번으로 봄.
--   (지우는 것 없음 · 올리는 쪽 workers/…/pc_status.py · 보는 쪽 관리자 「작업·수집」)
create table if not exists ops.pc_status (
  hostname text primary key,
  kapa_today int,      -- 오늘 실제 받은 감정평가서
  kapa_3day int,       -- 최근 3일(오늘 포함)
  kapa_cap int,        -- 오늘 하루 한도
  kapa_state text,     -- 받는 중 · 캡차 기다림 · 창 없음 · 쉼: 한도 · 쉼: 3일 400 · 쉼: 막힘 · 꺼짐
  queue_n int,         -- 올리기 큐
  queue_mb numeric(8, 1),
  ssid text,
  is_hotspot boolean,
  ocr_left int,        -- 글자 인식 남은 사건(1번만)
  state_at timestamptz not null default now()
);
alter table ops.pc_status enable row level security;  -- 손님 쪽(anon · authenticated)에서는 못 봄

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
       case when t.state_at is null then null
            when (t.state_at at time zone 'Asia/Seoul')::date = d.today then t.kapa_today else 0 end as kapa_today,
       t.kapa_3day, t.kapa_cap,
       case when not coalesce(p.kapa_on and (p.updated_at at time zone 'Asia/Seoul')::date = d.today, false) then '꺼짐'
            when (t.state_at at time zone 'Asia/Seoul')::date = d.today then t.kapa_state
            else '아직 안 올림' end as kapa_state,
       t.queue_n, t.queue_mb, t.ssid, t.is_hotspot, t.ocr_left, t.state_at
from ops.pc_settings p
cross join (select (now() at time zone 'Asia/Seoul')::date as today) d
left join ops.addr_pace a on a.ip = p.last_ip
left join ops.pc_status t on t.hostname = p.hostname
order by p.pc nulls last, p.hostname;
