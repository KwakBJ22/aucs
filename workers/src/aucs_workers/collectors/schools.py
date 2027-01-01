"""학교 위치(11/30 대표님 — 탱크옥션보다 낫게 「학교까지 거리」) → ref.schools.

    uv run python -m aucs_workers.collectors.schools            # 받아서 표를 통째로 갈아 끼움
    uv run python -m aucs_workers.collectors.schools --probe    # 첫 쪽만 받아 보여 주기(DB 안 바꿈)
    uv run python -m aucs_workers.collectors.schools --if-old 90   # 받은 지 90일 안이면 그냥 끝

- 공공데이터포털 「전국초중등학교위치표준데이터」(api.data.go.kr tn_pubr_public_elesch_mskul_lc_api) — 전국 약 1.2만 곳,
  학교 이름 · 학교급 · 설립 · 본교/분교 · 운영상태 · 주소 · 위도 · 경도. 해마다 갱신.
- 키: .env 의 DATA_GO_KR_SERVICE_KEY. 응답이 「등록되지 않은 서비스」 · 「SERVICE_KEY」 오류면 포털에서 이 자료 활용신청부터.
- 받다 끊기거나 5,000곳이 안 되면 표를 그대로 둠. 결과 logs/schools.log.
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

from aucs_workers.db import ROOT, connect
from aucs_workers.jobs.runlog import run

URL = "https://api.data.go.kr/openapi/tn_pubr_public_elesch_mskul_lc_api"
PER = 1000
MIN_ROWS = 5_000
LOG = ROOT / "logs" / "schools.log"
# 표준데이터는 영문 칸 이름(API) · 한글 칸 이름(파일) 둘 다 있음 — 어느 쪽이 와도 읽음
KEYS = {
    "id": ("schoolId", "학교ID"),
    "name": ("schoolNm", "학교명"),
    "level": ("schoolSe", "학교급구분"),
    "found": ("fondType", "설립형태"),
    "branch": ("bnhhSe", "bnhhYn", "본교분교구분"),
    "status": ("operSttus", "운영상태"),
    "road": ("rdnmadr", "소재지도로명주소"),
    "jibun": ("lnmadr", "소재지지번주소"),
    "lat": ("latitude", "위도"),
    "lon": ("longitude", "경도"),
    "date": ("referenceDate", "데이터기준일자"),
}


def _get(x: dict[str, Any], k: str) -> str:
    for name in KEYS[k]:
        v = x.get(name)
        if v not in (None, ""):
            return str(v).strip()
    return ""


def _day(v: str) -> str | None:
    s = re.sub(r"\D", "", v)
    if len(s) != 8:
        return None
    try:
        return date(int(s[:4]), int(s[4:6]), int(s[6:])).isoformat()
    except ValueError:
        return None


def to_rows(items: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    """API 줄 → ref.schools 줄(순수 함수). 좌표가 없거나 나라 밖이면 뺌 · 같은 학교 ID 는 한 줄."""
    out: dict[str, tuple[Any, ...]] = {}
    for x in items:
        sid, name = _get(x, "id"), _get(x, "name")
        try:
            lat, lon = float(_get(x, "lat")), float(_get(x, "lon"))
        except ValueError:
            continue
        if not sid or not name or not (33 <= lat <= 39 and 124 <= lon <= 132):
            continue
        out[sid] = (sid, name, _get(x, "level") or "그 밖", _get(x, "found") or None,
                    _get(x, "branch") or None, _get(x, "status") or None,
                    _get(x, "road") or _get(x, "jibun") or None, lon, lat, _day(_get(x, "date")))  # fmt: skip
    return list(out.values())


def page(client: httpx.Client, key: str, n: int) -> tuple[list[dict[str, Any]], int]:
    for attempt in range(3):
        time.sleep(0.3)
        try:
            r = client.get(
                URL, params={"serviceKey": key, "pageNo": n, "numOfRows": PER, "type": "json"}
            )
            text = (r.text or "").strip()
            if not text.startswith("{"):
                raise SystemExit(
                    f"응답 이상(HTTP {r.status_code}): {text[:300]}\n  → 포털에서 이 자료 활용신청을 확인하세요"
                )
            d = json.loads(text)
            if (
                r.status_code != 200 or "OpenAPI_ServiceResponse" in d
            ):  # 11/30: 활용신청 전이면 403 + 「등록되지 않은 서비스키」
                msg = f"응답 오류(HTTP {r.status_code}): {text[:300]}\n  → 포털에서 이 자료 활용신청을 확인하세요"
                LOG.write_text(msg, encoding="utf-8")
                raise SystemExit(msg)
            break
        except (httpx.HTTPError, ValueError):
            time.sleep(3 * (attempt + 1))
    else:
        raise SystemExit(f"{n}쪽을 못 받음 — 표는 그대로 둠")
    res = (
        d.get("response") or d
    )  # 11/30 실제 답은 감싸는 「response」 없이 header · body 가 바로 옴
    head = res.get("header") or {}
    if str(head.get("resultCode") or "00") not in ("00", "0"):
        raise SystemExit(f"오류 {head.get('resultCode')} {head.get('resultMsg')} — 표는 그대로 둠")
    body = res.get("body") or {}
    items = body.get("items") or []
    if isinstance(items, dict):
        items = items.get("item") or []
    items = [items] if isinstance(items, dict) else items
    if n == 1 and not items:  # 빈 답이면 원문을 남김(11/30 — 승인 뒤 「0곳」)
        (ROOT / "logs" / "schools_raw.txt").write_text(
            json.dumps(d, ensure_ascii=False)[:3000], encoding="utf-8"
        )
    return items, int(body.get("totalCount") or 0)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--if-old", type=int, default=0, help="받은 지 이 날 수 안이면 받지 않음")
    a = ap.parse_args()
    key = os.getenv("DATA_GO_KR_SERVICE_KEY", "").strip().strip("\"'")
    key = unquote(key) if "%" in key else key
    if not key:
        raise SystemExit("DATA_GO_KR_SERVICE_KEY 가 비어 있습니다 (.env)")
    with connect() as conn:
        if a.if_old:
            last = conn.execute("select max(fetched_at)::date from ref.schools").fetchone()[0]  # type: ignore[index]
            if last and (date.today() - last).days < a.if_old:
                print(f"학교 위치는 {last} 에 받음 — 건너뜀")
                return
        with httpx.Client(timeout=60, headers={"Accept": "application/json"}) as c:
            first, total = page(c, key, 1)
            if a.probe:
                msg = f"전체 {total:,}곳 · 첫 줄:\n{json.dumps(first[:2], ensure_ascii=False, indent=1)}"
                LOG.write_text(msg, encoding="utf-8")
                print(msg)
                return
            items = list(first)
            n = 2
            while len(items) < total:
                got, _ = page(c, key, n)
                if not got:
                    break
                items += got
                n += 1
        rows = to_rows(items)
        msg = f"[받음] {len(items):,}줄(전체 {total:,}) → 학교 {len(rows):,}곳"
        print(msg)
        if len(rows) < MIN_ROWS:
            LOG.write_text(
                msg
                + f"\n적어서 표를 그대로 둠 · 첫 줄: {json.dumps(items[:1], ensure_ascii=False)}",
                encoding="utf-8",
            )
            raise SystemExit(msg + " — 적어서 표를 그대로 둠")
        with run(conn, "schools", "학교 위치") as job:
            conn.execute("delete from ref.schools")
            with conn.cursor() as cur:
                cur.executemany(
                    """insert into ref.schools (school_id, name, level, found_type, branch, status, address, geom, ref_date)
                       values (%s,%s,%s,%s,%s,%s,%s, st_setsrid(st_makepoint(%s,%s),4326)::geography, %s)""",
                    rows,
                )
            conn.commit()
            job.count = len(rows)
        LOG.write_text(msg, encoding="utf-8")
    print(f"끝: 학교 {len(rows):,}곳")


if __name__ == "__main__":
    main()
