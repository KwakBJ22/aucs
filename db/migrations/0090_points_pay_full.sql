-- 0090 포인트로 결제금액 전액까지(11/28 대표님 「80% 말고 100% 다 쓰도록」): 기준표 points 에 11/28 줄 — pay_max_pct 80 → 100.
insert into ref.rule_tables (rule_key, valid_from, value, basis)
select 'points', date '2026-11-28', value || '{"pay_max_pct": 100}'::jsonb,
       basis || ' · 11/28 대표님: 결제 금액의 80% → 전액(100%)까지'
from (select value, basis from ref.rule_tables where rule_key = 'points' order by valid_from desc limit 1) p
on conflict (rule_key, valid_from) do update set value = ref.rule_tables.value || '{"pay_max_pct": 100}'::jsonb;
