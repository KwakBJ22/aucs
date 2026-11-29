"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { PageHeader } from "@/components/layout/page-header";
import { NeedLogin } from "@/components/need-login";
import { SkListPage } from "@/components/skeleton";
import { ApiError } from "@/lib/api/client";
import { meApi, type Home } from "@/lib/api/me";
import { useSession } from "@/lib/auth";
import { copy } from "@/lib/copy.ko";

const t = copy.homeWatch;
const POSTCODE = "https://t1.daumcdn.net/mapjsapi/bundle/postcode/prod/postcode.v2.js";

type Picked = { bcode: string; jibun: string; label: string };
type PostcodeData = {
  bcode: string;
  jibunAddress: string;
  autoJibunAddress: string;
  roadAddress: string;
  buildingName: string;
  userSelectedType: "R" | "J";
};
declare global {
  interface Window {
    daum?: {
      Postcode: new (o: {
        oncomplete: (d: PostcodeData) => void;
        width?: string;
        height?: string;
      }) => {
        embed: (el: HTMLElement) => void;
      };
    };
  }
}

function loadPostcode(): Promise<void> {
  if (window.daum?.Postcode) return Promise.resolve();
  return new Promise((ok, fail) => {
    const s = document.createElement("script");
    s.src = POSTCODE;
    s.onload = () => ok();
    s.onerror = () => fail(new Error("postcode"));
    document.head.appendChild(s);
  });
}

// 내 집 지키기(11/29 — 탱크옥션 「경매개시 알림」을 더 낫게): 사는 집 주소를 걸면 그 집에 경매가 시작되거나
// 매각공고가 나면 알림. 건 순간 지금 걸린 경매도 바로 보여 줌. 호를 적으면 같은 건물 다른 호는 알리지 않음.
export default function HomeWatchPage() {
  const { session, ready } = useSession();
  const token = session?.access_token ?? "";
  const [homes, setHomes] = useState<Home[] | null>(null);
  const [picked, setPicked] = useState<Picked | null>(null);
  const [unit, setUnit] = useState("");
  const [dong, setDong] = useState("");
  const [finding, setFinding] = useState(false);
  const [msg, setMsg] = useState("");
  const box = useRef<HTMLDivElement>(null);

  const load = useCallback(() => {
    if (token)
      meApi
        .homes(token)
        .then(setHomes)
        .catch(() => setMsg(t.fail));
  }, [token]);
  useEffect(load, [load]);

  useEffect(() => {
    if (!finding || !box.current) return;
    loadPostcode()
      .then(() => {
        if (!window.daum || !box.current) return;
        new window.daum.Postcode({
          width: "100%",
          height: "100%",
          oncomplete: (d) => {
            const jibun = d.jibunAddress || d.autoJibunAddress;
            const road = d.roadAddress
              ? `${d.roadAddress}${d.buildingName ? ` ${d.buildingName}` : ""}`
              : "";
            setPicked({
              bcode: d.bcode,
              jibun,
              label: d.userSelectedType === "R" && road ? road : jibun,
            });
            setFinding(false);
          },
        }).embed(box.current);
      })
      .catch(() => {
        setMsg(t.findFail);
        setFinding(false);
      });
  }, [finding]);

  if (!ready)
    return (
      <main className="page">
        <SkListPage cards={false} />
      </main>
    );
  if (!session) return <NeedLogin title={t.title} />;

  const save = () => {
    if (!picked) return;
    meApi
      .addHome(token, { ...picked, unit: unit.trim() || null, dong: dong.trim() || null })
      .then(() => {
        setPicked(null);
        setUnit("");
        setDong("");
        setMsg(t.saved);
        load();
      })
      .catch((e: unknown) =>
        setMsg(
          e instanceof ApiError && e.status === 409
            ? t.full
            : e instanceof ApiError && e.status === 422
              ? t.badAddr
              : t.fail,
        ),
      );
  };
  const remove = (h: Home) =>
    meApi
      .removeHome(token, h.region_code, h.lot_no)
      .then(load)
      .catch(() => setMsg(t.fail));

  const full = (homes?.length ?? 0) >= t.max;
  return (
    <main className="page">
      <PageHeader title={t.title} back="/more" />
      <section className="section">
        <p className="sub m-0">{t.lead}</p>
        {homes?.map((h) => (
          <div key={`${h.region_code}-${h.lot_no}`} className="adm-card">
            <div className="d-flex jc-between ai-center gap-10">
              <b>
                {h.label}
                {h.dong ? ` ${h.dong}동` : ""}
                {h.unit ? ` ${h.unit}호` : ""}
              </b>
              <button className="link" onClick={() => void remove(h)}>
                {t.del}
              </button>
            </div>
            {h.now.length === 0 ? (
              <p className="sub mt-6 mb-0">{t.calm}</p>
            ) : (
              <>
                <p className="note mt-6 mb-0">{t.found(h.now.length)}</p>
                {h.now.map((x) =>
                  x.kind === "item" ? (
                    <Link key={x.id} href={`/item/${x.id}`} className="menu-row">
                      <span>{t.item(x.case_no, x.sale_date)}</span>
                      <span className="sub">›</span>
                    </Link>
                  ) : (
                    <Link key={x.id} href="/collections?key=upcoming" className="menu-row">
                      <span>{t.upcoming(x.case_no)}</span>
                      <span className="sub">›</span>
                    </Link>
                  ),
                )}
              </>
            )}
          </div>
        ))}
        {!full && !picked && !finding && (
          <button className="btn w-full mt-10" onClick={() => setFinding(true)}>
            {t.find}
          </button>
        )}
        {finding && <div ref={box} className="postcode-box mt-10" />}
        {picked && (
          <div className="adm-card">
            <b>{picked.label}</b>
            <p className="sub mt-6 mb-0">{t.unit}</p>
            <div className="d-flex gap-10">
              <label className="d-block fs-sm f-1">
                <span className="sub m-0">{t.dong}</span>
                <input
                  className="f-input"
                  maxLength={10}
                  placeholder={t.dongPh}
                  value={dong}
                  onChange={(e) => setDong(e.target.value)}
                />
              </label>
              <label className="d-block fs-sm f-1">
                <span className="sub m-0">{t.ho}</span>
                <input
                  className="f-input"
                  inputMode="numeric"
                  maxLength={10}
                  placeholder={t.unitPh}
                  value={unit}
                  onChange={(e) => setUnit(e.target.value)}
                />
              </label>
            </div>
            <button className="btn w-full mt-10" onClick={save}>
              {t.save}
            </button>
            <button className="link mt-8" onClick={() => setPicked(null)}>
              {t.cancel}
            </button>
          </div>
        )}
        {full && <p className="sub mt-8">{t.full}</p>}
        {msg && <p className="sub mt-8">{msg}</p>}
      </section>
    </main>
  );
}
