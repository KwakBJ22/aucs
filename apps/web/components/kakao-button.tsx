"use client";

import { usePathname } from "next/navigation";
import { signInWithKakao } from "@/lib/auth";
import { copy } from "@/lib/copy.ko";

// 노란 「카카오로 계속하기」(11/29 대표님 — 로그인을 3번 눌러야 했음): 우리 로그인 화면을 거치지 않고 바로 카카오로,
// 로그인 뒤에는 누른 화면(또는 next)으로 돌아옴. 이메일 로그인은 「로그인」 글자 링크 → /login 에서.
export function KakaoButton({
  className = "btn kakao",
  next,
}: {
  className?: string;
  next?: string;
}) {
  const here = usePathname();
  return (
    <button type="button" className={className} onClick={() => void signInWithKakao(next ?? here)}>
      {copy.home.kakao}
    </button>
  );
}
