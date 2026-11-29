-- 0094 법원 관심 등록 수 배수(11/29 대표님 「반영해요」, WAIT-01): 회차 × 관심 묶음별 지난 60일 실제 유찰 수.
-- raw 를 거슬러 세면 5초 남짓 → 수집기(jobs/pick_scores)가 분석 뒤마다 비우고 채우고, API 는 읽기만.
create table if not exists analysis.interest_odds (
  fc          integer not null,             -- 회차(유찰 0 · 1 · 2 · 3번 이상)
  ib          integer not null,             -- 관심 묶음 0 · 1~2 · 3~5 · 6~10 · 11~20 · 21+
  f           integer not null,             -- 유찰 수
  n           integer not null,             -- 전체 수
  computed_at timestamptz not null default now(),
  primary key (fc, ib)
);
comment on table analysis.interest_odds is '회차 × 법원 관심 묶음별 유찰 수(WAIT-01 관심 배수). pick_scores 작업이 다시 채움(11/29).';
alter table analysis.interest_odds enable row level security;
