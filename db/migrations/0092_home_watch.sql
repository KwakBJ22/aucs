-- 내 집 지키기(11/29 대표님 「작업해」 — 탱크옥션 「경매개시 알림」을 더 낫게).
-- 세입자 · 집주인이 사는 집 주소를 넣으면 그 집(지역 코드 + 지번)에 새 사건(공고 전) · 새 매각공고가 들어올 때 알림.
-- 단지 알림(물건 상세에서 켬)과 같은 표 app.lot_watches 를 씀 — kind 로 나눔.
-- unit(호)을 적으면 같은 건물 다른 호 사건은 알리지 않음(아파트 세입자에게 다른 집 경매는 소음).

alter table app.lot_watches add column if not exists kind text not null default 'complex';  -- complex · home
alter table app.lot_watches add column if not exists unit text;                              -- 「401」 — 호 숫자만
comment on column app.lot_watches.kind is 'complex = 물건 상세 같은 단지 알림 · home = 내 집 지키기(11/29)';
comment on column app.lot_watches.unit is '내 집의 호(숫자만) — 있으면 그 호가 적힌 사건 · 물건만 알림';
