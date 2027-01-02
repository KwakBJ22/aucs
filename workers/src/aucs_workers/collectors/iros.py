"""인터넷등기소 등기부 떼기(1/2 대표님 「작업해」 — 11/29 「우리가 직접 스크래핑」 · 테스트 단계라 결제는 최소로).

흐름: ① 담기(무료) 진행 물건을 주소로 찾아 1건으로 맞으면 「결제대상」에 담음(그날 밤 12시까지 남음)
      ② 결제는 대표님이 인터넷등기소에서 직접(일괄결제 10만 원 미만) — 프로그램은 결제하지 않음
      ③ 받기(무료) 결제된 미열람 건을 열람 → 「저장」 → 글자 PDF 를 등기부등본 폴더에
         → 「관리자_요청」 작업(5분마다)의 registry_folder 가 물건에 붙임(파일 이름 = 사건번호-물건번호_고유번호)

로그인은 이 프로그램이 띄운 크롬 창에서 대표님이 직접(아이디 · 비밀번호 · 보안 문자는 프로그램이 넣지 않음).
로그인이 필요하면 휴대폰(ntfy)으로 알리고 창을 앞으로 꺼내 기다림.

    cd D:\\Auction\\auction-platform\\workers
    uv run python -m aucs_workers.collectors.iros --cart 3      # 3건 담기(하루 건수는 .env IROS_CART_DAILY, 기본 0)
    uv run python -m aucs_workers.collectors.iros --fetch       # 결제된 것 받기
    uv run python -m aucs_workers.collectors.iros --day --cart 2  # 하루 창: 로그인 1번 → 담기 → 결제하시면 받기 → 22시 로그아웃
"""

import argparse
import json
import os
import random
import re
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

from aucs_rules.address_match import compare

ROOT = Path(__file__).resolve().parents[4]
PROFILE = ROOT / "logs" / "iros_profile"  # 이 프로그램 전용 크롬 프로필(로그인 유지)
STATE = ROOT / "logs" / "iros_state.json"
INBOX = Path(os.getenv("REGISTRY_INBOX", "").strip() or r"D:\Auction\등기부등본")
HOME = "https://www.iros.go.kr/index.jsp"
# 1/2: 화면마다 바로 여는 주소(머리 · 메뉴 없이 그 화면만 — 요소 id 가 「mf_…」)
SEARCH = HOME + "?w2xPath=/ui/pr20/via/Pr20ViaRlrgApplSrch.xml"
RESULT = HOME + "?w2xPath=/ui/pr20/vip/Pr20VipRealViewIssue.xml"
PID = re.compile(r"\d{4}-\d{4}-\d{6}")
FEE = 1100  # 열람 1건(1/2 화면에서 확인)
MISS_DAYS = 14  # 못 찾은 물건은 14일 뒤 다시


# ---------- 순수 함수 ----------
def search_text(address: str) -> str:
    """법원 주소 → 인터넷등기소 간편검색 글(시 · 도 · 층 · 「제」 · 뒤 괄호를 뗌). 1/2 「도봉구 방학동 735 성원아파트 101동 401호」 → 1건."""
    s = re.sub(r"\s*\([^)]*\)\s*$", "", address or "").strip()
    s = re.sub(r"^\S+(?:특별시|광역시|특별자치시|특별자치도|도)\s+", "", s)
    s = re.sub(r"제\s*(?=[\d비지])", "", s)
    s = re.sub(r"(?:지하|비|\d+)\s*층\s*", "", s)
    return re.sub(r"\s+", " ", s).strip()


def lot_form(shown: str) -> str:
    """인터넷등기소 결과 줄(「…구 방학로7길 16 성원아파트 제101동 제4층 제401호 [방학동 735 외 3필지]」)을
    지번 꼴(「…구 방학동 735 성원아파트 제101동 제4층 제401호」)로 — 주소 맞추기(compare)가 도로명 번호를 지번으로 읽지 않게."""
    m = re.search(r"\[([^\]]*)\]\s*$", shown or "")
    if not m:
        return shown or ""
    base = shown[: m.start()].strip()
    lot = re.sub(r"\s*외\s*\d+\s*필지", "", m.group(1)).strip()
    head = " ".join(w for w in base.split()[:3] if re.search(r"(?:시|도|군|구)$", w))
    road = re.search(r"\S+(?:로|길)(?:\d+\S*)?\s+[\d-]+,?\s*", base)
    rest = base[road.end() :] if road else ""
    return re.sub(r"\s+", " ", f"{head} {lot} {rest}").strip()


def pick_row(address: str, rows: list[tuple[str, str, str]]) -> tuple[int | None, str]:
    """(고른 줄 번호, 까닭). rows = (고유번호, 구분, 부동산표시). 동 · 호까지 같은 줄이 하나일 때만 고름."""
    if not rows:
        return None, "검색 결과 없음"
    same = [i for i, r in enumerate(rows) if compare(lot_form(r[2]), address)["result"] == "same"]
    if len(same) == 1:
        return same[0], "주소"
    if len(same) > 1:
        flat = [i for i in same if rows[i][1] == "집합건물"]
        if len(flat) == 1:
            return flat[0], "주소 + 집합건물"
        return None, f"주소 맞는 등기 {len(same)}건(토지 · 건물 따로 등)"
    return None, f"주소 맞는 등기 없음(결과 {len(rows)}건)"


def file_name(pid: str, rec: dict[str, Any] | None, suggested: str) -> str:
    """받은 PDF 이름 — 담은 물건이면 「사건번호-물건번호_고유번호.pdf」(registry_folder 가 파일 이름으로 바로 붙임)."""
    if rec and rec.get("case_no"):
        return f"{rec['case_no']}-{rec.get('item_no') or 1}_{pid}.pdf"
    return suggested or f"{pid}.pdf"


# ---------- 기록 ----------
def load_state() -> dict[str, Any]:
    try:
        s = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        s = {}
    for k in ("cart", "miss", "got", "days"):
        s.setdefault(k, {})
    return s


def save_state(s: dict[str, Any]) -> None:
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(s, ensure_ascii=False, indent=1), encoding="utf-8")


def targets(conn: Any, s: dict[str, Any], n: int) -> list[tuple[str, str, int, str]]:
    """(물건, 사건번호, 물건번호, 주소) — 입찰 2주 안 · 등기부 없는 물건, 회원이 많이 연 것 · 관심 먼저 · 입찰 가까운 것."""
    skip = {v["item_id"] for v in s["cart"].values()}
    today = date.today()
    skip |= {
        k
        for k, v in s["miss"].items()
        if (today - date.fromisoformat(v["at"][:10])).days < MISS_DAYS
    }
    rows = conn.execute(
        """select i.item_id, c.case_no, coalesce(i.item_no, 1), i.address
             from core.items i join core.cases c using (case_id)
            where i.sale_date between current_date and current_date + 14
              and i.status_code is distinct from 'gone' and i.address is not null
              and not exists (select 1 from app.uploaded_registries u where u.item_id = i.item_id)
            order by (select count(*) from app.detail_views v where v.item_id = i.item_id) desc,
                     (select count(*) from app.watch_items w where w.item_id = i.item_id) desc,
                     i.sale_date
            limit %s""",
        (n + len(skip) + 20,),
    ).fetchall()
    return [r for r in rows if r[0] not in skip][:n]


# ---------- 화면 ----------
def notify(title: str, msg: str) -> None:
    from aucs_workers.collectors.kapa_pdf import notify_phone

    notify_phone(title, msg, high=True)


def close_cart_popup(page: Any) -> bool:
    """「결제할 등기사항증명서가 존재합니다 … 추가를 원하시면 '취소'」 창이면 「취소」(= 결제 않고 이어 감) — 닫았으면 True.
    1/2 대표님: 결제대상에 담긴 것이 있으면 화면을 열 때 · 「다음」을 누를 때 뜸. 「확인」은 결제 화면으로 가므로 누르지 않음."""
    if not page.get_by_text("결제할 등기사항증명서가 존재합니다").filter(visible=True).count():
        return False
    page.get_by_text("취소", exact=True).filter(visible=True).last.click()
    page.wait_for_timeout(1500)
    return True


def open_page(page: Any, url: str, wait: int = 4000) -> None:
    page.goto(url, wait_until="domcontentloaded")
    page.wait_for_timeout(wait)
    for _ in range(3):  # 창이 조금 늦게 뜨기도 함
        if close_cart_popup(page):
            return
        page.wait_for_timeout(1000)


def open_result(page: Any) -> None:
    """신청결과 확인(미열람 · 재열람) — 큰 틀 메뉴로(열람 창이 큰 틀 안에서 뜨게). 메뉴가 안 되면 화면만 따로 여는 주소로."""
    open_page(page, HOME, 3000)
    try:
        page.get_by_role("link", name="열람·발급", exact=True).filter(visible=True).first.hover()
        page.wait_for_timeout(800)
        page.locator('a[id$="gen_depth1_0_gen_depth2_0_gen_depth3_6_btn_top_menu3b"]').click()
        page.wait_for_timeout(800)
        page.locator(
            'a[id$="gen_depth1_0_gen_depth2_0_gen_depth3_6_gen_depth4_0_btn_top_menu4"]'
        ).click()
        page.wait_for_timeout(4000)
        close_cart_popup(page)
        if page.locator('[id$="btn_srch"]:visible').count():
            return
    except Exception:  # noqa: BLE001
        pass
    open_page(page, RESULT)


USER_SEEN: dict[str, str] = {
    "id": ""
}  # 사이트가 부르는 주소에 붙는 USER_ID__ 값(로그인하면 아이디, 아니면 비거나 null)
_UID = re.compile(r"[?&]USER_ID__=([^&]*)")


def watch_user(page: Any) -> None:
    """1/2: 화면 글자(「로그아웃」)로는 프로그램 창의 로그인을 못 알아봄 → 사이트가 매번 부르는 주소의 USER_ID__ 로 판단."""

    def on_req(req: Any) -> None:
        m = _UID.search(req.url)
        if m:
            USER_SEEN["id"] = "" if m.group(1) in ("", "null", "undefined") else m.group(1)

    page.on("request", on_req)


def logged_in(page: Any) -> bool:
    USER_SEEN["id"] = "?"
    open_page(page, HOME)
    for _ in range(15):  # 30초까지
        if USER_SEEN["id"] not in ("?",):
            break
        page.wait_for_timeout(2000)
    if USER_SEEN["id"] in ("", "?"):
        shot = ROOT / "logs" / "iros_login.png"
        try:
            page.screenshot(path=str(shot))
        except Exception:  # noqa: BLE001
            pass
        return False
    return True


def ensure_login(page: Any, wait_min: int) -> bool:
    if logged_in(page):
        return True
    from aucs_workers.collectors.kapa_pdf import show_window

    show_window(page)
    notify("인터넷등기소 로그인", "등기부 떼기 창에서 로그인해 주세요(크롬 창이 앞에 떠 있어요).")
    print(f"   로그인을 기다림(최대 {wait_min}분) — 띄운 크롬 창에서 로그인해 주세요", flush=True)
    end = time.time() + wait_min * 60
    while time.time() < end:
        page.wait_for_timeout(15000)
        try:
            close_cart_popup(page)
            if USER_SEEN["id"] not in ("", "?"):
                return True
        except Exception:  # noqa: BLE001 — 로그인 중 화면이 바뀜
            pass
    return False


def _click(page: Any, suffix: str, wait: int = 3500) -> None:
    page.locator(f'[id$="{suffix}"]:visible').first.click()
    page.wait_for_timeout(wait)


def cart_one(page: Any, address: str) -> tuple[str | None, str]:
    """(담은 고유번호, 까닭)."""
    # 1/2: 검색 화면만 따로 여는 주소(SEARCH)에서는 「다음」이 안 넘어감(다음 단계가 사이트 큰 틀 안에 열림)
    #   → 첫 화면 검색 칸에서 찾아 큰 틀 안의 검색 결과로 감(그 뒤 요소 id 는 「mf_wfm_potal_main_wfm_content_…」 — 끝말로 찾음)
    open_page(page, HOME, 3000)
    box = page.locator('[id$="sch_realCorp___input"]')
    box.wait_for(timeout=20000)
    box.click()
    box.type(search_text(address), delay=40)
    box.press("Enter")
    page.wait_for_timeout(5000)
    close_cart_popup(page)
    rows = page.evaluate(
        """() => [...document.querySelectorAll('table[id$="grd_smpl_srch_rslt_body_table"] tr')]
              .filter(r => r.offsetParent && /\\d{4}-\\d{4}-\\d{6}/.test(r.innerText))
              .map(r => [...r.cells].map(c => c.innerText.trim()))"""
    )
    rows3 = []
    for cells in rows:
        pid = next((c for c in cells if PID.fullmatch(c)), "")
        k = cells.index(pid) if pid else 0
        rows3.append(
            (
                pid,
                cells[k + 1] if len(cells) > k + 1 else "",
                cells[k + 2] if len(cells) > k + 2 else "",
            )
        )
    i, why = pick_row(address, rows3)
    if i is None:
        return None, why
    # 고른 줄만 체크(한 건이면 이미 체크돼 있음)
    boxes = page.locator('input[id*="grd_smpl_srch_rslt___checkbox_chk_sel_"]')
    for n in range(boxes.count()):
        b = boxes.nth(n)
        if b.is_checked() != (n == i):
            b.click()
    # 소재지번 선택 → 용도(기본값) → 등록번호 미공개(기본값) → 결제대상 확인. 중간에 결제대상 창이 뜨면 「취소」 뒤 다시 「다음」
    for _ in range(8):
        close_cart_popup(page)
        if page.locator('[id$="btn_all_bpay"]:visible').count():
            break
        nxt = page.locator('[id$="btn_next"]:visible')
        if not nxt.count():
            return None, fail_shot(page, "「다음」 단추가 없음")
        nxt.first.click()
        page.wait_for_timeout(3500)
    if page.locator('[id$="btn_all_bpay"]:visible').count():
        return rows3[i][0], why
    return None, fail_shot(page, "결제대상 화면까지 못 감")


def fail_shot(page: Any, why: str) -> str:
    """막힌 화면을 logs/iros_fail_시각.png 로 남기고 화면에 뜬 안내 글을 까닭에 붙임(1/2 — 어디서 막히는지 보려고)."""
    f = ROOT / "logs" / f"iros_fail_{datetime.now():%m%d_%H%M%S}.png"
    try:
        page.screenshot(path=str(f), full_page=True)
    except Exception:  # noqa: BLE001
        pass
    try:
        msg = page.evaluate(
            """() => [...document.querySelectorAll('div,p,span')]
                  .filter(e => e.offsetParent && e.children.length === 0 && /니다/.test(e.innerText)
                          && getComputedStyle(e.closest('[class*=w2window],[class*=popup],[role=dialog]') || document.body).position !== 'static')
                  .map(e => e.innerText.trim()).slice(0, 3).join(' / ')"""
        )
    except Exception:  # noqa: BLE001
        msg = ""
    return f"{why}{(' — 화면 글: ' + msg[:200]) if msg else ''} (화면 {f.name})"


def fetch_all(page: Any, s: dict[str, Any]) -> int:
    """미열람(결제됨) 건을 하나씩 열람 → 저장."""
    got = 0
    for _ in range(30):  # 한 번에 30건까지
        open_result(page)
        if page.locator('[id$="btn_rcent_1month"]:visible').count():
            _click(page, "btn_rcent_1month", 800)
        _click(page, "btn_srch", 4000)
        rows = page.locator('table[id$="grd_nview_nissue_list_body_table"] tr:visible')
        todo = None
        for n in range(rows.count()):
            t = rows.nth(n).inner_text()
            m = PID.search(t)
            if (
                m
                and m.group(0) not in s["got"]
                and rows.nth(n).get_by_role("button", name="열람").count()
            ):
                todo = (n, m.group(0))
                break
        if not todo:
            return got
        n, pid = todo
        rows.nth(n).get_by_role("button", name="열람").first.click()
        save = page.get_by_role("button", name="저장")
        save.first.wait_for(timeout=60000)
        page.wait_for_timeout(3000)  # 뷰어가 PDF 를 다 그린 뒤
        with page.expect_download(timeout=120000) as d:
            save.first.click()
        dl = d.value
        INBOX.mkdir(parents=True, exist_ok=True)
        name = file_name(pid, s["cart"].get(pid), dl.suggested_filename)
        dl.save_as(str(INBOX / name))
        s["got"][pid] = datetime.now().isoformat(timespec="seconds")
        save_state(s)
        got += 1
        print(f"   받음 {pid} → {name}", flush=True)
        page.wait_for_timeout(random.uniform(4000, 8000))
    return got


def cart_today(page: Any, s: dict[str, Any], left: int) -> int:
    """오늘 몫 담기 — 담은 건수. 담았으면 휴대폰으로 「결제해 주세요」."""
    from aucs_workers.db import connect

    today = date.today().isoformat()
    with connect() as conn:
        items = targets(conn, s, left)
    added: list[str] = []
    for item_id, case_no, item_no, addr in items:
        try:
            pid, why = cart_one(page, addr)
        except Exception as e:  # noqa: BLE001 — 한 건 탈이 나머지를 막지 않게
            pid, why = None, fail_shot(page, f"오류 {type(e).__name__}")
        now = datetime.now().isoformat(timespec="seconds")
        if pid:
            s["cart"][pid] = {"item_id": item_id, "case_no": case_no, "item_no": item_no, "at": now}
            s["days"][today] = int(s["days"].get(today, 0)) + 1
            added.append(f"{case_no}-{item_no}")
            print(f"   담음 {case_no}-{item_no} {pid} ({why})", flush=True)
        else:
            s["miss"][item_id] = {"why": why, "at": now, "address": addr}
            print(f"   못 담음 {case_no}-{item_no}: {why} — {search_text(addr)}", flush=True)
        save_state(s)
        page.wait_for_timeout(random.uniform(5000, 10000))
    if added:
        notify(
            "등기부 결제해 주세요",
            f"등기부 떼기 창(인터넷등기소)에 {len(added)}건 · {len(added) * FEE:,}원 담았어요. 일괄결제해 주시면 받아 둘게요.",
        )
    return len(added)


def log_out(page: Any) -> None:
    try:
        open_page(page, HOME)
        page.get_by_text("로그아웃", exact=True).filter(visible=True).first.click()
        page.wait_for_timeout(3000)
        print("   로그아웃", flush=True)
    except Exception:  # noqa: BLE001
        pass


def run_day(
    page: Any, s: dict[str, Any], left: int, until: int, every: int, login_wait: int
) -> None:
    """1/2 대표님: 하루 한 번 로그인 → 정한 시각(until 시)까지 창을 띄워 두고 로그인을 이어 둠.
    담기는 처음 한 번, 받기는 every 분마다(결제하시면 다음 차례에 받음). 받기 화면을 여는 것이 곧 로그인 이어 두기.
    사이트가 「연장」을 묻는 창을 띄우면 「연장」. 끝나는 시각에 로그아웃하고 창을 닫음."""
    if left:
        cart_today(page, s, left)
    while datetime.now().hour < until:
        if not ensure_login(page, login_wait):
            print("   로그인이 풀려 기다렸지만 안 됨 — 그만둠", flush=True)
            return
        n = fetch_all(page, s)
        if n:
            print(f"   {datetime.now():%H:%M} 받음 {n}건", flush=True)
        end = time.time() + every * 60
        while time.time() < end and datetime.now().hour < until:
            page.wait_for_timeout(30000)
            try:
                ext = page.get_by_text("연장", exact=True).filter(visible=True)
                if ext.count():
                    ext.first.click()
                    print(f"   {datetime.now():%H:%M} 이용시간 연장", flush=True)
            except Exception:  # noqa: BLE001
                pass
    log_out(page)


def main() -> None:
    ap = argparse.ArgumentParser(
        description="인터넷등기소 등기부 담기 · 받기(결제는 대표님이 직접)"
    )
    ap.add_argument(
        "--cart", type=int, default=None, help="오늘 담을 건수(없으면 .env IROS_CART_DAILY, 기본 0)"
    )
    ap.add_argument("--fetch", action="store_true", help="결제된 미열람 건 받기(한 번)")
    ap.add_argument(
        "--day", action="store_true", help="하루 창: 로그인 한 번 → --until 시까지 이어 두며 받기"
    )
    ap.add_argument(
        "--until",
        type=int,
        default=int(os.getenv("IROS_UNTIL", "22") or 22),
        help="하루 창 끝 시각(기본 22시)",
    )
    ap.add_argument("--every", type=int, default=10, help="하루 창에서 받기 · 로그인 확인 간격(분)")
    ap.add_argument(
        "--login-wait", type=int, default=15, help="로그인 기다리는 분(하루 창은 기본 120)"
    )
    a = ap.parse_args()
    s = load_state()
    today = date.today().isoformat()
    want = a.cart if a.cart is not None else int(os.getenv("IROS_CART_DAILY", "0") or 0)
    left = max(0, want - int(s["days"].get(today, 0)))
    if not left and not a.fetch and not a.day:
        print(
            f"   오늘 담을 것 없음(정한 건수 {want} · 담은 것 {s['days'].get(today, 0)})",
            flush=True,
        )
        return
    wait = a.login_wait if (a.login_wait != 15 or not a.day) else 120

    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            str(PROFILE), channel="chrome", headless=False, accept_downloads=True
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        watch_user(page)
        try:
            if not ensure_login(page, wait):
                print("   로그인이 안 돼 그만둠", flush=True)
                return
            if a.day:
                run_day(page, s, left, a.until, a.every, wait)
                return
            if left:
                cart_today(page, s, left)
            if a.fetch:
                print(f"   받기 끝: {fetch_all(page, s)}건", flush=True)
        finally:
            save_state(s)
            ctx.close()


if __name__ == "__main__":
    main()
