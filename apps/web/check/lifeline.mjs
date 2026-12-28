// 배포 전 목숨줄 검사(11/3): 돈·로그인 길 6개를 실제 화면으로 한 바퀴. 서버 답은 가짜(밖으로 안 나감).
// 하나라도 실패하면 exit 1 + 실패한 길 이름. 실패한 길만 사진(check/failed/).
// 실행: node apps/web/check/lifeline.mjs [화면 주소]   (기본 http://localhost:3000)
//   LIFELINE_URL     화면 주소(인자 대신)
//   LIFELINE_BYPASS  Vercel 미리보기 보호를 넘는 값(배포 배치가 넣음)
//   LIFELINE_CHROME  "0"이면 깔린 크롬 대신 Playwright 크로미움
//   LIFELINE_CHROME_PATH  브라우저 실행 파일을 직접 지정
//   LIFELINE_REF     Supabase 프로젝트 ref(기본 옥스)
import { mkdirSync, readFileSync, rmSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

let chromium;
try {
  ({ chromium } = await import("@playwright/test"));
} catch {
  ({ chromium } = await import("playwright"));
}

const here = path.dirname(fileURLToPath(import.meta.url));
const BASE = (process.argv[2] ?? process.env.LIFELINE_URL ?? "http://localhost:3000").replace(
  /\/$/,
  "",
);
const REF = process.env.LIFELINE_REF ?? "ewwdcrtlsdjyvqfqzznv";
const FAILED = path.join(here, "failed");
const ITEM = JSON.parse(readFileSync(path.join(here, "fixtures", "item.json"), "utf8"));
const EMAIL = "lifeline@aucs.test";
const STEP = 8_000;
const LOAD = 30_000; // 갓 올린 무대는 첫 접속이 8초를 넘기도 함(12/28) — 화면 열기 · 사진만 넉넉히

// ── 가짜 로그인(aal2, 1시간 유효) ──
const b64 = (o) => Buffer.from(JSON.stringify(o)).toString("base64url");
const now = Math.floor(Date.now() / 1000);
const USER = {
  id: "00000000-0000-4000-8000-000000000001",
  aud: "authenticated",
  role: "authenticated",
  email: EMAIL,
  email_confirmed_at: "2026-11-01T00:00:00Z",
  app_metadata: { provider: "email" },
  user_metadata: {},
  factors: [],
  created_at: "2026-11-01T00:00:00Z",
};
const JWT = `${b64({ alg: "HS256", typ: "JWT" })}.${b64({
  sub: USER.id,
  email: EMAIL,
  aud: "authenticated",
  role: "authenticated",
  aal: "aal2",
  amr: [
    { method: "otp", timestamp: now },
    { method: "totp", timestamp: now },
  ],
  session_id: "lifeline",
  iat: now,
  exp: now + 3600,
})}.lifeline`;
const SESSION = {
  access_token: JWT,
  refresh_token: "lifeline-refresh",
  token_type: "bearer",
  expires_in: 3600,
  expires_at: now + 3600,
  user: USER,
};

// ── 가짜 서버 답 ──
const BILLING = {
  current: [
    {
      plan: "personal",
      until: "2027-11-01",
      auto_renew: false,
      period: "year",
      amount_krw: 290000,
      item_id: null,
    },
  ],
  payments: [
    {
      payment_id: 1,
      plan: "personal",
      period: "year",
      amount_krw: 290000,
      item_id: null,
      status: "paid",
      refunded_krw: 0,
      auto_renew: false,
      method_note: "카드",
      order_id: "LIFE-1",
      receipt_url: null,
      paid_at: "2026-11-01T09:00:00+09:00",
      valid_from: "2026-11-01",
      valid_to: "2027-11-01",
      refund_status: null,
      refund: { amount_krw: 290000, rule: "7일 안 · 상세를 안 열어 봄 → 전액" },
    },
  ],
  grants: [],
};
// 관리자 「오늘」(11/14 다시 짬): 하실 일 · 수집·분석 · 서비스 현황 — API admin_ops.today 와 같은 모양
const TODAY = {
  todo: [],
  collect: { morning: [], morning_total: 8, hourly: null, picks: { at: null, stale: false } },
  service: {
    items: 1,
    new_users: 1,
    devices: 1,
    views: 1,
    errors: 0,
    academy: { users: 0, lessons: 0 },
  },
  db: { used: 1, limit: 8 * 1024 ** 3 },
  backup: null,
  restore: null,
};

// 실거래 전체 보기(11/21) — API item_trades 와 같은 모양
const TRADES = {
  name: "검사단지",
  built: 1988,
  last: "2026-10",
  areas: [{ area: 84, n: 3 }],
  area: 84,
  years: [
    { y: 2025, n: 2, kept: 2, low: 900000000, mid: 950000000, high: 1000000000 },
    { y: 2026, n: 1, kept: 1, low: 1000000000, mid: 1000000000, high: 1000000000 },
  ],
  recent: [],
  auctions: [],
};

function apiAnswer(method, p, hit) {
  if (/^\/items\/[^/]+$/.test(p)) return ITEM;
  if (/^\/items\/[^/]+\/trades$/.test(p)) return TRADES;
  if (p === "/me/billing") return BILLING;
  // 결제 화면(11/23): 결제 키가 없을 때 — 값은 보이고 단추는 잠김
  if (p === "/me/pay/quote")
    return { open: false, amount_krw: 29000, until: "2026-12-22", item: null, card: null };
  if (method === "POST" && /^\/me\/billing\/\d+\/refund$/.test(p)) {
    hit.refund = true;
    return { estimate_krw: 290000, rule: "전액" };
  }
  if (p === "/admin/me") return { role: "owner", mfa: true };
  if (p === "/admin/today") return TODAY;
  return undefined;
}

function supaAnswer(method, p, hit) {
  if (p === "/auth/v1/otp") {
    hit.otp = true;
    return {};
  }
  if (p === "/auth/v1/user") return USER;
  if (p === "/auth/v1/token") return SESSION;
  if (p === "/auth/v1/logout") return {};
  if (p.startsWith("/auth/v1/factors")) return { all: [], totp: [], phone: [] };
  if (p.startsWith("/rest/v1/")) return [];
  return {};
}

async function wire(ctx, hit) {
  const origin = new URL(BASE).origin;
  await ctx.route("**/*", async (route) => {
    const req = route.request();
    const u = new URL(req.url());
    if (u.origin === origin) return route.continue();
    if (!/^https?:$/.test(u.protocol)) return route.continue();
    const cors = {
      "access-control-allow-origin": origin,
      "access-control-allow-headers": "*",
      "access-control-allow-methods": "GET,POST,PUT,DELETE,OPTIONS",
      "access-control-allow-credentials": "true",
    };
    if (req.method() === "OPTIONS") return route.fulfill({ status: 204, headers: cors });
    const supa = u.hostname.endsWith("supabase.co");
    const body = supa
      ? supaAnswer(req.method(), u.pathname, hit)
      : apiAnswer(req.method(), u.pathname, hit);
    if (body === undefined)
      return route.fulfill({
        status: 404,
        headers: cors,
        contentType: "application/json",
        body: '{"detail":"lifeline"}',
      });
    return route.fulfill({
      status: 200,
      headers: cors,
      contentType: "application/json",
      body: JSON.stringify(body),
    });
  });
}

// ── 길 6개 ──
const phone = { viewport: { width: 360, height: 800 }, isMobile: true, hasTouch: true };
const pc = { viewport: { width: 1440, height: 900 } };
const seen = (page, text) =>
  page.getByText(text, { exact: false }).first().waitFor({ state: "visible", timeout: STEP });

const PATHS = [
  {
    name: "로그인 메일 받기",
    dev: phone,
    login: false,
    run: async (page, hit) => {
      await page.goto(`${BASE}/login`);
      await page.getByRole("button", { name: "이메일로 계속하기" }).click(); // 11/22 디자인: 누르면 칸이 열림
      await page.locator('input[type="email"]').fill(EMAIL);
      await page.getByRole("button", { name: "로그인 메일 받기" }).click();
      await seen(page, "메일에 온 숫자를 아래에 넣거나");
      if (!hit.otp) throw new Error("로그인 링크 요청이 나가지 않았어요");
    },
  },
  {
    name: "로그인 유지",
    dev: phone,
    login: true,
    run: async (page) => {
      await page.goto(`${BASE}/login`);
      await seen(page, `${EMAIL}로 로그인했어요`);
      await page.reload();
      await seen(page, `${EMAIL}로 로그인했어요`);
    },
  },
  {
    name: "이용권 화면",
    dev: phone,
    login: false,
    run: async (page) => {
      await page.goto(`${BASE}/plans`);
      await seen(page, "29,000원");
      await page.getByRole("tab", { name: /1년/ }).click();
      await seen(page, "249,000원"); // 11/12 1년 290,000 → 249,000
    },
  },
  {
    name: "결제 화면(결제 계약 전 잠김)",
    dev: phone,
    login: true,
    run: async (page) => {
      await page.goto(`${BASE}/checkout?plan=personal`);
      await seen(page, "29,000원");
      await seen(page, "12/22까지");
      await seen(page, "결제는 사업자등록");
      if (!(await page.getByRole("button", { name: /카드 등록하고/ }).isDisabled()))
        throw new Error("결제 계약 전인데 결제 단추가 열려 있음");
    },
  },
  {
    name: "결제 내역·환불 요청",
    dev: phone,
    login: true,
    run: async (page, hit) => {
      await page.goto(`${BASE}/more/billing`);
      await seen(page, "결제 내역");
      await page.getByRole("button", { name: /개인 · 1년/ }).click();
      await seen(page, "지금 환불하면 290,000원");
      await page.getByRole("button", { name: "환불 요청" }).click();
      await seen(page, "290,000원을 돌려받도록 요청할까요?");
      await page.getByRole("button", { name: "환불 요청" }).click();
      await seen(page, "환불을 요청했어요");
      if (!hit.refund) throw new Error("환불 요청이 서버로 나가지 않았어요");
    },
  },
  {
    name: "물건 상세 열기",
    dev: phone,
    login: true, // 11/12 대표님: 물건 상세는 로그인한 분만
    run: async (page) => {
      await page.goto(`${BASE}/item/${encodeURIComponent(ITEM.item_id)}`);
      await seen(page, ITEM.verdict);
      await seen(page, "로드뷰"); // 바로 가기(11/20) — 지도 아래, 좌표 있는 물건
    },
  },
  {
    name: "실거래 전체 보기",
    dev: phone,
    login: true,
    run: async (page) => {
      await page.goto(`${BASE}/item/${encodeURIComponent(ITEM.item_id)}/trades`);
      await seen(page, "해마다 매매");
      await seen(page, "2025년 · 2건");
    },
  },
  {
    name: "관리자 들어가기",
    dev: pc,
    login: true,
    run: async (page) => {
      await page.goto(`${BASE}/admin`);
      await seen(page, "오늘 하실 일 없음");
    },
  },
];

// ── 실행 ──
const started = Date.now();
rmSync(FAILED, { recursive: true, force: true });
const useChrome = process.env.LIFELINE_CHROME !== "0";
let browser;
try {
  browser = await chromium.launch(
    process.env.LIFELINE_CHROME_PATH
      ? { executablePath: process.env.LIFELINE_CHROME_PATH }
      : useChrome
        ? { channel: "chrome" }
        : {},
  );
} catch {
  browser = await chromium.launch();
}
const headers = process.env.LIFELINE_BYPASS
  ? {
      "x-vercel-protection-bypass": process.env.LIFELINE_BYPASS,
      "x-vercel-set-bypass-cookie": "true",
    }
  : undefined;

// 11/23: 길마다 따로 창(컨텍스트)이라 서로 안 섞임 → 3개씩 동시에 돌리고 결과는 원래 차례로 찍음(LIFELINE_POOL=1 이면 예전처럼 하나씩)
const POOL = Math.max(1, Number(process.env.LIFELINE_POOL ?? 3));
const lines = new Array(PATHS.length);
const failed = new Array(PATHS.length).fill(false);
async function runOne(p, i, again = false) {
  const ctx = await browser.newContext({ ...p.dev, locale: "ko-KR", extraHTTPHeaders: headers });
  const hit = {};
  await wire(ctx, hit);
  if (p.login)
    await ctx.addInitScript(
      ([k, v]) => {
        try {
          localStorage.setItem(k, v);
        } catch {
          /* 저장 불가 */
        }
      },
      [`sb-${REF}-auth-token`, JSON.stringify(SESSION)],
    );
  const page = await ctx.newPage();
  page.setDefaultTimeout(STEP);
  page.setDefaultNavigationTimeout(LOAD);
  const errs = [];
  page.on("pageerror", (e) => errs.push(e.message));
  // 12/28: 화면 열기가 30초를 넘겨 멈출 때 무엇이 안 끝났는지 남김(정적 파일 멈춤 원인 찾기)
  const open = new Set();
  const bad = [];
  const name = (r) => new URL(r.url()).pathname;
  page.on("request", (r) => open.add(r));
  page.on("requestfinished", (r) => open.delete(r));
  page.on("requestfailed", (r) => {
    open.delete(r);
    bad.push(`${name(r)} ${r.failure()?.errorText}`);
  });
  const t0 = Date.now();
  let why = "";
  try {
    await p.run(page, hit);
    await page.waitForTimeout(300);
    if (await page.getByText("이 화면에서 문제가 생겼어요").count()) why = "멈춤 화면이 떴어요";
    else if (errs.length) why = `화면 오류 ${errs.length}개: ${errs[0]}`;
  } catch (e) {
    why = String(e?.message ?? e).split("\n")[0];
    if (errs.length) why += ` (화면 오류: ${errs[0]})`;
  }
  const sec = ((Date.now() - t0) / 1000).toFixed(1);
  // 12/28: 화면 파일(/_next/static)을 받다 끊기거나 멈춘 때만 한 번 더 — 화면 자체의 탈은 그대로 빨강.
  //   원인(이 PC 인터넷인지 Vercel 인지)은 아직 모름 · 결제 단추가 열린 것은 다시 하지 않음
  const stat = (r) => name(r).startsWith("/_next/static/");
  const netTrouble =
    bad.some((b) =>
      /^\/_next\/static\/\S+ net::ERR_(CONNECTION|NETWORK|HTTP2|TIMED_OUT)/.test(b),
    ) ||
    (why.includes("Timeout") && [...open].some(stat));
  if (why && !again && netTrouble && !why.includes("결제 단추")) {
    console.log(`  … ${p.name}: 화면 파일 받기가 끊겨 한 번 더`);
    await ctx.close();
    return runOne(p, i, true);
  }
  if (why) {
    failed[i] = true;
    mkdirSync(FAILED, { recursive: true });
    let noShot = "";
    await page
      .screenshot({ path: path.join(FAILED, `${p.name}.png`), timeout: LOAD })
      .catch((e) => (noShot = ` (사진도 못 찍음: ${String(e?.message ?? e).split("\n")[0]})`));
    lines[i] = `  ✗ ${p.name} (${sec}초) — ${why}${noShot}`;
    if (open.size)
      lines[i] += `\n      안 끝난 요청: ${[...open].slice(0, 8).map(name).join(" · ")}`;
    if (bad.length) lines[i] += `\n      끊긴 요청: ${bad.slice(0, 5).join(" · ")}`;
  } else lines[i] = `  ✓ ${p.name} (${sec}초${again ? " · 두 번째에" : ""})`;
  await ctx.close();
}
let next = 0;
await Promise.all(
  Array.from({ length: Math.min(POOL, PATHS.length) }, async () => {
    while (next < PATHS.length) {
      const i = next++;
      await runOne(PATHS[i], i);
    }
  }),
);
await browser.close();
for (const l of lines) console.log(l);
const fails = PATHS.filter((_, i) => failed[i]).map((p) => p.name);

const total = ((Date.now() - started) / 1000).toFixed(1);
if (fails.length) {
  console.log(`\n목숨줄 검사 빨강 — 실패 ${fails.length}개: ${fails.join(", ")} (${total}초)`);
  console.log(`사진: ${FAILED}`);
  process.exit(1);
}
console.log(`\n목숨줄 검사 초록 — ${PATHS.length}개 모두 통과 (${total}초)`);
