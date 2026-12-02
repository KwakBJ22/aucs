-- 수집 작업 무거운 쿼리 색인 둘(12/2 대표님 「작업해」 — 서비스 빠르게 이어서). 손님 화면과 같은 DB 라 매시 돌 때 함께 느려졌음.
-- ① 분석 「다시 볼 물건」(jobs/analyze STALE_SQL): 물건마다 「분석 뒤 새로 받은 서류가 있나」 — 사건 + 받은 시각 색인이 없어
--    사건 서류를 모두 읽고 시각을 거름(매시 1.6~5.9초).
create index if not exists court_doc_raw_case_fetched on raw.court_doc_raw (case_id, fetched_at);
-- ② 추천 점수(jobs/pick_scores RENT_JOIN): 물건마다 같은 지번 월세 1년 가운데값 — 색인으로 줄을 찾은 뒤 큰 실거래 표(650MB)를
--    물건마다 다시 읽음(매시 12.8초). 쓰는 칸을 색인에 넣어 표를 읽지 않게(월세가 있는 전월세 줄만).
create index if not exists trades_rent_lot on core.trades (region_code, lot_no, deal_date)
  include (monthly_rent_krw, deposit_krw, area_m2)
  where deal_kind = 'lease' and monthly_rent_krw > 0;
analyze core.trades;
