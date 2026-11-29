"use client";

import { useFresh } from "@/lib/api/fresh";
import { SkListPage } from "@/components/skeleton";
import Link from "next/link";
import { useEffect, useState } from "react";
import { AskBox } from "@/components/ask-box";
import { KakaoButton } from "@/components/kakao-button";
import { LeaveBox } from "@/components/leave-box";
import { PageHeader } from "@/components/layout/page-header";
import { SaveApp } from "@/components/save-app";
import { meApi, type MyInquiry, type SavedSearch } from "@/lib/api/me";
import { signOut, userLabel, useSession } from "@/lib/auth";
import { condSummary } from "@/lib/cond";
import { copy } from "@/lib/copy.ko";
import { won } from "@/lib/format";
import { loadProfile, type Profile } from "@/lib/profile";
import { useIsPc } from "@/lib/use-pc";

const t = copy.more;

// 전체(내 정보, MENU-01·02 · PC-ME). PC는 왼쪽 목록 20 · 오른쪽 내용 80.
export default function More() {
  const { session, ready } = useSession();
  const pc = useIsPc();
  const [profile, setProfile] = useState<Profile | null>(null);
  const [searches, setSearches] = useState<SavedSearch[]>([]);
  const fresh = useFresh(); // 지난번 자료를 먼저 그리고, 새 자료가 오면 다시 그림
  useEffect(() => setProfile(loadProfile()), []);
  const [inquiries, setInquiries] = useState<MyInquiry[]>([]);
  const [tocOn, setTocOn] = useState(0);
  useEffect(() => {
    // 알림 조건·문의를 한 번에(11/3 — 예전 2번)
    if (session)
      meApi
        .more(session.access_token)
        .then((m) => {
          setSearches(m.searches);
          setInquiries(m.inquiries);
        })
        .catch(() => {});
  }, [session, fresh]);
  if (!ready)
    return (
      <main className="page">
        <SkListPage cards={false} n={8} />
      </main>
    );

  const head = (
    <section className="section" id="me">
      {session ? (
        <>
          <h2>{t.hello}</h2>
          <div className="sub">{userLabel(session)}</div>
          <Link href="/more/billing" className="menu-row mt-8">
            <span>{t.plan}</span>
            <span className="sub">›</span>
          </Link>
        </>
      ) : (
        <>
          <h2>{t.title}</h2>
          <div className="sub fs-md">{t.sub}</div>
          <KakaoButton className="btn kakao mt-14" />
        </>
      )}
    </section>
  );
  const cond = (
    <section className="section" id="cond">
      <h2>{t.cond}</h2>
      {profile ? (
        <>
          {/* 관심 지역은 칩으로(11/23 M-Me — 길면 한 줄 값이 화면 밖으로 넘쳤음) */}
          <p className="sub mt-4 mb-8">{t.regions}</p>
          <div className="d-flex f-wrap gap-6 mb-4">
            {profile.regions.length
              ? profile.regions.map((r) => (
                  <span key={r} className="chip gray fw-6">
                    {r}
                  </span>
                ))
              : "-"}
          </div>
          <div className="line-row">
            <span className="sub">{t.cash}</span>
            <b>{profile.cash ? won(profile.cash) : "-"}</b>
          </div>
          <div className="line-row">
            <span className="sub">{t.purpose}</span>
            <b>{profile.purpose ? copy.home.purposeName[profile.purpose] : "-"}</b>
          </div>
          <div className="line-row">
            <span className="sub">{t.homes}</span>
            <b>{profile.homes != null ? t.homesN(profile.homes) : "-"}</b>
          </div>
        </>
      ) : (
        <p className="sub">{t.condNone}</p>
      )}
      <Link href="/start" className="menu-row">
        <span>{copy.home.changeAnswers}</span>
        <span className="sub">›</span>
      </Link>
    </section>
  );
  const alerts = session && (
    <section className="section" id="alerts">
      <h2>{t.alerts}</h2>
      {searches.length === 0 && <p className="sub">{t.alertsNone}</p>}
      {searches.map((x) => (
        <div key={x.search_id} className="line-row fs-md">
          <span className="minw-0">
            {condSummary(x.filters)}
            <span className="sub d-block fs-xs">
              {x.delivery === "instant" ? t.instant : t.daily}
            </span>
          </span>
          {session && (
            <button
              className="link"
              onClick={() =>
                void meApi
                  .removeSearch(session.access_token, x.search_id)
                  .then(() => setSearches((s) => s.filter((y) => y.search_id !== x.search_id)))
                  .catch(() => {})
              }
            >
              {t.alertDel}
            </button>
          )}
        </div>
      ))}
      <Link href="/find" className="menu-row">
        <span>{t.alertsAdd}</span>
        <span className="sub">›</span>
      </Link>
    </section>
  );
  const menu = (
    <section className="section py-4 px-18" id="menu">
      {t.items.map(([name, href]) =>
        href ? (
          <Link key={name} href={href} className="menu-row">
            <span>{name}</span>
            <span className="sub">›</span>
          </Link>
        ) : (
          <div key={name} className="menu-row">
            <span>{name}</span>
            <span className="sub">{t.soon}</span>
          </div>
        ),
      )}
      {session && (
        <>
          <button className="menu-row w-full ta-left" onClick={() => void signOut()}>
            <span>{t.logout}</span>
            <span className="sub">›</span>
          </button>
          <LeaveBox token={session.access_token} />
        </>
      )}
    </section>
  );

  if (pc)
    return (
      <main className="page">
        <PageHeader title={t.pcTitle} />
        <div className="pc-grid g-20-80">
          <nav className="section toc pc-sticky mt-0">
            {/* 고른 칸 표시(11/22 디자인) — 누른 것을 연한 판 · 굵게 */}
            {t.toc.map(([label, href], i) => (
              <a
                key={href}
                href={href}
                className={i === tocOn ? "on" : ""}
                onClick={() => setTocOn(i)}
              >
                {label}
              </a>
            ))}
          </nav>
          <div className="pc-grid g-2x2">
            <div>
              {head}
              {cond}
            </div>
            <div>
              {alerts}
              {menu}
              <SaveApp />
              {session && <AskBox token={session.access_token} initial={inquiries} />}
            </div>
          </div>
        </div>
      </main>
    );
  return (
    <main className="page">
      <PageHeader title={t.title} />
      {head}
      {cond}
      {alerts}
      {menu}
      <SaveApp />
      {session && <AskBox token={session.access_token} initial={inquiries} />}
    </main>
  );
}
