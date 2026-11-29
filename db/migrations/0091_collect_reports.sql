-- 0091 수집 보고(11/29 대표님): 관리자 「작업 · 수집」에 매일 아침(어제 받은 것 · 오늘 받을 것) · 밤(오늘 받은 것) 보고.
--   1번 PC 매시 작업(court_hourly)이 jobs/collect_report.py 로 하루 두 번 씀. 같은 날 · 같은 때는 덮어씀.
create table if not exists ops.collect_reports (
  day date not null,
  kind text not null check (kind in ('morning', 'night')),
  body jsonb not null,
  created_at timestamptz not null default now(),
  primary key (day, kind)
);
