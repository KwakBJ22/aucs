-- 물건마다 최신 분석 한 줄(11/30 대표님 「작업해」 — 서비스 빠르게).
-- analysis.item_analysis 는 판을 모두 남겨 94만 줄 · 1.3GB(물건 2.5만, 평균 38판) — 목록 · 홈 · 추천 · 전문가 표가
-- 물건마다 이 큰 표에서 최신 판을 찾느라 전국 목록 건수 한 번에 3.1초. 최신 판만 담은 이 표(약 40MB)로 읽으면 0.05초.
-- 채우는 것: item_analysis 에 줄이 들어오거나 바뀔 때 방아쇠가 바로 맞춰 둠(분석기 코드는 그대로).
create table if not exists analysis.item_latest (
  item_id        text primary key,
  version        integer not null,
  engine_version text not null,
  computed_at    timestamptz not null,
  result         jsonb not null
);
comment on table analysis.item_latest is '물건마다 최신 분석 한 줄(item_analysis 방아쇠가 맞춰 둠, 11/30). 목록 · 홈 · 추천이 읽음.';
alter table analysis.item_latest enable row level security;

create or replace function analysis.keep_item_latest() returns trigger
language plpgsql as $$
begin
  insert into analysis.item_latest (item_id, version, engine_version, computed_at, result)
  values (new.item_id, new.version, new.engine_version, new.computed_at, new.result)
  on conflict (item_id) do update
    set version = excluded.version, engine_version = excluded.engine_version,
        computed_at = excluded.computed_at, result = excluded.result
    where analysis.item_latest.version <= excluded.version;
  return null;
end $$;

drop trigger if exists item_analysis_keep_latest on analysis.item_analysis;
create trigger item_analysis_keep_latest
  after insert or update on analysis.item_analysis
  for each row execute function analysis.keep_item_latest();

-- 처음 채우기(방아쇠를 단 뒤라 그 사이 들어온 새 판도 빠지지 않음 — 더 큰 판만 덮음)
insert into analysis.item_latest (item_id, version, engine_version, computed_at, result)
select i.item_id, a.version, a.engine_version, a.computed_at, a.result
from core.items i
join lateral (select version, engine_version, computed_at, result from analysis.item_analysis x
              where x.item_id = i.item_id order by x.version desc limit 1) a on true
on conflict (item_id) do update
  set version = excluded.version, engine_version = excluded.engine_version,
      computed_at = excluded.computed_at, result = excluded.result
  where analysis.item_latest.version <= excluded.version;

analyze analysis.item_latest;
