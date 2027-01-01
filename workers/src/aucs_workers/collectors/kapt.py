"""K-apt 단지 정보(11/30 대표님 — 탱크옥션보다 낫게 「단지 정보를 계산에」) → ref.kapt.

    uv run python -m aucs_workers.collectors.kapt               # 하루 한 번(매시 묶음): 목록 → 기본 → 상세
    uv run python -m aucs_workers.collectors.kapt --cap 300     # 기본 · 상세 정보를 이만큼만

- 국토교통부 공동주택 단지 목록(15057332 AptListService4 getSigunguAptList4) · 기본 · 상세 정보(15058453
  AptBasisInfoServiceV5 getAphusBassInfoV5 · getAphusDtlInfoV5). 키: DATA_GO_KR_SERVICE_KEY. 기능마다 하루 5,000번.
- 1) 진행 중인 아파트 · 연립 물건의 시군구 단지 목록(30일마다) 2) 그 물건들 법정동의 단지 기본 정보(주소 지번 · 세대 ·
  난방 · 복도/계단, 180일마다) 3) 물건 지번과 맞는 단지만 상세 정보(주차 지상 · 지하 · 승강기, 90일마다).
- 오류 · 하루 한도면 받은 데까지 두고 멈춤. 결과 logs/kapt.log.
"""

import argparse
import json
import os
import re
import time
from datetime import date
from typing import Any
from urllib.parse import unquote

import httpx
from aucs_rules.building import lot_key, parse_jibun
from psycopg.types.json import Jsonb

from aucs_workers.db import ROOT, connect
from aucs_workers.jobs.runlog import run

GOV = "https://apis.data.go.kr/1613000"
LIST = f"{GOV}/AptListService4/getSigunguAptList4"
BASIS = f"{GOV}/AptBasisInfoServiceV5/getAphusBassInfoV5"
DETAIL = f"{GOV}/AptBasisInfoServiceV5/getAphusDtlInfoV5"
GAP = 1.0  # 12/1: 0.15초 간격 큰 판에서 「HTTP_ERROR」가 쏟아짐 — 1초당 한도를 확인 못 해 넉넉히(대표님)
LOG = ROOT / "logs" / "kapt.log"
RAW = ROOT / "logs" / "kapt_raw.txt"
HOMES = "아파트|연립"

ITEMS_WHERE = f"""i.sale_date >= current_date and i.status_code is distinct from 'gone'
  and i.usage_name ~ '{HOMES}' and length(i.region_code) = 10 and coalesce(i.lot_no, '') <> ''"""
SGG_SQL = f"""select distinct left(i.region_code, 5) from core.items i where {ITEMS_WHERE}
  and not exists (select 1 from ref.kapt k where left(k.bjd_code, 5) = left(i.region_code, 5)
                  and k.listed_at > now() - interval '30 days')"""
# 11/30: 한 법정동에 단지가 많아(진행 동네 단지 1만여 곳) 하루 한도로는 며칠 걸림 → 물건 이름(building_desc 첫 낱말)과
# 단지 이름 앞 세 글자가 같은 단지부터
_NORM = "left(regexp_replace({0}, '아파트|\\s|\\(.*\\)|제?\\d+동.*', '', 'g'), 3)"
BASIS_SQL = f"""select k.kapt_code from ref.kapt k
  join (select i.region_code, min(i.sale_date) d,
               array_agg(distinct {_NORM.format("split_part(i.building_desc, ' ', 1)")}) names
        from core.items i where {ITEMS_WHERE} group by 1) x
    on x.region_code = k.bjd_code
  where k.basis_at is null or k.basis_at < now() - interval '180 days'
  order by ({_NORM.format("k.name")} = any(x.names)) desc, x.d, k.kapt_code limit %s"""
DETAIL_SQL = """select k.kapt_code from ref.kapt k
  join (select unnest(%s::text[]) as bjd, unnest(%s::text[]) as jk) x on x.bjd = k.bjd_code and x.jk = k.jibun_key
  where k.detail_at is null or k.detail_at < now() - interval '90 days'
  limit %s"""


class Stop(Exception):
    pass


def rows_of(d: Any) -> tuple[list[dict[str, Any]], int]:
    """응답에서 줄(kaptCode 가 든 dict)과 전체 건수를 깊이 훑어 찾음(순수 함수) — 기능마다 껍데기가 달라서
    (11/30 기본 정보 1,200건 중 41건만 읽혔음)."""
    total, rows, stack = 0, [], [d]
    while stack:
        x = stack.pop()
        if isinstance(x, dict):
            if "kaptCode" in x:
                rows.append(x)
                continue
            if x.get("totalCount") not in (None, ""):
                total = int(x["totalCount"])
            stack.extend(x.values())
        elif isinstance(x, list):
            stack.extend(reversed(x))
    return rows, total


def get(c: httpx.Client, url: str, params: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
    """한 번 묻기. 12/1: 큰 판에서 2,500번 중 2,454번이 HTTP 200 + 「HTTP_ERROR」(코드 04) 껍데기로 옴(20건 시험은 모두 됨)
    → 그 답은 빈 답이 아니라 실패로 보고 쉬었다 세 번까지 다시 묻고, 그래도면 Stop(하루 한도만 쓰지 않게)."""
    for attempt in range(4):
        time.sleep(GAP if attempt == 0 else 5 * attempt)
        try:
            r = c.get(url, params=params)
        except httpx.HTTPError:
            continue
        text = (r.text or "").strip()
        if not text.startswith("{"):
            raise Stop(f"HTTP {r.status_code} {text[:200]}")
        d = json.loads(text)
        err = (d.get("OpenAPI_ServiceResponse") or {}).get("cmmMsgHeader") or {}
        if err:
            if str(err.get("returnReasonCode")) == "22" or r.status_code == 429:
                raise Stop(f"하루 한도 {err.get('errMsg')}")
            RAW.write_text(text[:3000], encoding="utf-8")
            continue  # 04 HTTP_ERROR 등 — 쉬었다 다시
        if r.status_code != 200:
            raise Stop(f"HTTP {r.status_code} {text[:200]}")
        head = (d.get("response") or d).get("header") or {}
        if str(head.get("resultCode") or "00") not in ("00", "0", "000"):
            raise Stop(f"오류 {head.get('resultCode')} {head.get('resultMsg')}")
        rows, total = rows_of(d)
        if not rows:
            RAW.write_text(text[:3000], encoding="utf-8")  # 빈 답은 원문을 남김
        return rows, total
    raise Stop(
        f"네 번 물어도 오류 — {url.rsplit('/', 1)[-1]} {params.get('kaptCode', params.get('sigunguCode'))}"
    )


_JIBUN = re.compile(r"\s(산?\d{1,4}(?:-\d{1,4})?)(?:\s|$|,)")


def jibun_key(address: str | None) -> str | None:
    """「경기도 용인수지구 풍덕천동 687-1 수지우성그린빌」 → 「0687-0001」(첫 지번, 순수 함수)."""
    m = _JIBUN.search(address or "")
    p = parse_jibun(m.group(1)) if m else None
    return lot_key(*p) if p else None


def _int(v: Any) -> int | None:
    try:
        return int(float(str(v).replace(",", ""))) if v not in (None, "", " ") else None
    except ValueError:
        return None


def _day(v: Any) -> str | None:
    s = re.sub(r"\D", "", str(v or ""))
    try:
        return date(int(s[:4]), int(s[4:6]), int(s[6:8])).isoformat() if len(s) == 8 else None
    except ValueError:
        return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cap", type=int, default=2500)
    a = ap.parse_args()
    key = os.getenv("DATA_GO_KR_SERVICE_KEY", "").strip().strip("\"'")
    key = unquote(key) if "%" in key else key
    if not key:
        raise SystemExit("DATA_GO_KR_SERVICE_KEY 가 비어 있습니다 (.env)")
    out: list[str] = []
    with (
        connect() as conn,
        run(conn, "kapt", "K-apt 단지 정보") as job,
        httpx.Client(timeout=30) as c,
    ):
        try:
            # 1) 시군구 단지 목록
            sggs = [r[0] for r in conn.execute(SGG_SQL).fetchall()]
            n_list = 0
            for sgg in sggs:
                page = 1
                while True:
                    rows, total = get(c, LIST, {"serviceKey": key, "sigunguCode": sgg, "numOfRows": 1000,
                                                "pageNo": page})  # fmt: skip
                    for x in rows:
                        if not x.get("kaptCode"):
                            continue
                        conn.execute(
                            """insert into ref.kapt (kapt_code, name, bjd_code) values (%s, %s, %s)
                               on conflict (kapt_code) do update set name = excluded.name,
                                 bjd_code = excluded.bjd_code, listed_at = now()""",
                            (x["kaptCode"], x.get("kaptName"), str(x.get("bjdCode") or "")),
                        )
                        n_list += 1
                    if not rows or page * 1000 >= total:
                        break
                    page += 1
                conn.commit()
            out.append(f"목록: 시군구 {len(sggs)} · 단지 {n_list:,}")
            # 2) 진행 물건 동네 단지 기본 정보
            codes = [r[0] for r in conn.execute(BASIS_SQL, (a.cap,)).fetchall()]
            empty = 0
            for i, code in enumerate(codes, 1):
                rows, _ = get(c, BASIS, {"serviceKey": key, "kaptCode": code})
                b = rows[0] if rows else {}
                if not b:
                    empty += 1
                    continue
                conn.execute(
                    """update ref.kapt set address = %s, jibun_key = %s, units = %s, dongs = %s, use_date = %s,
                         heat = %s, hall = %s, mgr = %s, basis = %s, basis_at = now() where kapt_code = %s""",
                    (b.get("kaptAddr"), jibun_key(b.get("kaptAddr")), _int(b.get("kaptdaCnt") or b.get("hoCnt")),
                     _int(b.get("kaptDongCnt")), _day(b.get("kaptUsedate")), b.get("codeHeatNm"),
                     b.get("codeHallNm"), b.get("codeMgrNm"), Jsonb(b), code),
                )  # fmt: skip
                if i % 100 == 0:
                    conn.commit()
            conn.commit()
            out.append(f"기본 정보: {len(codes):,} · 빈 답 {empty:,}(logs/kapt_raw.txt)")
            # 3) 물건 지번과 맞는 단지 상세 정보
            pairs = {(rc, lot_key(*p)) for rc, lot in conn.execute(
                f"select distinct i.region_code, i.lot_no from core.items i where {ITEMS_WHERE}").fetchall()
                if (p := parse_jibun(lot))}  # fmt: skip
            codes = [
                r[0]
                for r in conn.execute(
                    DETAIL_SQL, ([x[0] for x in pairs], [x[1] for x in pairs], a.cap)
                ).fetchall()
            ]
            for i, code in enumerate(codes, 1):
                rows, _ = get(c, DETAIL, {"serviceKey": key, "kaptCode": code})
                d = rows[0] if rows else {}
                conn.execute(
                    """update ref.kapt set parking_ground = %s, parking_under = %s, elevators = %s, detail = %s,
                         detail_at = now() where kapt_code = %s""",
                    (_int(d.get("kaptdPcnt")), _int(d.get("kaptdPcntu")), _int(d.get("kaptdEcnt")), Jsonb(d), code),
                )  # fmt: skip
                if i % 100 == 0:
                    conn.commit()
            conn.commit()
            out.append(f"상세 정보: {len(codes):,}")
        except Stop as e:
            conn.commit()
            out.append(f"[멈춤] {e} — 받은 데까지 저장")
            LOG.write_text("\n".join(out), encoding="utf-8")
            print("\n".join(out))
            raise SystemExit(1) from e
        job.count = len(codes)
    LOG.write_text("\n".join(out), encoding="utf-8")
    print("\n".join(out))


if __name__ == "__main__":
    main()
