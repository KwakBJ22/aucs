-- 0096 학교 위치(11/30 대표님 — 탱크옥션보다 낫게 「학교까지 거리」): 공공데이터포털 「전국초중등학교위치표준데이터」.
-- 상세 「가까운 역」 아래 초 · 중 · 고 가장 가까운 곳(직선 × 1.3 도보 어림 — WALK-01 과 같은 셈). 수집기 schools 가 통째로 갈아 끼움.
create table if not exists ref.schools (
  school_id  text primary key,
  name       text not null,
  level      text not null,               -- 초등학교 · 중학교 · 고등학교 · 그 밖(특수 등)
  found_type text,                        -- 국립 · 공립 · 사립
  branch     text,                        -- 본교 · 분교
  status     text,                        -- 운영 · 폐(원)교 등
  address    text,
  geom       geography(point, 4326) not null,
  ref_date   date,                        -- 자료 기준일
  fetched_at timestamptz not null default now()
);
create index if not exists schools_geom on ref.schools using gist (geom);
comment on table ref.schools is '전국 초 · 중 · 고 위치(공공데이터포털 표준데이터, 11/30). collectors/schools 가 통째로 갈아 끼움.';
alter table ref.schools enable row level security;
