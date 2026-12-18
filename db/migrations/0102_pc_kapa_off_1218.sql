-- 12/18 밤 대표님 「감평서는 말고 나머지는 평소처럼 돌려」: 1 · 2번 PC 감정평가서 받기 끔(나머지 수집은 그대로).
--   다시 켤 때: update ops.pc_settings set kapa_on = true where pc in (1, 2);
update ops.pc_settings set kapa_on = false where pc in (1, 2);
