-- 0098 K-apt 단지 정보(11/30 대표님 — 탱크옥션보다 낫게 「단지 정보를 계산에」): 국토교통부 공동주택 단지 목록 · 기본 · 상세 정보.
-- 단지 전체 주차(지상 + 지하) ÷ 세대 → 「주차 세대당 N대」 · 빠듯하면 한 줄, 난방 · 복도/계단식. 수집기 kapt 가 채움.
create table if not exists ref.kapt (
  kapt_code   text primary key,
  name        text,
  bjd_code    text,                    -- 법정동 10자리(core.items.region_code 와 같은 꼴)
  jibun_key   text,                    -- 기본 정보 주소의 지번 → building.lot_key 꼴(「0687-0001」)
  address     text,
  units       int,                     -- 세대수(kaptdaCnt)
  dongs       int,
  use_date    date,
  heat        text,                    -- 지역난방 · 개별난방 · 중앙난방
  hall        text,                    -- 계단식 · 복도식 · 혼합식
  mgr         text,                    -- 자치관리 · 위탁관리
  parking_ground int,
  parking_under  int,
  elevators   int,
  basis       jsonb,
  detail      jsonb,
  listed_at   timestamptz not null default now(),
  basis_at    timestamptz,
  detail_at   timestamptz
);
create index if not exists kapt_lot on ref.kapt (bjd_code, jibun_key);
comment on table ref.kapt is 'K-apt 공동주택 단지(11/30). collectors/kapt: 목록(시군구) → 진행 물건 동네 단지 기본 정보 → 지번이 맞는 단지 상세.';
alter table ref.kapt enable row level security;
