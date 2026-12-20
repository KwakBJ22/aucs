"use client";

import { createClient, type Session } from "@supabase/supabase-js";
import { createContext, createElement, useContext, useEffect, useState } from "react";
import { clearMeCache, setApiToken, setTokenSource } from "@/lib/api/client";

// 로그인은 Supabase Auth (카카오 · 이메일 링크, 11/8 카카오 열림). 공개 키만 씁니다.
const url = process.env.NEXT_PUBLIC_SUPABASE_URL ?? "";
const key = process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY ?? "";
export const supabase = url && key ? createClient(url, key) : null;
if (!supabase) setApiToken(null); // 로그인 설정이 없으면 상세 요청이 기다리지 않게
// 11/26: 요청마다 세션에서 출입증을 꺼냄(끝났으면 새로 받음) · 401 이면 한 번 새로 받음 — client.ts authFetch
if (supabase) {
  const sb = supabase;
  setTokenSource(
    async () => (await sb.auth.getSession()).data.session?.access_token ?? null,
    async () => (await sb.auth.refreshSession()).data.session?.access_token ?? null,
  );
}

type SessionState = { session: Session | null; ready: boolean };
const Ctx = createContext<SessionState | null>(null);

// 10/27 속도 개선: 예전엔 머리·화면·관심 하트·계산 상자가 각자 세션을 읽고 구독해(한 화면 4~5번)
// 토큰이 같아도 세션 객체가 바뀔 때마다 화면들이 자료를 다시 불렀음.
// 이제 맨 위에서 한 번만 읽고, 토큰이 실제로 바뀔 때만 새 값으로 바꿉니다.
export function SessionProvider({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<SessionState>({ session: null, ready: !supabase });
  useEffect(() => {
    if (!supabase) return;
    const put = (s: Session | null) => {
      setApiToken(s?.access_token ?? null); // 상세 요청(getGated)이 쓰는 토큰
      setState((cur) =>
        cur.ready && cur.session?.access_token === s?.access_token
          ? cur
          : { session: s, ready: true },
      );
    };
    supabase.auth.getSession().then(({ data }) => put(data.session));
    const { data } = supabase.auth.onAuthStateChange((_e, s) => {
      if (!s) clearMeCache();
      put(s);
    });
    return () => data.subscription.unsubscribe();
  }, []);
  return createElement(Ctx.Provider, { value: state }, children);
}

export function useSession(): SessionState {
  const v = useContext(Ctx);
  if (!v) throw new Error("SessionProvider 밖에서 useSession을 썼어요");
  return v;
}

export async function sendLoginLink(email: string): Promise<string | null> {
  if (!supabase) return "로그인 설정이 아직 없어요";
  const { error } = await supabase.auth.signInWithOtp({
    email,
    options: { emailRedirectTo: `${window.location.origin}${nextPath()}` },
  });
  return error ? error.message : null;
}

// 메일의 숫자로 로그인(11/28 대표님 — 메일 링크가 다른 브라우저에서 열리면 이 창은 로그인이 안 됐음)
export async function verifyLoginCode(email: string, code: string): Promise<string | null> {
  if (!supabase) return "로그인 설정이 아직 없어요";
  const { error } = await supabase.auth.verifyOtp({ email, token: code, type: "email" });
  return error ? error.message : null;
}

// 로그인 뒤 돌아갈 곳: /login?next=/item/... 처럼 받은 우리 사이트 안 주소만(밖으로 새지 않게)
export function nextPath(): string {
  const n = new URLSearchParams(window.location.search).get("next") ?? "";
  return n.startsWith("/") && !n.startsWith("//") ? n : "/home";
}

// next: 로그인 뒤 돌아갈 우리 사이트 주소(11/29 — 노란 단추는 로그인 화면을 거치지 않고 바로 카카오로)
export async function signInWithKakao(next?: string): Promise<string | null> {
  if (!supabase) return "로그인 설정이 아직 없어요";
  const back = next && next.startsWith("/") && !next.startsWith("//") ? next : nextPath();
  const { error } = await supabase.auth.signInWithOAuth({
    provider: "kakao",
    // 12/20 대표님: 로그아웃해도 카카오 단추를 누르면 브라우저에 남은 카카오 계정으로 바로 들어갔음 →
    //   카카오에 저장된 계정이 있으면 고르는 화면(간편로그인 — 비밀번호 없이 고름), 없으면 평소 로그인 화면
    options: {
      redirectTo: `${window.location.origin}${back}`,
      queryParams: { prompt: "select_account" },
    },
  });
  return error ? error.message : null;
}

// 화면에 보일 회원 이름: 이메일이 없으면 카카오 닉네임
export function userLabel(s: Session): string {
  const m = s.user.user_metadata ?? {};
  return s.user.email || m.name || m.full_name || m.nickname || m.preferred_username || "";
}

export async function signOut(): Promise<void> {
  // 12/20 대표님: 로그아웃을 관리자 회원 기록에 — 로그인 정보를 지우기 전에 회원 이름으로 남김
  //   (track 이 이 파일을 불러서 맨 위에서 부르면 서로 기다림 — 여기서만 불러옴)
  try {
    (await import("@/lib/track")).track("logout");
  } catch {
    /* 기록 못 해도 로그아웃은 그대로 */
  }
  clearMeCache();
  try {
    localStorage.removeItem("aucs_had_login"); // 스스로 로그아웃 — 「잃음」 기록과 가름(track.ts HAD_LOGIN)
  } catch {
    /* 저장 못 함 */
  }
  await supabase?.auth.signOut();
}
