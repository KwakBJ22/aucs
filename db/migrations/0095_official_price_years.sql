-- 0095 공시가격 해마다(11/30 대표님 — 탱크옥션보다 낫게): 올해 것 하나만 두던 raw.official_price_raw 옆에 해마다 한 줄.
-- 상세 「얼마짜리인가」에 지난 5년 흐름. 수집기 official_prices --years 가 채움(같은 필지 · 같은 해는 한 번만 물음).
create table if not exists raw.official_price_years (
  item_id    text not null,
  kind       text not null check (kind in ('apt', 'house', 'land')),
  std_year   int  not null,
  pnu        text not null,
  payload    jsonb not null,            -- 브이월드 응답(공동주택은 이 집 한 줄만 — pick_unit)
  fetched_at timestamptz not null default now(),
  primary key (item_id, kind, std_year)
);
comment on table raw.official_price_years is '공시가격 해마다(11/30). official_prices --years 가 지난 5년 + 올해를 채움. 화면은 item_detail 이 읽음.';
alter table raw.official_price_years enable row level security;
