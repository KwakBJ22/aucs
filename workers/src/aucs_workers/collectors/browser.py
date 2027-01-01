"""크롬 켜기(11/1): PC가 막 켜진 아침에 크롬이 스스로 업데이트하는 중이면 켜자마자 꺼짐
(TargetClosedError) → 20초 쉬고 세 번까지 다시 켬."""

import hashlib
import time
from pathlib import Path
from typing import Any

# 창을 화면 밖에 띄움(11/7): 창 없는 크롬에서는 KAPA 감정평가서 화면이 비어 나옴 → 사람이 쓰는 보통 크롬 그대로, 창만 안 보이게
OFFSCREEN_ARGS = ["--window-position=-3000,-3000", "--window-size=1000,900"]


# 11/27: 법원 화면을 열 때 사진 · 글꼴 · 동영상까지 다 받아 버리던 것(2번 PC 휴대폰 데이터 35GB) — 우리가 쓰는 건 글 자료뿐.
# 법원이 주는 사진은 물건상세 JSON 안에 들어 있어 이걸 막아도 그대로 받음.
LEAN_TYPES = {"image", "font", "media"}


# 12/1 대표님 「화면 파일 매번 받는 것은 왜 안 넣어」: 수집기는 차례마다 크롬을 빈 상태로 띄워 법원 화면의 프로그램 파일(js · css)을
#   매번 처음부터 받았음 → PC 에 하루 동안 보관해 두고 같은 주소면 그것을 씀(사람이 쓰는 크롬의 저장과 같은 일)
CACHE_DIR = Path(__file__).resolve().parents[4] / "logs" / "web_cache"
CACHE_TYPES = {"script", "stylesheet"}
CACHE_SEC = 24 * 3600


def _cached(route: Any) -> bool:
    """화면 파일이면 보관한 것으로 답함(없으면 받아서 보관) — 처리했으면 True."""
    req = route.request
    path = req.url.split("?")[0].lower()
    if (
        req.method != "GET"
        or req.resource_type not in CACHE_TYPES
        or not path.endswith((".js", ".css"))
        or ";jsessionid" in path
    ):
        return False  # 이름이 .js · .css 인 고정 파일만(그때그때 만드는 화면은 그대로 받음)
    key = hashlib.sha1(req.url.encode()).hexdigest()
    body_f, meta_f = CACHE_DIR / key, CACHE_DIR / f"{key}.type"
    try:
        if body_f.exists() and time.time() - body_f.stat().st_mtime < CACHE_SEC:
            route.fulfill(status=200, body=body_f.read_bytes(),
                          content_type=meta_f.read_text(encoding="utf-8") if meta_f.exists() else None)  # fmt: skip
            return True
        res = route.fetch(timeout=60000)
        body = res.body()
        if res.status == 200 and body:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            body_f.write_bytes(body)
            meta_f.write_text(str(res.headers.get("content-type") or ""), encoding="utf-8")
        route.fulfill(response=res, body=body)
        return True
    except Exception:  # noqa: BLE001 — 보관이 안 되면 그냥 받음
        return False


# 12/24: 광고 · 통계 주소는 막음(우리가 쓰는 글 자료와 상관없음). 캡차(recaptcha · gstatic · kapanet)는 여기에 넣지 않음.
AD_HOSTS = (
    "google-analytics.com", "googletagmanager.com", "doubleclick.net", "googlesyndication.com", "googleadservices.com",
    "facebook.net", "wcs.naver.net", "analytics.naver.com", "adservice.google.", "hotjar.com", "clarity.ms",
)  # fmt: skip


def is_ad(url: str) -> bool:
    host = url.split("/")[2] if url.count("/") >= 2 else url
    return any(h in host for h in AD_HOSTS)


def save_data(ctx: Any, keep_images: tuple[str, ...] = ()) -> None:
    """사진 · 글꼴 · 동영상 · 광고/통계는 막고(keep_images 주소는 둠 — 캡차 그림) 화면 파일은 PC 에 보관한 것을 씀."""

    def handle(route: Any) -> None:
        req = route.request
        if is_ad(req.url) or (
            req.resource_type in LEAN_TYPES and not any(k in req.url for k in keep_images)
        ):
            route.abort()
            return
        if _cached(route):
            return
        try:
            route.continue_()
        except Exception:  # noqa: BLE001 — 이미 처리된 요청
            pass

    ctx.route("**/*", handle)


def lean_context(browser: Any) -> Any:
    """사진 · 글꼴 · 동영상은 받지 않는 창 묶음 · 화면 파일은 PC 에 보관한 것(12/1)."""
    ctx = browser.new_context()
    save_data(ctx)
    return ctx


def launch_chrome(
    p: Any, *, headless: bool = True, offscreen: bool = False, tries: int = 3, wait: float = 20
) -> Any:
    """설치된 크롬을 켬. offscreen 이면 창을 띄우되 화면 밖에(창 없는 크롬과 달리 화면이 다 그려짐)."""
    args = OFFSCREEN_ARGS if offscreen and not headless else []
    for n in range(1, tries + 1):
        try:
            return p.chromium.launch(channel="chrome", headless=headless, args=args)
        except Exception as e:  # noqa: BLE001
            if n == tries:
                raise
            print(
                f"   크롬이 켜지다 꺼짐({type(e).__name__}) — {wait:.0f}초 뒤 다시({n}/{tries})",
                flush=True,
            )
            time.sleep(wait)
    raise RuntimeError("unreachable")
