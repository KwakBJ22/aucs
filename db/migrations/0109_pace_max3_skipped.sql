-- 0109 (12/31 대표님): 주소 속도 단계 최고 4 → 3 · 작업 기록에 「건너뜀」(skipped — 이 PC 의 다른 법원 수집기가 도는 중).
--   지우는 자료 없음. 검사 조건만 바꿔 끼움.
update ops.addr_pace set level = 3, updated_at = now() where level > 3;
alter table ops.job_runs drop constraint if exists job_runs_status_check;
alter table ops.job_runs add constraint job_runs_status_check check (status in ('running','ok','failed','stopped','skipped'));
