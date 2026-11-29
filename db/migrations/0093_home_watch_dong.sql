-- 내 집 지키기 동(11/29 대표님 「호만 같고 동이 다른 집은 알림이 가면 안 되지」).
-- 단지 안 다른 동의 같은 호(101동 1203호 · 102동 1203호)를 가르려고 동을 따로 둠. 값은 동 열쇠(「101」 · 「A」 · 「가」).
alter table app.lot_watches add column if not exists dong text;
comment on column app.lot_watches.dong is '내 집의 동(열쇠 — 「101」 · 「A」) — 있으면 그 동이 적힌 사건 · 물건만(글에 동이 없으면 호만 봄)';
