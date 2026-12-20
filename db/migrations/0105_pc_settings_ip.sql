-- 0105 수집 PC 의 바깥 주소(12/20 대표님 「같은 주소에서 두 PC 가 법원에 동시에 묻지 않게」):
--   12/20 13:23 1번 · 2번이 같은 집 인터넷에서 함께 물어 둘 다 막힘. PC 가 읽을 때마다 자기 바깥 주소를 적고,
--   같은 주소에서 90분 안에 신호가 있는 다른 PC 가 있으면 우선순위(3 > 2 > 1)가 낮은 쪽이 법원 일을 쉼(pc_settings.gate).
--   (번호 0103 은 이미 admin_kbjkwak 이 써서 0105 로 만듦 · 지우는 것 없음)
alter table ops.pc_settings add column if not exists last_ip text;
alter table ops.pc_settings add column if not exists last_ip_at timestamptz;
