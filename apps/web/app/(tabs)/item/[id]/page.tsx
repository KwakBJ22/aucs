"use client";

import { useFresh } from "@/lib/api/fresh";
import { useEffect, useRef, useState } from "react";
import { PageHeader } from "@/components/layout/page-header";
import { LoadError } from "@/components/load-error";
import { NeedLogin } from "@/components/need-login";
import { copy } from "@/lib/copy.ko";
import { SkDetail } from "@/components/skeleton";
import { gateStatus, isNotFound } from "@/lib/api/client";
import { GateBlock } from "@/components/gate-block";
import {
  requestDocs,
  fetchItem,
  isOnbid,
  type DocKind,
  type ItemDetail,
  type OnbidDetail,
} from "@/lib/api/items";
import { rememberItem } from "@/lib/recent";
import { track } from "@/lib/track";
import { useIsPc } from "@/lib/use-pc";
import { useParams } from "next/navigation";
import { DocSheet } from "@/components/item/doc-sheet";
import { OnbidItem } from "@/components/item/onbid-detail";
import { ItemView } from "@/components/item/item-view";
import { RegCtx, useMyRegistry } from "@/components/item/registry";
import { t, DocCtx } from "@/components/item/shared";

export default function Item() {
  const { id } = useParams<{ id: string }>();
  const [d, setD] = useState<ItemDetail | null | undefined>(undefined);
  const reg = useMyRegistry(decodeURIComponent(id));
  const [doc, setDoc] = useState<DocKind | null>(null);
  const pc = useIsPc();

  const [failed, setFailed] = useState(false);
  const [gate, setGate] = useState<402 | 429 | null>(null);
  const [needLogin, setNeedLogin] = useState(false);
  const fresh = useFresh(); // 지난번 자료를 먼저 그리고, 새 자료가 오면 다시 그림
  const seen = useRef<string | null>(null);
  const [tries, setTries] = useState(0);
  useEffect(() => {
    setFailed(false);
    setGate(null);
    setNeedLogin(false);
    fetchItem(decodeURIComponent(id))
      .then((x) => {
        setD(x);
        if (seen.current === x.item_id) return; // 새 자료로 다시 그린 것 — 본 기록은 한 번만
        seen.current = x.item_id;
        track("item_view", x.item_id);
        // 현황조사가 아직 없으면 서류 받기를 줄 세움(11/4) — 손님이 본 물건부터 「자료 기다림」이 채워짐
        if (!isOnbid(x) && !x.tags?.find((g) => g.label === "현황조사")?.ok) requestDocs(x.item_id);
        rememberItem(
          x.item_id,
          `${isOnbid(x) ? "공매" : x.court} ${x.case_no} · ${x.place} ${x.building ?? x.usage ?? ""}`,
        );
      })
      .catch((e: unknown) => {
        const g = gateStatus(e);
        if (g === 402 || g === 429) setGate(g);
        else if (g === 401)
          setNeedLogin(true); // 11/29: 로그인이 풀렸으면 오류 대신 로그인 화면
        else if (isNotFound(e)) setD(null);
        // 11/29: 배포 직후 · 막 로그인한 때의 한 번 실패는 1초 뒤 저절로 다시(그래도 안 되면 오류 화면)
        else if (tries === 0) setTimeout(() => setTries(1), 1000);
        else setFailed(true);
      });
  }, [id, tries, fresh]);

  if (gate && d === undefined)
    return (
      <main className="page">
        <PageHeader title="" back="history" />
        <GateBlock status={gate} itemId={decodeURIComponent(id)} />
      </main>
    );
  if (needLogin && d === undefined) return <NeedLogin title="" body={copy.needLogin.item} />;
  if (failed && d === undefined)
    return (
      <main className="page">
        <PageHeader title="" back="history" />
        <LoadError onRetry={() => setTries((n) => n + 1)} />
      </main>
    );
  if (d === undefined)
    return (
      <main className="page">
        <div className="topbar" />
        <SkDetail />
      </main>
    );
  if (d === null)
    return (
      <main className="page">
        <p className="sub p-24">{t.notFound}</p>
      </main>
    );
  if (isOnbid(d)) return <OnbidItem d={d as unknown as OnbidDetail} />; // 공매(10/28)
  // 휴대폰·PC 한 벌(11/8) — 배치만 pc 로 나눔
  return (
    <RegCtx.Provider value={reg}>
      <DocCtx.Provider value={setDoc}>
        <ItemView d={d} reg={reg} pc={pc} />
        {doc && <DocSheet id={d.item_id} kind={doc} onClose={() => setDoc(null)} />}
      </DocCtx.Provider>
    </RegCtx.Provider>
  );
}
