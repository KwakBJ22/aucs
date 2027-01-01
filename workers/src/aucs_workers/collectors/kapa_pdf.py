"""감정평가서 원본 받기 (11/4 대표님 — 한국감정평가사협회 사용 허락, 법원 「감정평가서 보기」와 같은 길).

11/4 대표님 브라우저에서 본 길: 법원 물건 화면의 「감정평가서 보기」 → 법원 팝업(PGJ15BP03) → KAPA 열람 페이지 →
그 안의 틀이 `https://ca.kapanet.or.kr/{8자}/{명령횟차 3자리}/{8자}/{감정서 번호}.pdf` 를 엶.
앞뒤 8자는 계산할 수 없고 팝업 안에서만 채워지므로, **법원 화면을 실제로 열고 그 화면의 팝업을 띄워**(단추가 부르는 것과 같은 함수)
브라우저가 여는 PDF 주소를 받습니다. 주소·머리말을 꾸미지 않습니다.
받은 PDF 는 저장하지 않고 회사 이름 · 쪽수 · 앞부분 글만 raw 'appraisal_pdf' 에 남깁니다.
팝업 한 번 = 법원 요청 한 번(감정평가서 정보)으로 셈 — 법원 하루 한도·시간 몫(polite.py) 안에서만.

    uv run python -m aucs_workers.collectors.kapa_pdf            # 관심 → 입찰 가까운 순, 하루 150건
    uv run python -m aucs_workers.collectors.kapa_pdf --probe    # 한 건만 — 무슨 일이 있었는지 logs/kapa_probe.txt
    uv run python -m aucs_workers.collectors.kapa_pdf --probe --headless   # 예전처럼 창 없는 크롬으로(견줘 보기)

11/7: 창 없는 크롬(headless)에서는 KAPA 화면이 비어 나옴(휴대폰·보통 크롬은 열림) → 기본을 「창을 화면 밖에 띄운 보통 크롬」으로.
    uv run python -m aucs_workers.collectors.kapa_pdf --probe --show --case B000210 2023타경106499   # 그 사건, 창을 띄워서

11/29 대표님: KAPA 에 물으니 정식 길은 없고 각자 받아 간다고 함 → 다시 받음. 사람 속도로(사건 사이 2~3분),
하루 한도는 처음 500건 · 사흘 막히지 않으면 20% 늘림(최대 2,000) · 「비정상적인 접근」이 나오면 그날만 멈추고 한도 20% 줄임.
1번 PC 법원 매시(court_hourly)가 차례마다 뒤에서 띄우고, 다음 차례 전(AUCS_DEADLINE)에 끝냄. 받은 원본은 손님이 열게
Storage(appraisal-pdfs) · core.appraisal_files 에도 올림(appraisal_folder.upload 와 같은 길).
"""

import argparse
import json
import os
import random
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

from aucs_workers import pc_status
from aucs_workers.collectors import kapa_queue
from aucs_workers.collectors.appraisal_folder import upload
from aucs_workers.collectors.browser import launch_chrome, save_data
from aucs_workers.collectors.court_docs import JS_POST
from aucs_workers.collectors.parse import checksum
from aucs_workers.collectors.polite import (
    Blocked,
    DailyLimitReached,
    Polite,
    address_resting,
    mark_address_block,
    pc_no,
    record_block,
)
from aucs_workers.db import connect
from aucs_workers.extract.appraisal_pdf import read_pdf
from aucs_workers.jobs.runlog import run

DAY_MAX = 150  # --probe · --case 가 아닌 손으로 돌릴 때의 옛 한도(매시 차례는 BUDGET 의 하루 한도)
# 11/29 대표님: 하루 500건에서 서서히 늘림 — 사흘 막히지 않으면 20%, 막히면 20% 줄임
START_CAP, CAP_MAX, GROW_AFTER_DAYS = 100, 200, 3
# 12/13 대표님 「다운로드 수는 늘려도 된다」: 성공 · 실패를 나눠 봄 — 1번 PC 하루 100건 × 4일(12/9~12/12) 무사,
#   하루 약 225건 + 밤 3시간 138건 몰아 받기(11/29~30) · 이틀 239 · 226건(12/3~4) 뒤 「Too Many Requests」 며칠.
#   → 사흘 무사할 때마다 한 칸씩(100 → 130 → 160 → 200, 실패했던 230건 아래까지), 막히면 마지막으로 무사했던 칸으로.
CAP_STEPS = (100, 130, 160, 200)
# 12/13: 최근 3일(오늘 포함) 합계 400건이면 그날 쉼(전엔 7일 700건) — 실패는 2~3일에 쌓인 양(380건 + 몰아 받기 · 이틀 465건)
SUM_DAYS, SUM_MAX = 3, 400
# 12/13 하루 고르게(22시까지 나눠 받기)는 12/14 대표님 「너무 늦다」로 그만 — 아래 CASE_GAP · HOUR_MAX. spread_gap 은 보기용으로만 남김
SPREAD_END_HOUR = 22
HEAVY_DAY = 300  # 12/5: 이보다 많이 받은 다음 날은 한도 절반
GAP_SEC, GAP_JITTER = 45, 30  # 손으로 돌릴 때 옛 간격(45초~1분 15초)
# 12/14 대표님 「텀이 너무 띄워졌다」: 하루 고르게(9분 간격, 3시간에 10건)는 근거 없이 느렸음 — 무사했던 12/9~12/12 는
#   1분 남짓 간격으로 하루 100건을 두세 시간에. 실패는 이틀 230건+ · 3시간 138건(시간 46건).
#   → 사건 사이 1~2분 · 시간당 많아야 40건(100건 약 2시간 반)
# 12/21 대표님 「1~2분은 너무 느리다」: 사건 사이 30초~1분으로 사흘 해 봄(시간 40건은 그대로 — 시간 46건에 막혔음). 막히면 60, 120 으로 되돌림
CASE_GAP_MIN, CASE_GAP_MAX, HOUR_MAX = 30, 60, 40
BUDGET = Path(__file__).resolve().parents[4] / "logs" / "kapa_budget.json"
COURT_PAGE = "https://www.courtauction.go.kr/pgj/index.on?w2xPath=/pgj/ui/pgj100/PGJ151F00.xml"
WAIT_SEC = 20
# 11/29: 원본이 아직 없는 사건이 섞여 3건 연달아 못 받자 하루를 쉬어 버림 → 못 받은 사건은 사흘 건너뛰고 다음 사건으로,
#   10건 연달아 못 받을 때만(KAPA 쪽 문제) 한 시간 쉼
MISS_STOP = 10
PAUSE_HOURS = 1
# 11/30 대표님: 못 받은 사건 다시 묻기 — 시간 넘김(slow)은 1시간 뒤 → 다음 날 → 사흘마다,
#   법원 「없음」(none)은 이틀 뒤, 매각일이 3일 안이면 매일
MISS_KEEP_DAYS = 30
PAUSE = Path(__file__).resolve().parents[4] / "logs" / "kapa_paused.txt"
MISSED = Path(__file__).resolve().parents[4] / "logs" / "kapa_missed.json"  # {사건: {at, n, kind}}
# 11/29 대표님: KAPA 는 한 세션 5건째쯤 캡차를 띄움(대표님 확인) — 매시 차례는 캡차로 보이면 그 차례만 끝냄(사건은 건너뛰지 않음).
#   --assist: 창을 띄워 두고 캡차가 나오면 대표님이 직접 풀 때까지 기다렸다 이어 받음 — 한 번 풀면 몇 건까지 되는지 재기
ASSIST_WAIT_SEC = 600
ASSIST_LOCK = (
    Path(__file__).resolve().parents[4] / "logs" / "kapa_assist.lock"
)  # 시험 중에는 매시 차례가 쉼
ASSIST_LOG = Path(__file__).resolve().parents[4] / "logs" / "kapa_assist.log"
CAPTCHAS: list[float] = []  # --assist 에서 캡차를 기다린 때(풀고 이어 받은 횟수 세기)
# 11/7: KAPA 가 「비정상적인 접근 감지 — 자동 조회 차단」 화면을 줌 → 우회하지 않고 멈춤.
# 11/29 대표님: 막힌 그날만 멈추고 다음 날 다시(파일 날짜가 오늘이면 쉼, 지난날이면 지우고 이어 받음)
BLOCKED = Path(__file__).resolve().parents[4] / "logs" / "kapa_blocked.txt"
# 11/30 대표님: 막히면 그날 내내 멈추지 않음 — 2시간 쉬고 한 건 시험 → 받히면 사건 사이를 1.5배로 늘려 이어 받음,
#   여전히 막혀 있으면 또 2시간 · 다시 받다가 같은 날 또 막히면 그날은 멈춤(한도 ×0.8 · 알림은 처음 막힐 때)
BLOCK_REST_SEC = 2 * 3600
SLOW_AFTER_BLOCK = 1.5
_slow = 1.0  # 오늘 막힌 적이 있으면 SLOW_AFTER_BLOCK
# 11/30: 1번 PC 가 밤새 받은 뒤 「429 Too Many Requests」(nginx) · 11/29 19:55 「보안정책에 의해 차단」도 막힘 —
# 예전엔 「비정상적인 접근」만 알아봐 캡차로 적고 매시 다시 두드렸음
BLOCK_MARKS = (
    "비정상적인 접근",
    "Too Many Requests",
    "보안정책에 의해",
    "비정상적인 접속",
    "차단되었습니다",
    "차단 되었습니다",
)
# 12/5: 법원 답(msg) · 알림 창에서만 보는 글 — 화면 HTML(스크립트 글 포함)에는 쓰지 않음(잘못 막힘으로 볼까 봐)
MSG_MARKS = (*BLOCK_MARKS, "보안접속", "해당 IP", "해당IP", "차단")
# 화면 글에는 「팝업 차단 해제」 같은 안내가 있을 수 있어 「차단」 한 글자는 빼고 봄(12/13)
PAGE_MARKS = (*BLOCK_MARKS, "해당 IP", "해당IP")
# 12/4: 2번 PC 「해당 IP는 비정상적인 접속으로 … 차단되었습니다」 — 「접근」만 찾아서 못 알아봤음(캡차로 보고 기다림)
# 11/30 대표님: 막힘은 단계가 있음 — 캡차(1) → 「비정상적인 접근」 · 「보안정책」(2, 1~2시간이면 풀림) → 「Too Many Requests」(3, 몇 시간 넘게)
#   2단계면 2시간 쉬었다 다시 · 3단계면 그날 멈춤. 3단계가 오지 않게 3시간 받으면 1시간 쉼
HARD_MARK = "Too Many Requests"
# 12/1: 쉼을 꼭 1시간으로 잡으면 다음 매시 차례(:10)보다 몇 초 늦게 끝나 그 차례를 건너뛰어 실제로는 2시간 쉬었음 → 55분
WORK_SEC, BREAK_SEC = (
    10**9,
    55 * 60,
)  # 12/13: 3시간 받고 쉬기 대신 하루 고르게(SPREAD_END_HOUR) — 쉼은 쓰지 않음


# 11/30 대표님: 1번 PC(집 인터넷 — 주소 하나)는 밤 00~06시 감정평가서를 쉼(밤새 몰아 받다 막힘). 2번 PC 는 그대로
def _kapa_start() -> tuple[int, int]:
    """12/15 대표님: PC 마다 시작 시각 — 환경변수 AUCS_KAPA_START(예 08:30, 3번 회사 PC 출근 뒤). 없으면 7:10(12/11)."""
    v = (os.environ.get("AUCS_KAPA_START") or "").strip()
    try:
        h, m = v.split(":")
        return int(h), int(m)
    except ValueError:
        return 7, 10


KAPA_START = _kapa_start()


def _kapa_end() -> tuple[int, int] | None:
    """12/16 대표님 「밤에는 3번 감평서 받지 마」: PC 마다 끝 시각 — 환경변수 AUCS_KAPA_END(예 16:00). 없으면 끝 시각 없음."""
    v = (os.environ.get("AUCS_KAPA_END") or "").strip()
    try:
        h, m = v.split(":")
        return int(h), int(m)
    except ValueError:
        return None


KAPA_END = _kapa_end()


def kapa_part() -> tuple[int, int]:
    """(몫 번호, 나눌 수) — 1번 0 · 3번 1 (2번은 받지 않음)."""
    # 12/16 09:21 대표님 「2번은 감평서 받지 말라」: 감정평가서는 1번 · 3번 둘이 나눔(1번 0 · 3번 1). 2번은 매시 차례가 창을 띄우지 않음
    # 12/16 20:30: 2번이 받으면(AUCS_KAPA_ON=1 — 저녁 집에서, 3번이 밤에 쉬는 때) 3번 몫(1)을 받음
    return (1 if pc_no() in (2, 3) else 0), 2


def fixed_cap() -> int | None:
    """12/16 대표님: PC 마다 하루 건수 — AUCS_KAPA_CAP(3번 120 · 1번 80). 없으면 단계(100 → 130 …)."""
    v = (os.environ.get("AUCS_KAPA_CAP") or "").strip()
    return int(v) if v.isdigit() else None


NIGHT_REST = (0, 6)


def night_rest(now: datetime | None = None) -> bool:
    h = (now or datetime.now()).hour
    return pc_tag() == "pc1" and NIGHT_REST[0] <= h < NIGHT_REST[1]


class KapaBlocked(Exception):
    """KAPA 가 자동 조회를 막는다는 화면을 보냄 — 다시 두드리지 않음. hard = 3단계(「Too Many Requests」)."""

    def __init__(self, msg: str, hard: bool = False) -> None:
        super().__init__(msg)
        self.hard = hard


PROBE_LOG = Path(__file__).resolve().parents[4] / "logs" / "kapa_probe.txt"

# 법원 화면의 「감정평가서 보기」 단추가 부르는 것과 같은 팝업(PGJ15BM01.xml scwin.aeeWevlPopUp)
JS_OPEN = r"""
([id, court, cs, dxdy]) => {
  let name = '';
  try { name = pgjUtil.getCortOfcNm('B', court) || ''; } catch (e) {}
  com.win.openPopup('/pgj/ui/pgj100/PGJ15BP03.xml',
    { id, type: 'wframePopup', popupName: '감정평가서', top: 20, left: 20, width: 900, height: 850, modal: true },
    { paramObj: { cortOfcCd: court, cortSptNm: name, csNo: cs, dxdy } });
  return name;
}
"""
JS_CLOSE = r"""
(id) => { try { com.win.closePopup(id); } catch (e) {} const el = document.getElementById(id); if (el) el.remove(); }
"""


def read_hist() -> dict[str, int]:
    """12/5: 장부에 지난 날 건수가 아직 없을 때 — 받음 기록(kapa_assist.log)에서 날마다 센 수로 처음 한 번 채움."""
    out: dict[str, int] = {}
    try:
        lines = ASSIST_LOG.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    year = date.today().year
    for ln in lines:
        if " 받음 · " not in ln or len(ln) < 5:
            continue
        try:
            d = date(year, int(ln[0:2]), int(ln[3:5]))
        except ValueError:
            continue
        if d > date.today():
            d = d.replace(year=year - 1)
        out[d.isoformat()] = out.get(d.isoformat(), 0) + 1
    return {k: v for k, v in out.items() if (date.today() - date.fromisoformat(k)).days < 7}


def step_up(cap: int) -> int:
    """한도 한 칸 올림(맨 위면 그대로)."""
    return next((c for c in CAP_STEPS if c > cap), CAP_STEPS[-1])


def step_down(cap: int) -> int:
    """막힘 — 한 칸 내림(마지막으로 무사했던 칸, 맨 아래면 그대로)."""
    return max((c for c in CAP_STEPS if c < cap), default=CAP_STEPS[0])


def week_left(b: dict[str, Any], today: date) -> int:
    """최근 3일(오늘 포함) 합계로 오늘 더 받을 수 있는 수(12/13 — 전엔 7일)."""
    past = sum(
        int(v)
        for k, v in dict(b.get("hist") or {}).items()
        if k != today.isoformat() and (today - date.fromisoformat(k)).days < SUM_DAYS
    )
    return max(0, SUM_MAX - past - int(b.get("count") or 0))


def spread_gap(left: int, now: datetime | None = None) -> float:
    """12/13: 오늘 남은 건수를 22시까지 고르게 — 사건 사이 초(늘 GAP_SEC 보다 길게)."""
    now = now or datetime.now()
    end = now.replace(hour=SPREAD_END_HOUR, minute=0, second=0, microsecond=0)
    secs = (end - now).total_seconds()
    if left <= 0 or secs <= 0:
        return float(GAP_SEC)
    return max(float(GAP_SEC), secs / left)


def load_budget(today: date) -> dict[str, Any]:
    """오늘 KAPA 장부 — 날이 바뀌면 센 수 0, 어제 안 막혔으면 무사한 날 +1, 사흘 모이면 한도 20% 늘림."""
    try:
        b = json.loads(BUDGET.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        b = {}
    hist = {k: int(v) for k, v in dict(b.get("hist") or read_hist()).items()}
    if b.get("date") == today.isoformat():
        b["cap"] = fixed_cap() or min(int(b.get("cap") or START_CAP), CAP_MAX)
        b["hist"] = hist
        kept: dict[str, Any] = b
        return kept
    if b.get("date"):
        hist[str(b["date"])] = max(hist.get(str(b["date"]), 0), int(b.get("count") or 0))
    hist = {k: v for k, v in hist.items() if (today - date.fromisoformat(k)).days < 7}
    cap, ok = min(int(b.get("cap") or START_CAP), CAP_MAX), int(b.get("ok_days") or 0)
    if b.get("date") and not b.get("blocked"):
        ok += 1
        if ok >= GROW_AFTER_DAYS:
            cap, ok = min(CAP_MAX, step_up(cap)), 0
    # 12/5 대표님: 같은 IP 로 며칠 많이 받다 막힘(2번 PC 12/3 584건 → 12/4 · 12/5 막힘) — 하루 300건 넘게 받은 다음 날은 한도 절반
    if b.get("date") and int(b.get("count") or 0) > HEAVY_DAY:
        cap, ok = max(100, cap // 2), 0
    new: dict[str, Any] = {
        "date": today.isoformat(),
        "count": 0,
        "cap": fixed_cap() or cap,
        "ok_days": ok,
        "blocked": False,
        "hist": hist,
    }
    if float(b.get("rest_until") or 0) > time.time():  # 밤 사이에 걸친 2시간 쉼은 이어 감
        new["rest_until"] = b["rest_until"]
    return new


def rest_today(b: dict[str, Any], reason: str) -> None:
    """12/29: 「오늘 쉼」은 까닭을 따로 적음 — count(실제 받은 수)를 한도까지 채우면 다음 날 3일 합이 부풀어 하루 더 쉬었음.
    날이 바뀌면 load_budget 이 새 장부를 만들어 저절로 풀림."""
    b["rest_reason"] = reason
    save_budget(b)


def load_missed(today: date) -> dict[str, dict[str, Any]]:
    """못 받은 사건 기록 — 언제 다시 물을지는 miss_due 가 정함."""
    try:
        m = json.loads(MISSED.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    out: dict[str, dict[str, Any]] = {}
    for k, v in m.items():
        rec: dict[str, Any] = (
            {"at": f"{v}T00:00:00", "n": 1, "kind": "none"} if isinstance(v, str) else v
        )  # 11/30 전 기록(날짜만)
        if (today - datetime.fromisoformat(rec["at"]).date()).days < MISS_KEEP_DAYS:
            out[k] = rec
    return out


def miss_due(rec: dict[str, Any] | None, sale: date | None, now: datetime) -> bool:
    """다시 물을 때가 됐나(기록이 없으면 바로)."""
    if not rec:
        return True
    at = datetime.fromisoformat(rec["at"])
    days = (now.date() - at.date()).days
    if rec.get("kind") == "none":
        # 12/2 대표님: 「없음」 사건은 법원 화면에 감정평가서 단추부터 없음(직접 확인) — 빼 둠
        # 12/3 대표님: 단추가 나중에 생기기도 함(11/29 평택 2026타경189) → 매각일 1주일 안에 들면 딱 한 번만 다시 물음
        #   (처음 「없음」일 때 30초 뒤 한 번 더 묻는 「가짜 없음」 확인은 그대로)
        if int(rec.get("n", 1)) >= 2 or sale is None:
            return False
        return (sale - now.date()).days <= 7 and days >= 1
    n = int(rec.get("n", 1))
    if n <= 1:
        return now - at >= timedelta(hours=1)
    if n == 2:
        return days >= 1
    return days >= 3


def mark_miss(
    conn: psycopg.Connection, missed: dict[str, dict[str, Any]], case_id: str, kind: str
) -> int:
    """못 받음을 적음(PC 파일 + 하루 몇 건인지 보려고 DB 에도) — 같은 까닭으로 몇 번째인지 돌려줌."""
    old = missed.get(case_id)
    n = int(old.get("n", 1)) + 1 if old and old.get("kind") == kind else 1
    at = datetime.now().isoformat(timespec="seconds")
    missed[case_id] = {"at": at, "n": n, "kind": kind}
    MISSED.write_text(json.dumps(missed), encoding="utf-8")
    data = {"kind": kind, "n": n, "at": at, "pc": f"pc{pc_no()}"}
    try:
        conn.execute(
            "insert into raw.court_doc_raw (case_id, doc_kind, payload, checksum) values (%s,'appraisal_miss',%s,%s) on conflict do nothing",
            (case_id, Jsonb(data), checksum(data)),
        )
        conn.commit()
    except Exception:  # noqa: BLE001 — 기록 못 해도 받기는 계속
        conn.rollback()
    return n


def save_budget(b: dict[str, Any]) -> None:
    BUDGET.parent.mkdir(exist_ok=True)
    tmp = BUDGET.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(b), encoding="utf-8")
    os.replace(tmp, BUDGET)


NEAR_DAYS = 14  # 12/17: 이 안의 사건은 입찰 가까운 순으로 먼저


def targets(
    conn: psycopg.Connection, today: date, limit: int, part: int | None = None
) -> list[tuple[str, dict[str, Any], date]]:
    """감정서 번호가 있고 원본을 아직 안 받은 진행 사건 — 관심 물건 먼저, 그다음 입찰이 먼 것(새로 나온 것)부터.

    12/9 대표님: 입찰이 가까운 것은 곧 내려가니 오래 갈 것(새로 나온 것)부터 받아 나감(전에는 입찰 가까운 순).
    12/17 대표님 「수집현황 보고 순서 조정」: 입찰 7일 안 감정평가서 22% · 31일 넘게 73%로 뒤집혀 있었음. 수도권 지난 한 달
    유찰 13,000 · 낙찰 4,532(74% 유찰) — 가까운 사건도 대부분 다음 회차로 다시 나와 받은 원본이 그대로 쓰임 →
    입찰 14일 안(NEAR_DAYS, 오늘 입찰은 빼고)을 가까운 순으로 먼저, 그다음 먼 것부터.

    12/13: 원본 파일이 이미 있으면(감정서 번호 · 또는 예전 길로 받아 사건번호가 적힌 것) 빼어 다시 받지 않음 — 12/12 4건을 다시 받아 한도를 씀.

    part(11/29 → 12/15): 두 PC 가 나눠 받음 — 사건 번호를 둘로 갈라 2번 PC 는 0, 3번 PC 는 1(같은 사건을 둘이 받지 않게)."""
    rows = conn.execute(
        """select a.case_id, a.payload -> 'info' as info, s.d
           from (select distinct on (case_id) case_id, payload from raw.court_doc_raw
                 where doc_kind = 'appraisal' order by case_id, fetched_at desc) a
           join lateral (select min(i.sale_date) as d,
                                bool_or(exists (select 1 from app.watch_items w where w.item_id = i.item_id)) as watched
                         from core.items i where i.case_id = a.case_id and i.sale_date >= %s) s on s.d is not null
           where a.payload -> 'info' ->> 'aeeWevlNo' is not null
             and not exists (select 1 from raw.court_doc_raw p where p.case_id = a.case_id and p.doc_kind = 'appraisal_pdf'
                             and p.payload ->> 'no' = a.payload -> 'info' ->> 'aeeWevlNo')
             and not exists (select 1 from core.appraisal_files f where f.case_id = a.case_id
                             and f.appraisal_no in (a.payload -> 'info' ->> 'aeeWevlNo', split_part(a.case_id, '-', 2)))
             and (%s::int is null or abs(hashtext(a.case_id)) %% %s = %s::int)
           order by s.watched desc, (s.d > %s and s.d <= %s) desc, case when s.d > %s then s.d end, s.d desc limit %s""",
        (today, part, kapa_part()[1], part, today, today + timedelta(days=NEAR_DAYS), today, limit),
    ).fetchall()
    return [(r[0], dict(r[1]), r[2]) for r in rows]


# 11/29 대표님: 캡차가 떠도 PC 앞에 있어야 알 수 있었음 → 휴대폰 ntfy 앱으로 알림(채널 이름을 구독)
NTFY_TOPIC = os.environ.get("NTFY_TOPIC") or "aucs-kapa-98805978c4"


def pc_name() -> str:
    return f"{pc_no()}번 PC"


NTFY_LOG = (
    Path(__file__).resolve().parents[4] / "logs" / "ntfy.log"
)  # 보낸 알림 · 결과(못 보냈으면 까닭)
NTFY_HOURLY = (
    Path(__file__).resolve().parents[4] / "logs" / "ntfy_hourly.txt"
)  # 매시 캡차 알림은 한 시간에 한 번


def notify_phone(title: str, msg: str, high: bool = True) -> bool:
    """휴대폰 ntfy 알림 — 못 보내도 받기는 그대로. 결과는 logs/ntfy.log 에(11/29 알림이 안 온다고 하셔서)."""
    import urllib.request

    result = ""
    try:
        body = {
            "topic": NTFY_TOPIC,
            "title": title,
            "message": msg,
            "priority": 4 if high else 3,
            "tags": ["warning"],
        }
        req = urllib.request.Request(  # 한글 제목은 JSON 으로(머리글은 한글이 깨짐)
            "https://ntfy.sh/", data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST",
        )  # fmt: skip
        with urllib.request.urlopen(req, timeout=10) as r:
            result = f"보냄 {r.status}"
    except Exception as e:  # noqa: BLE001
        result = f"못 보냄 {type(e).__name__}: {' '.join(str(e).split())[:120]}"
        print(f"   휴대폰 알림 {result}", flush=True)
    try:
        with NTFY_LOG.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%m-%d %H:%M:%S')} {NTFY_TOPIC} {title} — {result}\n")
    except OSError:
        pass
    return result.startswith("보냄")


def show_window(page: Any) -> None:
    """12/1 대표님 「캡차 풀어 달라는데 크롬이 화면에 없다」: 크롬 창이 내려가 있거나(최소화) 다른 창 뒤 · 화면 밖에 있으면
    캡차 때 화면 가운데로 꺼내 맨 앞에 띄움(창 위치만 바꿈 — 캡차는 대표님이 풂)."""
    try:
        cdp = page.context.new_cdp_session(page)
        wid = cdp.send("Browser.getWindowForTarget")["windowId"]
        cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": "normal"}})
        # 12/15: 캡차 그림 문제가 법원 창 안에서 잘려 VERIFY 가 안 보였음 → 최대화
        cdp.send(
            "Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": "maximized"}}
        )
        cdp.detach()
    except Exception:  # noqa: BLE001
        pass
    try:
        page.bring_to_front()
    except Exception:  # noqa: BLE001
        pass


def assist_wait(page: Any, seen: list[str], n: int) -> bool:
    """원본이 안 오면(캡차로 보임) 화면을 남기고 대표님이 풀 때까지 기다림 — 풀면 브라우저가 PDF 를 열어 seen 이 참.
    11/29: 법원 「없음」 알림이 늦게 뜨는 일이 있어 기다리는 동안에도 보고, 보이면 True(캡차 아님)."""
    for _ in range(6):  # 알림이 늦게 뜨는지 3초 더 봄 — 그 뒤에 소리 · 휴대폰 알림
        if seen or blocked_now(
            page
        ):  # 막힘 화면은 캡차가 아님 — 기다리지 않음(뒤에서 막힘으로 처리)
            return False
        if no_appraisal(page, final=True):
            return True
        page.wait_for_timeout(500)
    CAPTCHAS.append(time.time())
    pc_status.report("캡차 기다림")
    try:
        page.screenshot(path=str(ASSIST_LOG.with_name(f"kapa_captcha_{n}.png")))
    except Exception:  # noqa: BLE001
        pass
    show_window(page)
    print(
        f"\a   ▶ 캡차로 보여요 — 크롬 창에서 풀어 주세요(최대 {ASSIST_WAIT_SEC // 60}분 기다림)",
        flush=True,
    )
    notify_phone(
        f"{pc_name()} 감정평가서 캡차",
        f"{time.strftime('%H:%M')} · {n + 1}번째 사건 — 크롬 창에서 풀어 주세요({ASSIST_WAIT_SEC // 60}분 기다림)",
    )
    for k in range(ASSIST_WAIT_SEC * 2):
        if seen:
            return False
        if k % 4 == 1 and blocked_now(page):
            CAPTCHAS.pop()
            print("   캡차가 아니라 막힘 화면이에요 — 쉬러 감", flush=True)
            return False
        if k % 4 == 3 and no_appraisal(page, final=True):
            CAPTCHAS.pop()
            print(
                "   법원 「감정평가서가 존재하지 않습니다」 — 캡차가 아니었어요, 다음으로",
                flush=True,
            )
            return True
        page.wait_for_timeout(500)
    notify_phone(
        f"{pc_name()} 감정평가서 창 끝남",
        f"{time.strftime('%H:%M')} · 캡차를 {ASSIST_WAIT_SEC // 60}분 안에 못 풀어 끝 — 창을 다시 띄워 주세요",
    )
    return False


NO_APPRAISAL = "NONE"  # 법원이 「감정평가서가 존재하지 않습니다」라고 한 사건(11/29 — 캡차로 잘못 보고 소리 냈음)


def pc_tag() -> str:
    return f"pc{pc_no()}"


def mark_hard_block(conn: psycopg.Connection) -> None:
    """3단계(Too Many Requests)로 오늘 멈춤을 DB 에 남김 — 다른 PC 가 보고 오늘 이 PC 몫까지 받음(12/1 대표님 「밀린 것부터」)."""
    job = f"kapa_block_{pc_tag()}"
    try:
        conn.execute("insert into ops.jobs (job_id, name_ko) values (%s, %s) on conflict do nothing",
                     (job, f"감정평가서 {pc_tag()[-1]}번 PC 3단계 막힘(그날 멈춤)"))  # fmt: skip
        conn.execute(
            "insert into ops.job_runs (job_id, status, finished_at, item_count, message) values (%s, 'ok', now(), 0, %s)",
            (job, "Too Many Requests — 오늘은 다른 PC 가 이 몫까지"),
        )
        conn.commit()
    except Exception:  # noqa: BLE001
        conn.rollback()


def other_blocked_today(conn: psycopg.Connection) -> bool:
    row = conn.execute(  # 12/16: 다른 PC 가 하나라도 오늘 막혔으면(세 PC)
        """select 1 from ops.job_runs where job_id like 'kapa_block_pc%%' and job_id <> %s
           and (started_at at time zone 'Asia/Seoul')::date = (now() at time zone 'Asia/Seoul')::date limit 1""",
        (f"kapa_block_{pc_tag()}",),
    ).fetchone()
    return row is not None


def blocked_now(page: Any) -> bool:
    """11/30: 「Too Many Requests」 · 「비정상적인 접근」 · 「보안정책」 화면이 떴는지 — 캡차로 보고 10분 기다리던 것을 바로 알아봄."""
    # 12/13: 법원 「해당 IP는 … 차단」이 감정평가서 팝업(따로 뜬 창)에 떠서 못 알아봄 — 창 모두를 봄
    for pg in page.context.pages:
        for f in pg.frames:
            try:
                txt = str(f.evaluate("document.body ? document.body.innerText : ''") or "")
            except Exception:  # noqa: BLE001
                continue
            if any(m in txt for m in PAGE_MARKS):
                return True
    return False


COURT_BLOCKED = Path(__file__).resolve().parents[4] / "logs" / "court_blocked.txt"


_NOW_IP: str | None = None  # 12/20: 쓰지 않음(막힌 날은 주소와 상관없이 쉼) — 남은 참조 대비


def court_block_why() -> str:
    """오늘 감정평가서를 법원 때문에 멈추는 까닭(없으면 빈 글) — 「막힘」(이 PC 가 막힘)과 「쉼」(주소의 오늘 막힘 기록)을 가름."""
    if COURT_BLOCKED.exists() and date.fromtimestamp(COURT_BLOCKED.stat().st_mtime) == date.today():
        return "막힘: 오늘 법원이 이 PC 를 막음"
    if address_resting():
        return "쉼: 이 인터넷 주소에 오늘 막힘 기록이 있어 쉼(이 PC 에 남은 막힘은 없음)"
    return ""


def court_blocked_today() -> bool:
    """12/13: 법원이 오늘 이 PC 를 막았으면 감정평가서는 그날 멈춤(12/20: 인터넷을 바꿔도). 12/27: 이 주소가 오늘 막혔어도."""
    return bool(court_block_why())


def no_appraisal(page: Any, final: bool = False) -> bool:
    """법원 팝업에 「감정평가서가 존재하지 않습니다」 알림이 떴는지 — 캡차가 아니라 원본이 아직 없는 사건.
    11/29 19:50: 화면 글의 띄어쓰기가 보통 빈칸이 아니라(nbsp 등) 못 알아봤음 → 빈칸을 모두 빼고 견줌 · 숨은 글(textContent)도."""
    js = "(() => { const b = document.body; return b ? (b.innerText || '') + ' ' + (b.textContent || '') : ''; })()"
    for f in page.frames:
        try:
            txt = "".join(str(f.evaluate(js) or "").split())
        except Exception:  # noqa: BLE001
            continue
        if "감정평가서가존재하지않습니다" in txt:
            return True
    # 11/29 20:50 시험: 「없음」 때는 팝업의 사건번호 · 명령회차가 비고 KAPA 열람 틀이 아예 안 열림(캡차는 KAPA 틀 안에 뜸)
    #   → KAPA 틀이 없으면 캡차가 아님. 같은 사건이 나중엔 열리기도 함(평택 2026타경189) — 사흘 뒤 다시 물음
    #   (기다리는 중에는 KAPA 틀이 아직 안 열렸을 수 있어 다 기다린 뒤에만 — final)
    if final and not any("kapanet" in f.url for f in page.frames):
        # 12/3: 2번 PC 크롬이 하얗게 빈 채로 「없음」을 7건 연달아 냈음(화면이 죽어 팝업도 KAPA 틀도 없었던 것) —
        #   법원 화면 글이 거의 없으면 「없음」이 아니라 화면 고장 → 오류로 올려 그 사건은 1시간 뒤 다시 · 법원 화면 다시 엶
        try:
            body = str(
                page.main_frame.evaluate("document.body ? document.body.innerText : ''") or ""
            )
        except Exception:  # noqa: BLE001
            body = ""
        if len(body.strip()) < 30:
            raise RuntimeError("법원 화면이 하얗게 비었음")
        if blocked_now(page):  # 12/13: 막힘 화면을 「없음」으로 18건 적었음
            raise KapaBlocked("법원이 막음 — 화면", False)
        return True
    return False


def open_and_catch(
    page: Any, info: dict[str, Any], n: int, probe: list[str] | None, assist: bool = False
) -> str | None:
    """법원 화면에서 감정평가서 팝업을 띄우고, 브라우저가 여는 KAPA PDF 주소를 잡아 돌려줌(못 잡으면 None)."""
    seen: list[str] = []
    kapa: list[str] = []  # 시험 기록용 — KAPA 쪽으로 간 요청 전부

    def on_request(req: Any) -> None:
        u = req.url
        if "kapanet" in u:
            kapa.append(f"{req.resource_type} {u[:160]}")
            if u.lower().split("?")[0].endswith(".pdf"):
                seen.append(u)

    def on_response(res: Any) -> None:
        # 11/7: 열람 주소(/view/…)가 PDF 를 바로 돌려줄 수도 있음 — 이름이 .pdf 가 아니어도 내용 종류로 잡음
        if "kapanet" not in res.url:
            return
        ctype = str(res.headers.get("content-type") or "")
        kapa.append(f"  ← {res.status} {ctype[:40]} {res.url[:120]}")
        disp = str(res.headers.get("content-disposition") or "").lower()
        # 12/2: 캡차를 푼 뒤 PDF 가 「내려받기」(octet-stream · attachment)로 오면 못 알아보고 계속 기다렸음 → 그것도 PDF 후보(받을 때 %PDF 로 확인)
        if "pdf" in ctype.lower() or "octet-stream" in ctype.lower() or "attachment" in disp:
            OPENED[res.url] = res  # 12/1: 브라우저가 이미 받은 PDF — 다시 받지 않고 이것을 씀
            if res.url not in seen:
                seen.append(res.url)

    def on_download(d: Any) -> None:  # 12/2: 브라우저가 파일로 내려받으려 한 것도 잡음
        if d.url not in seen:
            seen.append(d.url)

    def on_console(msg: Any) -> None:
        kapa.append(f"  console {msg.type}: {str(msg.text)[:160]}")

    if court_blocked_today():
        raise KapaBlocked(court_block_why(), False)
    pid = f"aucsAeeWevl{n}"
    none = False
    alerts: list[
        str
    ] = []  # 12/5: 막힘 글이 알림 창(alert)으로만 올 때 — 화면 글에 없어 못 알아봤음

    def on_dialog(d: Any) -> None:
        alerts.append(str(d.message))
        try:
            d.dismiss()
        except Exception:  # noqa: BLE001
            pass

    page.on("dialog", on_dialog)
    page.context.on("request", on_request)
    page.context.on("response", on_response)
    for pg in page.context.pages:
        pg.on("download", on_download)
    if probe is not None:
        page.on("console", on_console)
    try:
        # 사람이 하듯 물건상세를 먼저 연 뒤 단추를 누름(11/4 — 대표님 화면은 물건상세에서 눌렀을 때 원본이 떴음)
        seq = int(info.get("dspslGdsSeq") or 1)
        det = page.evaluate(JS_POST, ["/pgj/pgj15B/selectAuctnCsSrchRslt.on", {"dma_srchGdsDtlSrch": {
            "csNo": info["csNo"], "cortOfcCd": info["cortOfcCd"], "dspslGdsSeq": seq,
            "pgmId": "PGJ15BM01", "srchInfo": {}}}])  # fmt: skip
        if probe is not None:
            probe.append(f"물건상세 {det.get('status')} ok={det.get('ok')}")
        # 12/5: 2번 PC 「해당 IP는 보안접속으로 차단」 — 법원이 물건상세부터 막았는데 팝업만 보고 「없음」으로 9건 적었음
        #   → 법원 답에 막힘 글이 있으면 팝업을 열지 않고 바로 막힘(그날 멈춤)
        dmsg = str(det.get("msg") or "")
        # 12/13: 막힘 답이 {"status":200, "message":"해당 IP는 … 차단"} 으로 와 ok 로 보였음 — 글만 봄
        if any(m in dmsg for m in MSG_MARKS):
            raise KapaBlocked(f"법원이 막음 — {dmsg[:80]}", HARD_MARK in dmsg)
        name = page.evaluate(JS_OPEN, [pid, info["cortOfcCd"], info["csNo"], ""])
        if probe is not None:
            probe.append(f"팝업 열음 {info['cortOfcCd']} {info['csNo']} ({name})")
        for k in range(WAIT_SEC * 2):
            if seen:
                break
            if k % 4 == 3 and no_appraisal(page):
                none = True
                break
            if (k % 4 == 1 and blocked_now(page)) or any(m in a for a in alerts for m in MSG_MARKS):
                break
            page.wait_for_timeout(500)
        if not seen and not none and not any(m in a for a in alerts for m in MSG_MARKS):
            none = no_appraisal(page, final=True)
        if assist and not seen and not none and not any(m in a for a in alerts for m in MSG_MARKS):
            none = assist_wait(page, seen, n)
    finally:
        try:
            page.remove_listener("dialog", on_dialog)
        except Exception:  # noqa: BLE001
            pass
        page.context.remove_listener("request", on_request)
        page.context.remove_listener("response", on_response)
        for pg in page.context.pages:
            try:
                pg.remove_listener("download", on_download)
            except Exception:  # noqa: BLE001
                pass
        if probe is not None:
            page.remove_listener("console", on_console)
        # 11/29: 법원 「없음」 알림이 어느 틀 · 어떤 글로 오는지(시험) — 틀마다 주소와 화면 글 앞부분
        if probe is not None:
            probe.append(
                f"없음 알아봄: {no_appraisal(page, final=True)} · 창 {len(page.context.pages)}개"
            )
            for pg in page.context.pages:
                for f in pg.frames:
                    try:
                        txt = str(f.evaluate("document.body ? document.body.innerText : ''") or "")
                    except Exception as e:  # noqa: BLE001
                        txt = f"(못 읽음 {type(e).__name__})"
                    probe.append(f"틀 {pg.url[:60]} | {f.url[:100]}\n  {txt[:400]!r}")
        # 열람 화면이 무엇을 그렸는지 — 막힘 화면이면 멈춤, 시험이면 앞부분 HTML 을 적음
        blocked = hard = False
        for f in page.frames:
            if "kapanet" in f.url or not seen:
                try:
                    html = f.content()
                except Exception as e:  # noqa: BLE001
                    html = f"(못 읽음 {type(e).__name__})"
                blocked = blocked or any(m in html for m in BLOCK_MARKS)
                hard = hard or HARD_MARK in html
                if probe is not None:
                    probe.append(f"KAPA 틀 {f.url[:160]}\n{html[:2500]}")
        if any(m in a for a in alerts for m in MSG_MARKS):
            blocked, hard = True, hard or any(HARD_MARK in a for a in alerts)
        try:
            page.evaluate(JS_CLOSE, pid)
            page.evaluate(JS_CLOSE, "aeeWevlPopUp")
        except Exception:  # noqa: BLE001
            pass
    if probe is not None:
        probe.append(f"잡은 PDF 주소: {seen[:3]}")
        probe.append("KAPA 쪽 요청:\n  " + "\n  ".join(kapa[:20]))
    if blocked and not seen:
        raise KapaBlocked(
            "KAPA 가 막음 — 「Too Many Requests」(3단계)"
            if hard
            else "KAPA 가 막음 — 「비정상적인 접근」 · 「보안정책」(2단계)",
            hard,
        )
    if not seen and none:
        if probe is not None:
            probe.append("법원: 감정평가서가 존재하지 않습니다")
        return NO_APPRAISAL
    return seen[0] if seen else None


def open_court(page: Any) -> None:
    """법원 화면 열기 — 11/29 2번 PC(휴대폰 핫스팟)에서 「모든 요청이 멈출 때까지(networkidle)」 60초를 넘겨 창이 바로 끝났음.
    → 화면 글이 다 오면(domcontentloaded) 넘어가고 5초 더 기다림 · 세 번까지 다시."""
    for n in range(1, 4):
        try:
            page.goto(COURT_PAGE, wait_until="domcontentloaded", timeout=90000)
            page.wait_for_timeout(5000)
            return
        except Exception as e:  # noqa: BLE001
            if n == 3:
                raise
            print(f"   법원 화면이 늦게 열림({type(e).__name__}) — 20초 뒤 다시({n}/3)", flush=True)
            page.wait_for_timeout(20000)


OPENED: dict[str, Any] = {}  # 브라우저가 연 PDF 응답(주소 → 응답)
DOWN = [0]  # 12/24: 이 창이 받은 바이트 합(브라우저 응답 크기) — 사건마다 앞뒤 차이로 셈


def count_down(req: Any) -> None:
    """응답이 끝난 요청의 크기(머리말 + 내용)를 더함 — PC 보관 화면 파일처럼 인터넷을 안 탄 것은 0."""
    try:
        s = req.sizes()
        DOWN[0] += int(s.get("responseBodySize") or 0) + int(s.get("responseHeadersSize") or 0)
    except Exception:  # noqa: BLE001
        pass


def mb(n: float) -> str:
    return f"{n / 1048576:.1f}MB"


def add_data(budget: dict[str, Any], down: float = 0, up: float = 0) -> None:
    """오늘 장부에 받은 · 올린 MB 를 더함(kapa_budget.json data_down_mb · data_up_mb)."""
    budget["data_down_mb"] = round(float(budget.get("data_down_mb") or 0) + down / 1048576, 2)
    budget["data_up_mb"] = round(float(budget.get("data_up_mb") or 0) + up / 1048576, 2)


def deliver(conn: psycopg.Connection, case_id: str, data: dict[str, Any], pdf: bytes) -> int:
    """원본을 손님이 열게 올림 — 핫스팟이면 큐에 두고(올린 바이트 0), 아니면 바로 올림. 올린 바이트를 돌려줌(미룸은 -1)."""
    if kapa_queue.is_hotspot():
        kapa_queue.put(case_id, data, pdf)
        return -1
    return len(pdf) if upload(conn, case_id, data, pdf) else 0


def download(page: Any, url: str, probe: list[str] | None) -> bytes | None:
    """잡은 PDF 를 가져옴 — 12/1: 브라우저가 이미 받은 것이 있으면 그대로 씀(같은 PDF 를 두 번 받아 휴대폰 데이터가 두 배였음),
    없거나 비었으면 같은 브라우저 세션으로 한 번 받음."""
    res = OPENED.pop(url, None)
    OPENED.clear()
    if res is not None:
        try:
            b0 = res.body()
            if b0[:4] == b"%PDF":
                if probe is not None:
                    probe.append(f"브라우저가 받은 것 씀 {len(b0)}B")
                return bytes(b0)
        except Exception:  # noqa: BLE001 — 못 읽으면 아래에서 한 번 받음
            pass
    r = page.context.request.get(
        url, timeout=90000
    )  # 11/30: 3분 → 90초(답 없는 PDF 에 오래 매이지 않게)
    b = r.body()
    DOWN[0] += len(b)  # 브라우저 응답 이벤트에 안 잡히는 길
    if probe is not None:
        probe.append(f"받기 {r.status} {r.headers.get('content-type')} {len(b)}B")
    return bytes(b) if b[:4] == b"%PDF" else None


def clean_text(v: Any) -> Any:
    """12/4: PDF 에서 읽은 글에 깨진 글자(외짝 surrogate)가 섞여 저장(checksum · DB)하다 창이 끝났음 → 못 쓰는 글자는 빼고 저장."""
    if isinstance(v, str):
        return v.encode("utf-8", "replace").decode("utf-8").replace("?\ufffd", "?")
    if isinstance(v, dict):
        return {k: clean_text(x) for k, x in v.items()}
    if isinstance(v, list | tuple):
        return [clean_text(x) for x in v]
    return v


def log_assist(on: bool, line: str) -> None:
    """--assist 시험 기록 한 줄(logs/kapa_assist.log) — 캡차 한 번 풀 때마다 몇 건 되는지."""
    if not on:
        return
    with ASSIST_LOG.open("a", encoding="utf-8", errors="replace") as f:
        f.write(f"{time.strftime('%m-%d %H:%M:%S')} {line}\n")


_budget: dict[str, Any] | None = (
    None  # 12/13: 하루 고르게 받을 때 남은 건수를 보는 장부(main 이 채움)
)


LOCK_FRESH_SEC = 1800


def window_alive() -> bool:
    """12/19: 이 PC 에 다른 감정평가서 창이 받는 중인지 — 잠금(kapa_assist.lock)이 30분 안에 새로 적혔고 내 것이 아님."""
    try:
        return (time.time() - ASSIST_LOCK.stat().st_mtime < LOCK_FRESH_SEC
                and ASSIST_LOCK.read_text(encoding="utf-8").strip() != str(os.getpid()))  # fmt: skip
    except OSError:
        return False


def touch_lock() -> None:
    """내 창의 「받는 중」 표시를 새로(내 것일 때만 — 남의 표시는 건드리지 않음)."""
    try:
        if ASSIST_LOCK.read_text(encoding="utf-8").strip() == str(os.getpid()):
            ASSIST_LOCK.write_text(str(os.getpid()), encoding="utf-8")
    except OSError:
        pass


def pause(hourly: bool, polite: Polite) -> None:
    """사건 사이 30초~1분(12/21, 전에는 1~2분), 이번 시간 HOUR_MAX 건을 받았으면 다음 시간까지.
    다음 차례 전(AUCS_DEADLINE)까지만 기다림 — 그다음은 다음 차례 창이 이어 받음."""
    if _budget is None and not hourly:
        polite.between_cases()
        return
    gap = random.uniform(CASE_GAP_MIN, CASE_GAP_MAX) * _slow
    hk = datetime.now().strftime("%Y-%m-%d %H")
    if _budget is not None and int(dict(_budget.get("hour_n") or {}).get(hk, 0)) >= HOUR_MAX:
        nxt = datetime.now().replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
        gap = max(gap, (nxt - datetime.now()).total_seconds() + random.uniform(5, 60))
    dl = os.environ.get("AUCS_DEADLINE")
    if dl:
        gap = min(gap, max(1.0, float(dl) - time.time()))
    # 12/19: 오래 기다려도(다음 시간까지 등) 「받는 중」 표시를 1분마다 새로 — 30분 넘게 묵으면 다른 창이 떠 겹쳤음
    t_end = time.time() + gap
    while time.time() < t_end:
        touch_lock()
        time.sleep(min(60.0, max(0.0, t_end - time.time())))


def no_quick_edit() -> None:
    """12/2: 윈도 파워쉘 창을 마우스로 누르면(빠른 편집 · 글 고르기) 프로그램이 글을 쓰다 멈춰 섬 — 캡차를 풀어도 안 넘어갔고
    Ctrl+C(고르기 풀림)를 누르니 넘어감. 이 창에서는 빠른 편집을 끔."""
    if os.name != "nt":
        return
    try:
        import ctypes

        k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        h = k32.GetStdHandle(-10)  # 입력
        mode = ctypes.c_uint32()
        if k32.GetConsoleMode(h, ctypes.byref(mode)):
            k32.SetConsoleMode(h, (mode.value & ~0x0040) | 0x0080)  # 빠른 편집 끔 · 확장 플래그
    except Exception:  # noqa: BLE001
        pass


def main() -> None:
    no_quick_edit()
    # 12/4: 윈도 오류 글(한글)이 깨진 글자로 섞여 와 화면에 찍다가 「utf-8 can't encode … surrogates」로 창이 통째로 끝났음 → 못 찍는 글자는 ? 로
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")  # type: ignore[union-attr]
        except Exception:  # noqa: BLE001
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--show", action="store_true", help="창을 화면 안에 띄움")
    ap.add_argument("--headless", action="store_true", help="예전처럼 창 없는 크롬(견줘 보기용)")
    ap.add_argument("--case", nargs=2, metavar=("법원코드", "사건번호"), help="이 사건만(시험용)")
    ap.add_argument(
        "--hourly", action="store_true", help="법원 매시 차례가 뒤에서 띄움(하루 한도 · 사람 속도)"
    )
    ap.add_argument(
        "--assist", action="store_true", help="창을 띄우고 캡차는 대표님이 풀면 이어 받음(시험)"
    )
    ap.add_argument("--ntfy-test", action="store_true", help="휴대폰 알림 시험 한 통(11/29)")
    a = ap.parse_args()
    if a.ntfy_test:
        ok = notify_phone(
            f"{pc_name()} 시험 알림",
            f"{time.strftime('%H:%M')} · 옥스 감정평가서 캡차 알림 시험이에요",
        )
        print("보냄" if ok else "못 보냄 — logs/ntfy.log 를 보세요")
        raise SystemExit(0 if ok else 1)
    from playwright.sync_api import sync_playwright

    today = date.today()
    other_window = window_alive

    by_hourly = bool(
        os.environ.get("AUCS_DEADLINE")
    )  # 매시 차례가 띄운 것(대표님이 파워쉘에서 띄운 창에는 없음)
    if (a.hourly or by_hourly) and other_window():
        # 11/30 대표님: 파워쉘 · 법원 화면을 보며 캡차를 바로 풀도록 손으로 띄운 창이 돌면 매시 차례는 띄우지 않음(두 창 겹침 막기)
        print("대표님이 띄운 감정평가서 창이 받는 중 — 이번 차례는 쉼")
        return
    if a.assist and not by_hourly and other_window():
        print(
            "매시 차례 창이 받는 중 — 그 창이 끝나면 이 창이 이어 받아요(그동안 법원 화면은 그 창에서)",
            flush=True,
        )
        while other_window():
            time.sleep(30)
    if a.assist:
        a.show, a.hourly = True, True  # 창을 보이게 · 사람 속도 · 하루 한도는 매시와 같이 셈
    if night_rest() and not (a.case or a.probe):
        print(f"1번 PC 는 {NIGHT_REST[0]:02d}~{NIGHT_REST[1]:02d}시 감정평가서를 쉼 — 아침에 다시")
        log_assist(a.assist, f"밤 쉼({NIGHT_REST[0]:02d}~{NIGHT_REST[1]:02d}시) — 시작 안 함")
        return
    # 12/19: 창을 띄우자마자 「받는 중」 표시(잠금)를 함 — 아침 묶음을 기다리는 동안 표시가 없어 1번에 창 두 개가 떠 같은 사건을 겹쳐 받았음
    if a.assist:
        ASSIST_LOCK.parent.mkdir(exist_ok=True)
        ASSIST_LOCK.write_text(str(os.getpid()), encoding="utf-8")
    # 12/19 대표님 「1번 감평서 바로」: 아침 묶음을 기다리지 않음 — 감정평가서는 30초~1분에 1건 · 시간 40건이라 법원에 몰리지 않음
    #   (12/13 에는 1번 PC 가 아침 묶음이 끝날 때까지 기다렸다 시작했음)
    # 12/11 대표님: 감정평가서는 아침 7:10부터(두 PC 모두) — 7시 차례와 같이 · 손으로 일찍 띄운 창은 7:10까지 기다렸다 시작
    start_at = datetime.now().replace(
        hour=KAPA_START[0], minute=KAPA_START[1], second=0, microsecond=0
    )
    if datetime.now() < start_at and not (a.case or a.probe):
        if datetime.now().hour < KAPA_START[0] and not (a.assist and not by_hourly):
            print(f"감정평가서는 {KAPA_START[0]:02d}:{KAPA_START[1]:02d}부터 — 이번 차례는 쉼")
            return
        print(
            f"감정평가서는 {KAPA_START[0]:02d}:{KAPA_START[1]:02d}부터 — 그때까지 기다렸다 시작(창을 그대로 두세요)",
            flush=True,
        )
        while datetime.now() < start_at:
            if a.assist:
                ASSIST_LOCK.write_text(str(os.getpid()), encoding="utf-8")
            time.sleep(30)
        today = date.today()
    if BLOCKED.exists() and not (
        a.probe or a.case
    ):  # 시험 한 건(--probe --case)은 막힌 날에도 — 언제 풀리는지 재려고(11/30)
        if date.fromtimestamp(BLOCKED.stat().st_mtime) == today:
            print(f"KAPA 가 오늘 자동 조회를 막아 쉼 — 내일 다시({BLOCKED})")
            return
        BLOCKED.unlink(missing_ok=True)  # 지난날 막힘 — 오늘은 다시(11/29 대표님)
    if court_blocked_today() and not (a.probe or a.case):
        print(f"{court_block_why()} — 감정평가서는 내일 다시")
        log_assist(a.assist, f"{court_block_why()} — 시작 안 함")
        return
    budget = load_budget(today)
    until = max(float(budget.get("rest_until") or 0), float(budget.get("break_until") or 0))
    if until > time.time() and not (a.probe or a.case):
        why = (
            "막힘 뒤 쉬는 중"
            if float(budget.get("rest_until") or 0) > time.time()
            else "3시간 받아 1시간 쉬는 중"
        )
        at = time.strftime("%H:%M", time.localtime(until))
        if not (a.assist and not by_hourly):
            print(f"KAPA {why} — {at}에 다시")
            log_assist(a.assist, f"{why} — 시작 안 함")
            return
        # 대표님이 띄운 창은 닫지 않고 기다렸다가 이어 받음
        print(f"KAPA {why} — {at}에 이 창이 이어 받아요(창을 그대로 두세요)", flush=True)
        while time.time() < until:
            ASSIST_LOCK.write_text(str(os.getpid()), encoding="utf-8")
            time.sleep(60)
        budget = load_budget(date.today())
    global _slow, _budget
    _slow = SLOW_AFTER_BLOCK if budget.get("blocked") else 1.0
    if not (a.probe or a.case):
        _budget = budget
    left = max(0, int(budget["cap"]) - int(budget["count"]))
    wl = week_left(budget, today)
    if wl < left and not (a.probe or a.case):
        left = wl
        if left == 0:  # 최근 3일 합계가 찼음 — 매시 차례도 다른 서류로 넘어가게 「오늘 쉼」을 적음
            rest_today(budget, "3일 400")
            print(f"KAPA 최근 {SUM_DAYS}일 {SUM_MAX}건을 다 받음 — 오늘은 쉬고 내일 다시")
            log_assist(a.assist, f"최근 {SUM_DAYS}일 {SUM_MAX}건 — 오늘 쉼")
            return
    if budget.get("rest_reason") and not (a.probe or a.case):
        print(f"KAPA 오늘 쉼({budget['rest_reason']}) — 내일 다시")
        return
    if a.hourly and left == 0:
        print(f"KAPA 오늘 한도 {budget['cap']}건을 다 씀 — 내일 다시")
        return
    if (
        PAUSE.exists()
        and time.time() - PAUSE.stat().st_mtime < PAUSE_HOURS * 3600
        and not (
            a.probe or a.case or a.assist
        )  # 11/29: 창을 띄워 받을 때(--assist)는 대표님이 보고 있으므로 쉬지 않음
    ):
        print(f"KAPA 원본이 안 와서 쉬는 중 — {PAUSE} 를 지우면 다시")
        return
    misses = 0
    # 팝업이 법원에 요청 한 번 — 법원 하루 한도에는 셈. 매시 차례는 시간 몫 대신 KAPA 하루 한도 · 사람 속도로(11/29)
    polite = Polite(daily_limit=left if a.hourly else DAY_MAX, hourly=not (a.probe or a.hourly))
    with connect() as conn, run(conn, "kapa_pdf", "감정평가서 원본") as job:
        part = (
            kapa_part()[0]
            if a.hourly
            or a.assist  # 11/29: 2번 PC 도 창을 띄워(--assist) 받음 — 두 PC 가 같은 사건을 받지 않게
            else None
        )
        if part is not None and other_blocked_today(conn):
            part = None  # 12/1: 다른 PC 가 오늘 3단계로 멈춤 — 밀린 것부터 그 몫까지 받음
            print("다른 PC 가 오늘 막혀 그 몫까지 받아요(밀린 것부터)")
        tries = got = since_captcha = caps = 0
        probe_res = ""
        t0 = time.time()
        missed = load_missed(today)
        want = 1 if a.probe else (left if a.hourly else DAY_MAX)
        cand = [
            t
            for t in targets(conn, today, want + len(missed), part)
            if miss_due(missed.get(t[0]), t[2], datetime.now())
        ]
        # 12/2 대표님: 아침에 「없음」 다시 묻기가 맨 앞에 몰려 새 감정평가서를 못 받음 → 처음 묻는 사건 먼저, 다시 묻는 사건은 뒤에
        todo = ([t for t in cand if t[0] not in missed] + [t for t in cand if t[0] in missed])[
            :want
        ]
        if a.case:
            todo = [
                t for t in targets(conn, date.today(), 100000) if t[0] == f"{a.case[0]}-{a.case[1]}"
            ]
        print(f"대상 {len(todo)}건")
        if not todo:
            if a.probe:
                print("   감정서 번호가 있는 진행 사건이 없어요 — court_docs 가 사건을 받으면 생김")
            return
        with sync_playwright() as p:
            browser = launch_chrome(p, headless=a.headless, offscreen=not a.show)
            # 12/15: 화면 크기를 고정하지 않음(기본 1280×720) — 창 크기와 달라 캡차 칸 · VERIFY 를 누르면 자리가 어긋났음
            ctx = browser.new_context(accept_downloads=True, no_viewport=True)
            # 12/1 대표님 「데이터 줄였다며」: 11/29 사진 · 글꼴 막기(lean_context)가 이 창에는 빠져 있었음 →
            #   법원 화면의 사진 · 글꼴 · 동영상은 막음. 캡차(KAPA · 구글)의 그림은 사람이 풀어야 하므로 막지 않음
            save_data(
                ctx, keep_images=("kapanet", "google", "gstatic", "recaptcha")
            )  # 화면 파일은 PC 보관분(12/1)
            ctx.on("requestfinished", count_down)
            down0 = DOWN[0]
            page = ctx.new_page()
            page.set_default_timeout(
                60000
            )  # 11/29: 화면 하나가 답이 없어도 1분이면 끊고 다음 사건으로(캡차 기다림은 따로)
            probe: list[str] | None = [] if a.probe else None
            try:
                open_court(page)
                for n, (case_id, info, sale) in enumerate(todo):
                    if night_rest() and not a.case:
                        print(
                            f"   1번 PC 밤 쉼({NIGHT_REST[0]:02d}~{NIGHT_REST[1]:02d}시) — 여기서 멈춤(받은 {got}건)"
                        )
                        log_assist(a.assist, f"끝 · 밤 쉼 · 모두 {got}건")
                        break
                    if not miss_due(missed.get(case_id), sale, datetime.now()):
                        continue  # 1시간 뒤 다시 묻으려고 뒤에 붙인 사건 — 아직 때가 안 됨
                    now = time.time()
                    if (
                        now - float(budget.get("work_last") or 0) > BREAK_SEC - 60
                    ):  # 쉼만큼 받지 않았으면 새로 셈
                        budget["work_since"] = now
                    budget["work_last"] = now
                    if now - float(budget["work_since"]) >= WORK_SEC:
                        budget["break_until"] = now + BREAK_SEC
                        budget["work_since"] = budget["break_until"]
                        save_budget(budget)
                        back = time.strftime("%H:%M", time.localtime(budget["break_until"]))
                        print(
                            f"   3시간 받음 — 1시간 쉬고 {back}에 이어 받음(받은 {got}건)",
                            flush=True,
                        )
                        log_assist(a.assist, f"3시간 받아 쉼 · 모두 {got}건 · {back}까지")
                        if not a.assist or by_hourly:
                            break
                        while time.time() < budget["break_until"] and not night_rest():
                            ASSIST_LOCK.write_text(str(os.getpid()), encoding="utf-8")
                            time.sleep(60)
                        if night_rest():
                            break
                        budget["work_since"] = budget["work_last"] = time.time()
                    if a.assist:
                        ASSIST_LOCK.write_text(str(os.getpid()), encoding="utf-8")
                    pc_status.report("받는 중", budget)
                    tries += 1
                    case_down0 = DOWN[0]
                    try:
                        res = polite.call(
                            lambda i=info, k=n: {  # type: ignore[misc]
                                "ok": True,
                                "url": open_and_catch(page, i, k, probe, a.assist),
                            },
                            f"{case_id} 감정평가서",
                        )
                    except (
                        Blocked
                    ) as e:  # 받는 중 막힘 — 다음 사건으로 넘어가 법원 화면을 다시 열지 않음
                        print(f"{e} — 감정평가서 멈춤")
                        break
                    except DailyLimitReached as e:
                        # 12/3: 창의 한도(창을 띄울 때 남은 수)와 장부(kapa_budget count)가 어긋나 창은 「한도」로 끝났는데
                        #   매시 차례가 감정평가서가 끝난 줄 모르고 다른 서류로 못 넘어갔음 → 하루 한도로 끝났을 때만 「오늘 쉼」(12/29)
                        # 12/4: 「이번 차례 시간 끝」(매시 차례 마감)까지 쉼으로 적어 아침 40건 만에 하루를 끝내 버렸음 → 하루 한도일 때만
                        if "하루 한도" in str(e) and not a.case and not a.probe:
                            rest_today(budget, "한도")
                            print("요청 한도(하루) — 오늘 감정평가서 끝, 다른 서류로")
                        else:
                            print(f"{e} — 다음 차례에 이어서")
                        break
                    except KapaBlocked as e:
                        if a.probe or a.case:  # 시험 한 건 — 장부는 건드리지 않고 결과만 적음
                            probe_res = (
                                "3단계(Too Many Requests)"
                                if e.hard
                                else "2단계(비정상적인 접근 · 보안정책)"
                            )
                            if e.hard:
                                mark_hard_block(conn)
                            mark_address_block(f"감정평가서 시험 중 막힘 — {probe_res}")
                            print(f"   시험: {probe_res}")
                            break
                        # 12/14: 막힐 때마다 원인 기록(직전 10분 법원 요청 · 함께 돈 작업 · 막힌 글)
                        record_block(
                            "court",
                            f"감정평가서 막힘({'3단계' if e.hard else '2단계'})",
                            case_id,
                            None,
                            str(e),
                            {
                                "kind": "감정평가서",
                                "kapa_today": budget.get("count"),
                                "kapa_cap": budget.get("cap"),
                            },
                        )
                        first = not budget.get("blocked")
                        if first:  # 한도 줄이기 · 무사한 날 다시 세기는 하루 한 번
                            budget.update(
                                blocked=True, ok_days=0, cap=step_down(int(budget["cap"]))
                            )
                        # 12/3: 2단계도 그날은 쉼 · 12/27: 이 주소는 서류 · 목록까지 그날 끝(2시간 뒤 다시 묻는 길 없앰)
                        mark_address_block(f"감정평가서 막힘({'3단계' if e.hard else '2단계'})")
                        mark_hard_block(conn)  # 다른 PC 가 그날 이 몫까지
                        budget["rest_reason"] = "막힘"
                        BLOCKED.parent.mkdir(exist_ok=True)
                        BLOCKED.write_text(
                            f"{today} {case_id} {e} (그날 {budget['count']}번째 · {'3단계' if e.hard else '2단계'})\n",
                            encoding="utf-8",
                        )
                        budget.pop("rest_until", None)
                        save_budget(budget)
                        print(f"   {e} — {'3단계라' if e.hard else '2단계라'} 오늘은 멈춤")
                        log_assist(
                            a.assist,
                            f"끝 · {'3단계 막힘' if e.hard else '2단계 막힘'} · 모두 {got}건 · 오늘은 멈춤",
                        )
                        notify_phone(
                            f"{pc_name()} 감정평가서 오늘 멈춤",
                            f"{time.strftime('%H:%M')} · {'Too Many Requests' if e.hard else '비정상적인 접근'} — 오늘은 멈춤(받은 {got}건)",
                        )
                        break
                    except Exception as e:  # noqa: BLE001
                        # 11/29 대표님: 한 사건에서 멈추지 않게 — 화면이 답이 없으면(아래 60초 기본 시간) 이 사건은 1시간 뒤 다시 · 법원 화면 다시
                        if "closed" in str(e).lower():  # 창을 닫음 — 끝
                            raise
                        why = " ".join(str(e).split())[:80]
                        print(
                            f"   {case_id} 시간 넘김 · 건너뜀({type(e).__name__}: {why})",
                            flush=True,
                        )
                        log_assist(a.assist, f"{case_id} 시간 넘김 · 건너뜀 — {type(e).__name__}")
                        if mark_miss(conn, missed, case_id, "slow") == 1:
                            todo.append((case_id, info, sale))  # 1시간 뒤 이 창에서 다시
                        try:
                            open_court(page)
                        except Exception:  # noqa: BLE001
                            raise e from None
                        continue
                    hk = datetime.now().strftime("%Y-%m-%d %H")  # 12/14: 시간당 건수(HOUR_MAX)
                    budget["hour_n"] = {hk: int(dict(budget.get("hour_n") or {}).get(hk, 0)) + 1}
                    save_budget(budget)
                    if res.get("url") == NO_APPRAISAL and got > 0:
                        # 11/29 대표님: 40~50건째쯤 「없음」이 뜨는 것이 실은 막힘(캡차 비슷)일 수 있음 → 30초 뒤 한 번 더 물어
                        #   받히면 「가짜 없음」으로 적음(kapa_assist.log) — 몇 건째에 생기는지 세려고
                        page.wait_for_timeout(30000)
                        try:
                            again = polite.call(
                                lambda i=info, k=n: {  # type: ignore[misc]
                                    "ok": True,
                                    "url": open_and_catch(page, i, k + 10000, probe, False),
                                },
                                f"{case_id} 감정평가서 다시",
                            )
                        except DailyLimitReached as e3:
                            if "하루 한도" in str(e3):
                                rest_today(budget, "한도")
                            print(f"{e3} — 여기서 멈춤")
                            break
                        except KapaBlocked as e2:  # 다시 묻다 막힘 — 그날 멈춤(12/3 규칙)
                            if not budget.get("blocked"):
                                budget.update(
                                    blocked=True, ok_days=0, cap=step_down(int(budget["cap"]))
                                )
                            mark_address_block("감정평가서 막힘(다시 묻다)")
                            mark_hard_block(conn)
                            budget["rest_reason"] = "막힘"
                            BLOCKED.parent.mkdir(exist_ok=True)
                            BLOCKED.write_text(
                                f"{today} {case_id} {e2} (다시 묻다 막힘)\n", encoding="utf-8"
                            )
                            save_budget(budget)
                            print(f"   {e2} — 오늘은 멈춤, 내일 다시")
                            log_assist(
                                a.assist, f"끝 · 막힘(다시 묻다) · 모두 {got}건 · 오늘은 멈춤"
                            )
                            notify_phone(
                                f"{pc_name()} 감정평가서 오늘 멈춤",
                                f"{time.strftime('%H:%M')} · 막힘 — 오늘은 멈춤(받은 {got}건), 내일 다시",
                            )
                            break
                        except Exception as e2:  # noqa: BLE001 — 12/3: 다시 묻다 「Failed to fetch」(인터넷 끊김)로 창이 끝났음 → 「없음」대로 두고 계속
                            if "closed" in str(e2).lower():
                                raise
                            print(
                                f"   {case_id} 다시 묻기 실패({type(e2).__name__}) — 「없음」으로 두고 다음",
                                flush=True,
                            )
                            again = {"url": NO_APPRAISAL}
                        fake = bool(again.get("url")) and again.get("url") != NO_APPRAISAL
                        log_assist(
                            True,
                            f"{case_id} 「없음」 → 30초 뒤 다시 물음: {'받힘(가짜 없음)' if fake else '그래도 없음'} · {got}건째 뒤",
                        )
                        if fake:
                            res = again
                    no_file = res.get("url") == NO_APPRAISAL  # 법원에 원본이 없음 — 캡차 아님
                    try:
                        pdf = (
                            download(page, res["url"], probe)
                            if res.get("url") and not no_file
                            else None
                        )
                    except Exception as e:  # noqa: BLE001
                        # 11/30 00:33 2번 PC: PDF 받기가 3분 넘게 답이 없어 창이 통째로 끝났음(85건째) → 이 사건만 1시간 뒤 다시
                        if "closed" in str(e).lower():
                            raise
                        print(
                            f"   {case_id} 원본 받기 시간 넘김 · 건너뜀({type(e).__name__})",
                            flush=True,
                        )
                        log_assist(a.assist, f"{case_id} 원본 받기 시간 넘김 · 건너뜀")
                        if mark_miss(conn, missed, case_id, "slow") == 1:
                            todo.append((case_id, info, sale))  # 1시간 뒤 이 창에서 다시
                        pause(a.hourly, polite)
                        continue
                    if len(CAPTCHAS) > caps:  # --assist: 캡차를 풀고 이어 받음
                        log_assist(True, f"캡차 · 그 전 {since_captcha}건(누적 {got}건)")
                        caps, since_captcha = len(CAPTCHAS), 0
                    if (
                        not pdf
                        and not no_file
                        and a.hourly
                        and not a.case
                        and (a.assist or tries > 1)
                    ):
                        # 첫 건이 아니면 원본이 없는 게 아니라 캡차(11/29) — 사건은 건너뛰지 않고 이 차례만 끝냄
                        why = "캡차를 10분 안에 못 풀어" if a.assist else "캡차로 보여"
                        # 11/29 대표님 「캡차에 걸렸는지 어떻게 알고 창을 띄우냐」 — 매시 차례가 캡차에 걸리면 한 시간에 한 번 알림
                        hour = time.strftime("%Y-%m-%d %H")
                        try:
                            last = NTFY_HOURLY.read_text(encoding="utf-8").strip()
                        except OSError:
                            last = ""
                        if not a.assist and last != hour:
                            NTFY_HOURLY.write_text(hour, encoding="utf-8")
                            notify_phone(
                                f"{pc_name()} 감정평가서 캡차",
                                f"{time.strftime('%H:%M')} · 매시 받기가 캡차에서 멈춤(이번 시간 {got}건) — 창을 띄워 풀면 이어서 받아요",
                            )
                        print(f"   {case_id} 원본 못 받음 — {why} 이번 차례 끝(받은 {got}건)")
                        log_assist(
                            a.assist,
                            f"끝 · {why} · 모두 {got}건 · 마지막 캡차 뒤 {since_captcha}건",
                        )
                        break
                    if not pdf:
                        probe_res = (
                            "법원 없음(막힘 아님)" if no_file else "원본 못 받음(캡차일 수 있음)"
                        )
                        print(
                            f"   {case_id} {'법원에 감정평가서 없음' if no_file else '원본 못 받음'} — 나중에 다시"
                        )
                        log_assist(
                            a.assist,
                            f"{case_id} {'법원에 감정평가서 없음' if no_file else '원본 못 받음'} — 건너뜀",
                        )
                        # 11/29: 법원이 「없다」고 한 사건은 KAPA 쪽 문제가 아니므로 연달아 못 받음에 세지 않음
                        misses += 0 if no_file else 1
                        if (
                            mark_miss(conn, missed, case_id, "none" if no_file else "slow") == 1
                            and not no_file
                        ):
                            todo.append((case_id, info, sale))
                        if (
                            misses >= MISS_STOP and not a.case
                        ):  # 연달아 안 오면 KAPA 쪽 문제 — 한 시간 쉼
                            PAUSE.write_text(
                                f"{date.today()} 연달아 {misses}건 못 받음\n", encoding="utf-8"
                            )
                            print(
                                f"   연달아 {misses}건 못 받음 — {PAUSE_HOURS}시간 쉼({PAUSE} 를 지우면 다시)"
                            )
                            break
                        pause(a.hourly, polite)
                        continue
                    misses = 0
                    data = clean_text({"no": info["aeeWevlNo"], **read_pdf(pdf)})
                    conn.execute(
                        "insert into raw.court_doc_raw (case_id, doc_kind, payload, checksum) values (%s,'appraisal_pdf',%s,%s) on conflict do nothing",
                        (case_id, Jsonb(data), checksum(data)),
                    )
                    conn.commit()
                    up = deliver(
                        conn, case_id, data, pdf
                    )  # 손님이 원본을 열게(11/29) — 12/24 핫스팟이면 큐에 두고 미룸
                    add_data(budget, 0, max(up, 0))
                    job.count += 1
                    got += 1
                    budget["count"] = (
                        int(budget["count"]) + 1
                    )  # 실제 받은 것만(12/29) — 「없음」 · 캡차 못 풂은 세지 않음
                    save_budget(budget)
                    probe_res = "받음(풀림)"
                    if budget.get("rest_until"):  # 막힘 뒤 시험 한 건이 받힘 — 느리게 이어 받음
                        budget.pop("rest_until", None)
                        budget["resumed"] = True
                        save_budget(budget)
                        _slow = SLOW_AFTER_BLOCK
                        print("   막힘이 풀림 — 사건 사이를 1.5배로 늘려 이어 받음")
                        log_assist(a.assist, "막힘 풀림 · 느리게 이어 받음")
                    since_captcha += 1
                    print(f"   {case_id} {data['firm'] or '회사 이름 못 찾음'} · {data['pages']}쪽")
                    log_assist(
                        a.assist,
                        f"{case_id} 받음 · 누적 {got}건 · {(time.time() - t0) / 60:.0f}분"
                        f" · ↓ {mb(DOWN[0] - case_down0)} · ↑ {'미룸' if up < 0 else mb(up)}",
                    )
                    pause(a.hourly, polite)
            finally:
                if (a.probe or a.case) and probe_res:
                    rec = {"res": probe_res, "pc": pc_tag(),
                           "at": datetime.now().isoformat(timespec="seconds")}  # fmt: skip
                    try:
                        conn.execute(
                            "insert into raw.court_doc_raw (case_id, doc_kind, payload, checksum) values (%s,'kapa_probe',%s,%s) on conflict do nothing",
                            (todo[0][0] if todo else "-", Jsonb(rec), checksum(rec)),
                        )
                        conn.commit()
                    except Exception:  # noqa: BLE001
                        conn.rollback()
                if a.assist:
                    ASSIST_LOCK.unlink(missing_ok=True)
                pc_status.report(budget=budget)  # 창이 닫힐 때
                if probe is not None:
                    PROBE_LOG.parent.mkdir(exist_ok=True)
                    PROBE_LOG.write_text("\n".join(probe), encoding="utf-8")
                    print(f"적어 둠: {PROBE_LOG}")
                if not (
                    a.probe or a.case
                ):  # 12/24: 이 창이 받은 데이터를 오늘 장부에(장부 쓰기는 save_budget 한 곳)
                    add_data(budget, DOWN[0] - down0, 0)
                    save_budget(budget)
                browser.close()
    print(f"끝: {job.count}건")


if __name__ == "__main__":
    main()
