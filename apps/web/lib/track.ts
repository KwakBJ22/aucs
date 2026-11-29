"use client";

import { academyHit } from "@/lib/academy-hit";
import { apiBaseUrl } from "@/lib/api/client";
import { supabase } from "@/lib/auth";

// 사용 기록(할 일 5): 화면 이동과 주요 동작만, 이름·이메일 없이. 성공 지표(처음 판단까지 시간·관심 등록률·주간 재방문)용.
// sendBeacon(text/plain)이라 화면을 기다리게 하지 않고, 사전 확인 요청도 없음. 실패해도 조용히 넘어감.
export type TrackKind =
  | "view"
  | "start_done"
  | "item_view"
  | "watch_add"
  | "calc"
  | "bid_sheet"
  | "login"
  | "alert_on"
  | "auth_lost"
  | "auth_boot";

const KEY = "aucs_anon";

function anonId(): string {
  try {
    let v = localStorage.getItem(KEY);
    if (!v) {
      v = crypto.randomUUID();
      localStorage.setItem(KEY, v);
    }
    return v;
  } catch {
    return "no-storage-0000";
  }
}

let token: string | null = null;
// 로그인 기록은 메일 링크로 막 들어온 때만(세션을 다시 읽을 때도 SIGNED_IN 이 와서 매번 세지 않게)
const fromLink =
  typeof window !== "undefined" && /access_token=|[?&]code=/.test(window.location.href);
// 로그인을 잃은 순간 기록(11/29 대표님 「자꾸 로그아웃」 — 서버는 로그인을 지우지 않는데 브라우저가 잃음, 원인 잡기용).
// 무엇을 남기나: 사건 이름 · 화면이 보였는지 · 브라우저에 로그인 칸(sb-…-auth-token)이 남았는지 · 스스로 로그아웃했는지.
// 브라우저마다 다른 aucs_anon 으로 「다른 창에서 로그인한 것」과 「같은 창에서 잃은 것」을 가름. 이름 · 이메일은 없음.
export const HAD_LOGIN = "aucs_had_login";
const hasSbKey = (): boolean => {
  try {
    for (let i = 0; i < localStorage.length; i++) {
      const k = localStorage.key(i);
      if (k?.startsWith("sb-") && k.endsWith("-auth-token")) return true;
    }
  } catch {
    /* 저장 못 읽음 */
  }
  return false;
};
const hadMark = (): boolean => {
  try {
    return localStorage.getItem(HAD_LOGIN) === "1";
  } catch {
    return false;
  }
};
let had = false;
supabase?.auth.onAuthStateChange((e, s) => {
  token = s?.access_token ?? null;
  if (e === "SIGNED_IN" && fromLink && token) track("login");
  if (typeof window === "undefined") return; // 서버에서 그릴 때는 기록 안 함
  if (s) {
    had = true;
    try {
      localStorage.setItem(HAD_LOGIN, "1");
    } catch {
      /* 저장 못 함 */
    }
    return;
  }
  const why = `${e}:${document.visibilityState}:${hasSbKey() ? "key" : "nokey"}`;
  if (had)
    track("auth_lost", hadMark() ? why : `manual:${why}`); // 로그아웃 단추는 표시를 먼저 지움
  else if (e === "INITIAL_SESSION" && hadMark()) track("auth_boot", why); // 열자마자 로그인이 없음
  had = false;
});

export function track(kind: TrackKind, itemId?: string): void {
  if (typeof window === "undefined") return;
  // 아카데미 과제: 기다리는 과제가 이 동작이면 「해 봤어요」(11/18)
  if (kind === "view" || kind === "item_view" || kind === "calc" || kind === "watch_add")
    academyHit(kind);
  else if (kind === "alert_on") academyHit("alert");
  try {
    const body = JSON.stringify({
      a: anonId(),
      k: kind,
      p: window.location.pathname,
      i: itemId,
      t: token ?? undefined,
    });
    const url = `${apiBaseUrl}/events`;
    if (!navigator.sendBeacon?.(url, new Blob([body], { type: "text/plain" })))
      void fetch(url, { method: "POST", body, keepalive: true, mode: "no-cors" });
  } catch {
    /* 기록 못 해도 화면은 그대로 */
  }
}
