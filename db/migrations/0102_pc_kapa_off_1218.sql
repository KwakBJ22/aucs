-- 12/18 밤 대표님 「감평서는 말고 나머지는 평소처럼 돌려」: 1 · 2번 PC 감정평가서 받기 끔 — 그날 DB 에 바로 반영했고 적용 기록만 빠졌음.
-- 12/20 07:59 대표님 「1 · 2번은 감평서도 수집」으로 다시 켬(ops.pc_settings kapa_on = true).
--   그래서 이 파일은 아무것도 바꾸지 않음 — 적용하면 기록만 남음(그대로 돌리면 오늘 켠 감정평가서가 다시 꺼짐).
--   옛 내용: update ops.pc_settings set kapa_on = false where pc in (1, 2);
select 1;
