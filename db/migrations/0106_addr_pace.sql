-- 0106 주소(공인 IP)마다 법원 속도 단계(12/27 대표님): 요청 사이 60 ÷ level 초 · 막히면 그날 + 사흘 쉼 · 한 단계 내림 ·
--   사흘 무사하면 한 단계 올림(최대 4). days: 날마다 {n 요청 수, peak 1분 최대, run 그 속도가 이어진 분, lv 그날 단계, blocks 막힘}.
--   (지우는 것 없음 · workers/…/collectors/polite.py SEED 와 같은 처음 값)
create table if not exists ops.addr_pace (
  ip text primary key,
  level int not null default 3 check (level between 1 and 4),
  clean_days int not null default 0,
  last_block_date date,
  days jsonb not null default '{}'::jsonb,
  note text,
  updated_at timestamptz not null default now()
);
alter table ops.addr_pace enable row level security;  -- 손님 쪽(anon · authenticated)에서는 못 봄

insert into ops.addr_pace (ip, level, last_block_date, note)
values ('222.117.242.156', 3, null, '회사'),
       ('125.178.70.62', 2, date '2026-12-26', '집 — 12/26 세 번 막힘, 12/30 부터')
on conflict (ip) do nothing;
