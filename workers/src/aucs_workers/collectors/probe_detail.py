"""물건상세가 왜 비어 오나 몇 건 보기(12/14) — DB 에 안 넣음, logs/probe_detail.log.

12/8 부터 새 사건 물건상세가 받아지는 비율이 96% → 55% → 13~16% 로 떨어짐(court_docs._details 가 실패를 조용히 넘김).
수집기와 같은 길(창 없는 크롬 · lean_context · 같은 요청)로 물건상세를 부르고 답의 꼴(status · message · data 칸)을 적음.
사건 사이 6초 · 사건마다 1번만(다시 묻지 않음) · polite 를 거치지 않음(시험이 한도 · 막힘 장부를 건드리지 않게).

    python -m aucs_workers.collectors.probe_detail B250826 2026타경50147 B000211 2026타경50147
"""

import json
import sys
import time
from pathlib import Path
from typing import Any

from aucs_workers.collectors.browser import launch_chrome, lean_context
from aucs_workers.collectors.court_docs import CASE_PAGE, JS_POST, internal_no
from aucs_workers.collectors.polite import pc_no

LOGS = Path(__file__).resolve().parents[4] / "logs"


def shape(res: dict[str, Any]) -> str:
    data = res.get("data")
    keys = sorted(data.keys()) if isinstance(data, dict) else type(data).__name__
    dr = data.get("dma_result") if isinstance(data, dict) else None
    dr_s = (
        f"dma_result 칸 {len(dr)}개" if isinstance(dr, dict) else f"dma_result={type(dr).__name__}"
    )
    return f"ok {res.get('ok')} · status {res.get('status')} · msg {str(res.get('msg') or '')[:120]!r} · data 칸 {keys} · {dr_s}"


def main() -> None:
    from playwright.sync_api import sync_playwright

    a = sys.argv[1:]
    targets = [(a[i], a[i + 1]) for i in range(0, len(a) - 1, 2)]
    pc = f"{pc_no()}번 PC"
    out: list[str] = [f"── {time.strftime('%m-%d %H:%M:%S')} {pc}"]
    with sync_playwright() as p:
        browser = launch_chrome(p, headless=True)
        page = lean_context(browser).new_page()
        page.goto(CASE_PAGE, wait_until="networkidle", timeout=60000)
        for court, case_no in targets:
            body = {"dma_srchGdsDtlSrch": {"csNo": internal_no(case_no), "cortOfcCd": court, "dspslGdsSeq": 1,
                                           "pgmId": "PGJ15BM01", "srchInfo": {}}}  # fmt: skip
            t0 = time.time()
            try:
                res = dict(page.evaluate(JS_POST, ["/pgj/pgj15B/selectAuctnCsSrchRslt.on", body]))
                out.append(f"{court} {case_no} 물건상세1 ({time.time() - t0:.1f}초): {shape(res)}")
                if not res.get("ok") or not (res.get("data") or {}).get("dma_result"):
                    out.append("   원문 앞부분: " + json.dumps(res, ensure_ascii=False)[:600])
            except Exception as e:  # noqa: BLE001
                out.append(
                    f"{court} {case_no} 물건상세1 실패({time.time() - t0:.1f}초) {type(e).__name__}: {' '.join(str(e).split())[:300]}"
                )
            page.wait_for_timeout(6000)
        browser.close()
    text = "\n".join(out)
    print(text, flush=True)
    LOGS.mkdir(exist_ok=True)
    with (LOGS / "probe_detail.log").open("a", encoding="utf-8") as f:
        f.write(text + "\n")


if __name__ == "__main__":
    from aucs_workers.collectors.polite import solo

    solo("probe_detail", main)
