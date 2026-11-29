"""기다리면 더 싸질까(WAIT-01, 11/7 대표님).

같은 법원 · 같은 종류 · 같은 회차(유찰 0·1·2·3번 이상) 물건이 최근 6개월에 실제로 유찰된 비율.
예전 판단(팔린 물건의 낙찰가율만 보고 「곧 팔린다」)은 팔리지 않은 회차를 못 봐서 늘 비어 있었음 —
실제로는 첫 회차의 88~98%가 유찰됨(11/7 셈). 법원 안 표본이 30건 아래면 모든 법원을 합쳐 보고,
그래도 모자라면 모름. 70% 넘으면 「유찰 예상」. 손님에게는 「10건 중 9건」처럼 그대로 보여 줌.
통계(stats)는 부르는 쪽이 DB에서 모아 넣음: {(법원 코드, 종류, 회차): (유찰 수, 전체 수)} — 법원 코드 "*" 는
모든 법원 합(있으면 그대로 씀, 물건마다 다시 더하지 않게).

법원 관심 등록 수(11/29 대표님 「반영해요」): 같은 회차라도 관심이 많을수록 더 팔림(0명 16% → 21명+ 64%).
회차 × 관심 묶음의 팔린 비율 ÷ 회차 전체 팔린 비율 = 배수 x, 지금 셈(법원 · 종류 · 회차)의 팔린 비율에
(1 + x) / 2 를 곱함 — 배수를 다 곱하면 관심 많은 물건을 너무 높게 봤음(관심 6명+ 실제 45% · 다 곱하면 52%).
뒤 20일 25,095건 맞춰 보기 Brier 0.1391 → 0.1365, 관심 6명+ 2,370건 0.2407 → 0.2248(보고 1129z).
매각결과 raw 의 yuchalCnt 는 유찰된 물건이면 그 유찰까지 센 값 — 유찰이면 1을 뺌. 관심 줄은 Stats 안에
법원 코드 "#<묶음>"(모든 관심 합은 "#") · 종류 "*" 로 둠 — 관심 수는 매각기일 전에 받은 값(INTEREST_SQL).
"""

from collections.abc import Iterable
from datetime import date
from typing import Any

from aucs_rules.pick import usage_kind
from aucs_rules.result import RuleResult, Status
from aucs_rules.sale_rate import judge_failed, next_round_min_price

RULE_ID = "WAIT-01"
LOOKBACK_DAYS = 180
MIN_N = 30
LIKELY_PCT = 70
ALL = "*"  # 모든 법원을 합친 줄의 법원 코드

Stats = dict[tuple[str, str, int], tuple[int, int]]
INTEREST_DAYS = 60  # 관심 배수를 셀 지난 날 수(raw 를 거슬러 셈 — 6개월이면 무거움)
INT = "#"  # 관심 줄의 법원 코드 머리


def interest_bucket(n: int) -> int:
    """관심 등록 수 묶음: 0 · 1~2 · 3~5 · 6~10 · 11~20 · 21+."""
    for i, top in enumerate((0, 2, 5, 10, 20)):
        if n <= top:
            return i
    return 5


def _interest_factor(stats: Stats, fc: int, interest: int | None) -> float | None:
    """그 관심 묶음의 팔린 비율 ÷ 회차 전체 팔린 비율 — 표본이 모자라면 None."""
    if interest is None:
        return None
    f, n = stats.get((f"{INT}{interest_bucket(interest)}", ALL, fc), (0, 0))
    tf, tn = stats.get((INT, ALL, fc), (0, 0))
    if n < MIN_N or not tn or tf >= tn:
        return None
    return ((n - f) / n) / ((tn - tf) / tn)


def round_bucket(failed_count: int | None) -> int:
    """회차 묶음: 유찰 0·1·2번, 3번 이상은 하나로."""
    return min(failed_count or 0, 3)


def fail_odds(
    stats: Stats, court: str, kind: str, failed_count: int | None, interest: int | None = None
) -> RuleResult:
    """value = {fail, n, pct, of10, likely, scope(, interest)} 또는 None(표본 모자람).
    interest: 법원 관심 등록 수 — 관심 줄이 있으면 팔린 비율에 배수를 곱함(fail · n 은 바탕 표본 그대로)."""
    fc = round_bucket(failed_count)
    f, n = stats.get((court, kind, fc), (0, 0))
    scope = "court"
    if n < MIN_N:  # 모든 법원 합(ALL 줄이 있으면 그것, 없으면 더함)
        if (ALL, kind, fc) in stats:
            f, n = stats[(ALL, kind, fc)]
        else:
            ok = [
                v
                for (c, k, b), v in stats.items()
                if k == kind and b == fc and c != ALL and not c.startswith(INT)
            ]
            f, n = sum(v[0] for v in ok), sum(v[1] for v in ok)
        scope = "all"
    if n < MIN_N:
        return RuleResult(None, Status.UNKNOWN, RULE_ID, [{"n": n, "kind": kind, "round": fc}])
    pct = round(f * 100 / n)
    x = _interest_factor(stats, fc, interest)
    if x is not None:
        pct = round(100 - min(99.0, (100 - f * 100 / n) * (1 + x) / 2))
    value: dict[str, Any] = {
        "fail": f,
        "n": n,
        "pct": pct,
        "of10": round(pct / 10),
        "likely": pct >= LIKELY_PCT,
        "scope": scope,
    }
    if x is not None:
        value["interest"] = interest
    return RuleResult(
        value, Status.ESTIMATED, RULE_ID, [{"court": court, "kind": kind, "round": fc}]
    )


PREVIEW = "preview"  # 유찰 뒤 기일내역으로 미리 안 다음 회차(법원 공고 전)

# 통계를 모으는 조회(값: 시작일 · 오늘) — 입찰이 열려 유찰 · 매각으로 끝난 회차만. API 와 수집기가 같이 씀(11/14)
FAIL_STATS_SQL = """
select c.court_code, i.usage_name, least(coalesce(r.price_round, r.failed_count, 0), 3) as fc,
       count(*) filter (where r.result = 'failed') as f, count(*) as n
from core.rounds r join core.items i using (item_id) join core.cases c using (case_id)
where r.sale_date >= %s and r.sale_date < %s and r.result in ('failed', 'sold')
group by 1, 2, 3"""


# 관심 배수를 세는 조회(값: 시작일 · 오늘) — 매각결과(팔림 = 낙찰가 있음) × 매각기일 전 마지막 물건 목록의 관심 수.
# 60일이면 5초 남짓 → 수집기(jobs/pick_scores)만 돌려 analysis.interest_odds 에 두고, API 는 그 표를 읽음.
INTEREST_SQL = """
with r as (select distinct on (doc_key, sale_date) doc_key, sale_date,
       coalesce(nullif(payload->>'maeAmt', '')::bigint, 0) > 0 as sold,
       coalesce(nullif(payload->>'yuchalCnt', '')::int, 0) as yc
  from raw.court_result_raw where sale_date >= %s and sale_date < %s
  order by doc_key, sale_date, fetched_at desc),
p as (select distinct on (doc_key, sale_date) doc_key, sale_date, nullif(payload->>'gwansMulRegCnt', '')::int as g
  from raw.court_item_raw where sale_date >= %s and sale_date < %s
   and fetched_at < sale_date::timestamp - interval '9 hours'
  order by doc_key, sale_date, fetched_at desc)
select least(greatest(yc - case when sold then 0 else 1 end, 0), 3) as fc, g,
       count(*) filter (where not sold) as f, count(*) as n
from r join p using (doc_key, sale_date) where g is not null group by 1, 2"""


def fold_interest(rows: Iterable[dict[str, Any]]) -> list[tuple[int, int, int, int]]:
    """INTEREST_SQL 줄(관심 수마다) → [(회차, 관심 묶음, 유찰 수, 전체 수)] — analysis.interest_odds 줄 꼴."""
    acc: dict[tuple[int, int], tuple[int, int]] = {}
    for x in rows:
        k = (int(x["fc"]), interest_bucket(int(x["g"])))
        f, n = acc.get(k, (0, 0))
        acc[k] = (f + int(x["f"]), n + int(x["n"]))
    return [(fc, ib, f, n) for (fc, ib), (f, n) in sorted(acc.items())]


def add_interest(stats: Stats, rows: Iterable[Any]) -> Stats:
    """(회차, 관심 묶음, 유찰 수, 전체 수) 줄(튜플 또는 dict)을 Stats 의 관심 줄로 더함(관심 합 "#" 도)."""
    for x in rows:
        fc, ib, f, n = (x["fc"], x["ib"], x["f"], x["n"]) if isinstance(x, dict) else x
        for k in ((f"{INT}{ib}", ALL, int(fc)), (INT, ALL, int(fc))):
            a, b = stats.get(k, (0, 0))
            stats[k] = (a + int(f), b + int(n))
    return stats


def fold_stats(rows: Iterable[dict[str, Any]]) -> Stats:
    """FAIL_STATS_SQL 줄 → {(법원 코드, 종류, 회차): (유찰 수, 전체 수)} — 법원별 + 모든 법원 합."""
    out: Stats = {}
    for x in rows:
        kind, fc = usage_kind(x["usage_name"]), int(x["fc"])
        for k in ((x["court_code"], kind, fc), (ALL, kind, fc)):
            f, n = out.get(k, (0, 0))
            out[k] = (f + int(x["f"]), n + int(x["n"]))
    return out


def next_round(
    r: dict[str, Any], stats: Stats, reduction: dict[str, Any], today: date
) -> dict[str, Any]:
    """「기다리면 더 싸질 물건」 판단 한 곳(홈 추천 · 모아 보기 · 미리 매겨 두는 추천 점수).

    r: 물건 한 줄(status_code · court_code · usage_name · failed_count · min_price_krw).
    reduction: 기준표 court_reduction_pct({법원 코드: {pct}}). 유찰 예상이면 next_min_krw 를 더함."""
    preview = r["status_code"] == PREVIEW
    odds: dict[str, Any] | None = (
        None
        if preview
        else fail_odds(
            stats,
            r["court_code"],
            usage_kind(r["usage_name"]),
            round_bucket(judge_failed(r)),
            r.get("court_interest"),
        ).value
    )
    out: dict[str, Any] = {
        "preview": preview,
        "fail_odds": odds,
        "likely_fail": bool(odds and odds["likely"]),
    }
    if out["likely_fail"] and r["min_price_krw"]:
        red_pct = (reduction.get(r["court_code"]) or {}).get("pct")
        out["next_min_krw"] = next_round_min_price(r["min_price_krw"], red_pct).value
    return out
