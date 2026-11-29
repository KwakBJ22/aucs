// API 주소와 공통 호출. 화면은 이 파일을 통해서만 자료를 부릅니다.
// 같은 와이파이의 휴대폰으로 열면(주소가 192.168.x.x) API도 그 PC 주소로 부릅니다.
const envBase = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8100";
export const apiBaseUrl =
  typeof window !== "undefined" &&
  envBase.includes("localhost") &&
  window.location.hostname !== "localhost"
    ? envBase.replace("localhost", window.location.hostname)
    : envBase;

// 10/27 속도 개선: 같은 자료를 여러 부품이 동시에 부르면 한 번만 보내고(진행 중인 요청을 같이 씀),
// 받은 것은 잠깐 기억해 뒤로 가기·탭 오가기 때 바로 보여 줌.
// 공개 자료는 1분, 내 자료는 30초. 내 자료를 바꾸는 요청(저장·삭제)이 있으면 내 자료 기억은 모두 비움.
type Entry = { at: number; p: Promise<unknown> };
const pub = new Map<string, Entry>();
const mine = new Map<string, Entry>();
const PUB_TTL = 60_000;
const ME_TTL = 30_000;

// 11/8 다시 여는 화면은 지난번 받은 것을 먼저(project-standard 3-5): 받은 답을 이 기기에 하루 적어 두고,
// 다시 열 때(새로고침·앱 다시 열기 포함) 그것을 바로 돌려준 뒤 뒤에서 새로 받음. 새 답이 다르면
// FRESH_EVENT 를 알려 화면이 조용히 다시 그림(useFresh). 내 자료는 계정마다 따로, 로그아웃하면 지움.
export const FRESH_EVENT = "aucs:fresh";
const DISK = "aucs_api:";
const DISK_AGE = 24 * 3600_000;
const DISK_MAX = 150_000; // 글자 수 — 큰 답(전체 목록 등)은 적지 않음
// 11/29 대표님 「자꾸 로그아웃」의 진짜 까닭: 이 기억이 브라우저 저장 칸(5MB)을 가득 채워(5.2MB · 270여 개)
// Supabase 가 로그인을 저장하지 못했음 → 로그인이 그 화면 안에만 있고 새 탭 · 새로고침이면 풀림.
// 그래서 기억 전체를 1.5MB 안으로 — 넘으면 오래된 것부터 지움(로그인 · 설정 칸 자리를 늘 남김).
const DISK_BUDGET = 1_500_000;
let diskUsed = -1; // 지금 쓰는 글자 수 어림(-1 = 아직 안 셈)

function diskPrune(need = 0) {
  try {
    const rows: [string, number, number][] = [];
    let total = 0;
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i);
      if (!k?.startsWith(DISK)) continue;
      const s = localStorage.getItem(k) ?? "";
      const at = Number(/^\{"at":(\d+)/.exec(s)?.[1] ?? 0); // 앞머리만 읽음(큰 글을 다 풀지 않게)
      rows.push([k, at, k.length + s.length]);
      total += k.length + s.length;
    }
    rows.sort((x, y) => x[1] - y[1]); // 오래된 것부터
    const now = Date.now();
    for (const [k, at, n] of rows) {
      if (total + need <= DISK_BUDGET && now - at < DISK_AGE) continue;
      localStorage.removeItem(k);
      total -= n;
    }
    diskUsed = total;
  } catch {
    diskUsed = 0;
  }
}
if (typeof window !== "undefined") diskPrune(); // 열 때 한 번 — 이미 가득 찬 브라우저도 바로 풀림

function diskGet(key: string): { at: number; v: unknown } | null {
  try {
    const s = localStorage.getItem(DISK + key);
    if (!s) return null;
    const x = JSON.parse(s) as { at: number; v: unknown };
    return Date.now() - x.at < DISK_AGE ? x : null;
  } catch {
    return null;
  }
}

function diskPut(key: string, v: unknown): string | null {
  let s: string;
  try {
    s = JSON.stringify(v);
  } catch {
    return null;
  }
  if (s.length > DISK_MAX) return s;
  const rec = JSON.stringify({ at: Date.now(), v });
  const n = DISK.length + key.length + rec.length;
  if (diskUsed < 0 || diskUsed + n > DISK_BUDGET) diskPrune(n);
  try {
    localStorage.setItem(DISK + key, rec);
    diskUsed += n;
    return s;
  } catch {
    diskPrune(n * 4); // 저장 칸이 찼으면 더 비우고 한 번 더
    try {
      localStorage.setItem(DISK + key, rec);
      diskUsed += n;
      return s;
    } catch {
      return null; // 막힌 브라우저 — 기억 없이 계속
    }
  }
}

function diskClear(prefix: string) {
  try {
    for (let i = localStorage.length - 1; i >= 0; i--) {
      const k = localStorage.key(i);
      if (k?.startsWith(DISK + prefix)) localStorage.removeItem(k);
    }
  } catch {
    /* 그대로 */
  }
}

let freshQueued = false;
function tellFresh() {
  if (freshQueued) return; // 여러 답이 한꺼번에 와도 한 번만 다시 그림
  freshQueued = true;
  requestAnimationFrame(() => {
    freshQueued = false;
    window.dispatchEvent(new Event(FRESH_EVENT));
  });
}

function remembered<T>(box: Map<string, Entry>, key: string, ttl: number, load: () => Promise<T>) {
  const hit = box.get(key);
  if (hit && Date.now() - hit.at < ttl) return hit.p as Promise<T>;
  // 지난번 것: 이 화면에서 받아 둔 것(시간 지남) → 없으면 기기에 적어 둔 것
  const prev = typeof window === "undefined" ? null : diskGet(key);
  const stale = hit ? hit.p : prev ? Promise.resolve(prev.v) : null;
  const p = load()
    .then((v) => {
      const s = diskPut(key, v);
      if (stale && (!prev || s === null || s !== JSON.stringify(prev.v))) tellFresh();
      return v;
    })
    .catch((e: unknown) => {
      if (box.get(key)?.p === p) box.delete(key); // 실패한 것은 기억하지 않음
      throw e;
    });
  if (stale) {
    // 지난번 것을 먼저 돌려주고, 새 답은 뒤에서 받아 기억을 바꿈
    box.set(key, { at: Date.now(), p: stale });
    p.then((v) => box.set(key, { at: Date.now(), p: Promise.resolve(v) })).catch(() => {});
    return stale as Promise<T>;
  }
  box.set(key, { at: Date.now(), p });
  if (box.size > 200) box.delete(box.keys().next().value as string);
  return p;
}

// 토큰은 한 시간마다 바뀌어서 계정 번호(sub)로 나눔
function account(token: string): string {
  try {
    const b = token.split(".")[1] ?? "";
    return (
      (JSON.parse(atob(b.replace(/-/g, "+").replace(/_/g, "/"))) as { sub?: string }).sub ?? ""
    );
  } catch {
    return token.slice(-16);
  }
}

/** 서버가 답한 오류(404 등). 연결이 안 된 것과 「없는 물건」을 화면에서 나눠 보여 주려고 씀. */
export class ApiError extends Error {
  constructor(public status: number) {
    super(`HTTP ${status}`);
  }
}
export const isNotFound = (e: unknown) => e instanceof ApiError && e.status === 404;
/** 상세 막힘(11/17): 401 로그인 · 402 이용권 · 429 너무 많이 엶. 그 밖은 null. */
export const gateStatus = (e: unknown): 401 | 402 | 429 | null =>
  e instanceof ApiError && [401, 402, 429].includes(e.status)
    ? (e.status as 401 | 402 | 429)
    : null;

async function fetchJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, { cache: "no-store", ...init });
  if (!res.ok) throw new ApiError(res.status);
  return (await res.json()) as T;
}

// 11/26 대표님 「휴대폰 로그인이 자꾸 끊김」: 휴대폰이 잠들었다 깨면 1시간짜리 출입증이 끝난 채 남아
// 상세가 「로그인 필요」로 막히고 다시 로그인하게 됐음(서버는 끊지 않음). → 부르기 직전에 세션에서 출입증을
// 다시 꺼내고(끝났으면 Supabase 가 새로 받아 줌), 그래도 401 이면 한 번 새로 받아 다시 부름. auth.ts 가 넣어 줌.
let freshToken: (() => Promise<string | null>) | null = null;
let renewToken: (() => Promise<string | null>) | null = null;
let renewing: Promise<string | null> | null = null;
export function setTokenSource(
  fresh: () => Promise<string | null>,
  renew: () => Promise<string | null>,
): void {
  freshToken = fresh;
  renewToken = renew;
}

/** 로그인 요청 하나 — 새 출입증으로 보내고, 401 이면 한 번 새로 받아 다시. */
export async function authFetch(token: string, url: string, init?: RequestInit): Promise<Response> {
  const t0 = (freshToken && (await freshToken().catch(() => null))) || token;
  const go = (t: string) =>
    fetch(url, {
      cache: "no-store",
      ...init,
      headers: {
        ...((init?.headers as Record<string, string>) ?? {}),
        Authorization: `Bearer ${t}`,
      },
    });
  const res = await go(t0);
  if (res.status !== 401 || !renewToken) return res;
  renewing ??= renewToken()
    .catch(() => null)
    .finally(() => (renewing = null));
  const t1 = await renewing;
  return t1 && t1 !== t0 ? go(t1) : res;
}

async function authJson<T>(token: string, url: string): Promise<T> {
  const res = await authFetch(token, url);
  if (!res.ok) throw new ApiError(res.status);
  return (await res.json()) as T;
}

/** 공개 자료(GET). ttl: 기억하는 시간(기본 1분, 지역 목록처럼 잘 안 바뀌는 것은 길게). */
export function getJson<T>(path: string, ttl = PUB_TTL): Promise<T> {
  return remembered(pub, path, ttl, () => fetchJson<T>(`${apiBaseUrl}${path}`));
}

/** 로그인한 사람의 자료(GET). 토큰마다 따로 기억. */
export function getMine<T>(token: string, path: string): Promise<T> {
  return remembered(mine, `me:${account(token)} ${path}`, ME_TTL, () =>
    authJson<T>(token, `${apiBaseUrl}${path}`),
  );
}

// 상세(물건 · 서류 · 계산 · 전문가 표)는 로그인해야 받음(11/17). 토큰은 SessionProvider 가 넣어 줌 —
// 세션을 처음 읽기 전에 부르면 읽을 때까지 기다림(로그인했는데 잠깐 「로그인 필요」로 막히지 않게).
let apiToken: string | null = null;
let tokenSet: () => void = () => {};
const tokenReady = new Promise<void>((r) => (tokenSet = r));
export function setApiToken(t: string | null): void {
  apiToken = t;
  tokenSet();
}

/** 로그인 회원만 받는 자료(GET) — 계정마다 따로 기억(로그아웃하면 지워짐). 토큰이 없으면 401. */
export async function getGated<T>(path: string): Promise<T> {
  await tokenReady;
  const t = apiToken;
  if (!t) throw new ApiError(401);
  return remembered(mine, `me:${account(t)} ${path}`, PUB_TTL, () =>
    authJson<T>(t, `${apiBaseUrl}${path}`),
  );
}

/** 로그인 회원만 받는 파일(전문가 표 CSV) — 받아서 내려받기로 넘김. */
export async function downloadGated(path: string, name: string): Promise<void> {
  await tokenReady;
  if (!apiToken) throw new ApiError(401);
  const res = await authFetch(apiToken, `${apiBaseUrl}${path}`);
  if (!res.ok) throw new ApiError(res.status);
  const a = document.createElement("a");
  a.href = URL.createObjectURL(await res.blob());
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10_000);
}

/** 내 자료 기억 비우기(저장·삭제·로그아웃 뒤) — 기기에 적은 것까지. 지운 것이 잠깐 다시 보이지 않게. */
export function clearMeCache(): void {
  mine.clear();
  diskClear("me:");
}

/** 공개 요청(POST) — 답을 기다리지 않고 보내기만(서류 받기 줄 세우기 등, 11/4). 실패해도 화면은 그대로. */
export function postQuiet(path: string): void {
  fetch(`${apiBaseUrl}${path}`, { method: "POST" }).catch(() => {});
}
