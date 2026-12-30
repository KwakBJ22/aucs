import { apiBaseUrl } from "./client";

// 관리자 주소 호출(11/2): 옥스 로그인 토큰으로. 권한이 없으면 "denied", 2단계 인증 전이면 "mfa".
export type Role = "owner" | "operator" | "viewer";
export type JobRun = {
  job_id: string;
  name_ko: string;
  status: string;
  item_count: number | null;
  started_at: string;
  finished_at: string | null;
  message?: string | null;
};
// 「오늘」(11/14): 하실 일 → 수집·분석 → 서비스 현황 → DB
export type Todo = { key: string; text: string; go: string; red?: boolean; ack_job?: string };
export type Today = {
  todo: Todo[];
  collect: {
    morning: JobRun[];
    morning_total: number;
    hourly: JobRun | null;
    picks: { at: string | null; stale: boolean };
  };
  service: {
    items: number;
    new_users: number;
    devices: number;
    views: number;
    errors: number;
    academy: { users: number; lessons: number };
  };
  // 유료 전환 가늠(11/12): 관심 담은 진행 물건 중 서류가 찬 수
  fill?: {
    members: number;
    uploaders: number;
    week: number;
    watched: number;
    registry: number;
    appraisal: number;
  };
  db: { used: number; limit: number };
  backup: { at: string; status: string; message: string | null } | null;
  restore: { at: string; status: string } | null;
};
export type JobRow = JobRun & { days: { day: string; s: "ok" | "bad" | "run" }[] };
export type JobReq = {
  req_id: number;
  job_key: string;
  requested_at: string;
  status: string;
  message: string | null;
};
export type Jobs = {
  jobs: JobRow[];
  requests: JobReq[];
  first_day: string;
  requestable: Record<string, string>;
};
// 11/29: 작업 · 수집 맨 위 — 밀린 자료(남은 양 · 24시간 받은 양) · PC 상태 · 최근 법원 막힘
export type Collect = {
  backlog: { key: string; left: number; got: number | null }[];
  pc1_at: string | null;
  pc2_at: string | null;
  pc2_late_min: number;
  block: { started_at: string; job_id: string; message: string } | null;
};
// 11/29: 수집 보고 — 1번 PC 가 매일 아침(어제 받은 것 · 오늘 받을 것) · 밤(오늘 받은 것)에 씀
// 12/28: 수집 상태표 — PC 마다 한 줄(뷰 ops.collect_status)
export type PcStatus = {
  hostname: string;
  pc: number | null;
  role: string | null;
  kapa_on_today: boolean;
  docs_on: boolean;
  last_seen_at: string | null;
  last_rev: string | null;
  last_ip: string | null;
  level: number;
  blocked_today: boolean;
  req_today: number;
  peak_min: number;
  warn_hotspot_ip: boolean;
  warn_same_ip: boolean;
  kapa_today: number | null;
  kapa_3day: number | null;
  kapa_cap: number | null;
  kapa_state: string;
  queue_n: number | null;
  queue_mb: number | string | null;
  ssid: string | null;
  is_hotspot: boolean | null;
  ocr_left: number | null;
  state_at: string | null;
  // 이주 0108: 오늘 더 받을 수 있는 수 · 상태 값 나이(분) · 지난 값인지
  kapa_left?: number | null;
  state_age?: number | null;
  stale?: boolean;
};
export type CollectReport = {
  day: string;
  kind: "morning" | "night";
  created_at: string;
  body: { title: string; at: string; sections: { head: string; lines: string[] }[] };
};
export type ErrorRow = {
  side: string;
  message: string;
  n: number;
  devices: number;
  last_at: string;
  path: string | null;
  stack: string | null;
};
export type Review = {
  total: { reports: number; fields: number; signals: number };
  reports: {
    report_id: number;
    item_id: string;
    section: string;
    note: string;
    created_at: string;
    address: string | null;
    sale_date: string | null;
  }[];
  fields: {
    field_id: number;
    case_id: string;
    doc_kind: string;
    field: string;
    value: unknown;
    raw_text: string | null;
    sale_date: string | null;
  }[];
  signals: {
    signal_id: number;
    item_id: string;
    rule_id: string;
    level: string;
    title: string;
    sale_date: string;
    address: string | null;
  }[];
};
export type UserRow = {
  user_id: string;
  email: string;
  nickname: string | null;
  created_at: string;
  last_sign_in_at: string | null;
  last_seen: string | null;
  provider: string;
  confirmed: boolean;
  plan: string | null; // 관리자가 준 이용권
  paid_plan: string | null; // 결제한 이용권
  paid_until: string | null;
  watch_n: number;
  limited: boolean;
  admin_role: Role | null;
};
export type UserPage = { rows: UserRow[]; more: boolean };
export type MemberFilter = "all" | "paid" | "limited" | "admin" | "away";
export type MemberSort = "joined" | "login";
export type MemberSummary = {
  total: number;
  today: number;
  week_new: number;
  active7: number;
  away: number;
  paid: number;
  limited: number;
  admin: number;
};
export type Inquiry = {
  inquiry_id: number;
  user_id?: string | null;
  email?: string;
  body: string;
  answer: string | null;
  created_at: string;
  answered_at: string | null;
};
export type UserDetail = UserRow & {
  email_confirmed_at: string | null;
  interest_regions: string[] | null;
  purpose: string | null;
  cash_krw: number | null;
  homes: number | null;
  first_time: boolean | null;
  profile_at: string | null;
  login_n: number;
  view_n: number;
  academy_n: number;
  push_n: number;
  card: string | null;
  payments: {
    payment_id: number;
    plan: string;
    period: string;
    amount_krw: number;
    refunded_krw: number;
    points_used: number;
    status: string;
    auto_renew: boolean;
    renew_fails: number;
    method_note: string | null;
    paid_at: string | null;
    valid_from: string;
    valid_to: string;
  }[];
  ledger: { delta: number; reason: string; item_id: string | null; created_at: string }[];
  events: { at: string; kind: string; path: string | null; item_id: string | null }[];
  search_n: number;
  noti_n: number;
  bid_n: number;
  registry_n: number;
  mock_n: number;
  limit_reason: string | null;
  points: number;
  grants: { plan: string; until_date: string; reason: string; created_at: string }[];
  inquiries: Inquiry[];
};
export type RefundReq = {
  request_id: number;
  payment_id: number;
  estimate_krw: number;
  reason: string | null;
  created_at: string;
  plan: string;
  period: string;
  amount_krw: number;
  paid_at: string;
  order_id: string | null;
  email: string;
};
export type Notice = {
  notice_id: number;
  title: string;
  body: string;
  start_at: string;
  end_at: string | null;
  pinned: boolean;
};
export type Flag = { flag_key: string; enabled: boolean; note: string | null };
export type RuleRow = {
  rule_key: string;
  valid_from: string;
  valid_to: string | null;
  value: unknown;
  basis: string;
  reviewed_at: string | null;
};
export type DongAlias = {
  sido: string;
  city: string;
  old_name: string;
  new_name: string;
  changed_on: string | null;
};
export type AdminRow = { user_id: string; email: string; role: Role; added_at: string };
export type AuditRow = {
  audit_id: number;
  at: string;
  action: string;
  target: string;
  actor: string;
  note: string | null;
};

export class AdminError extends Error {
  constructor(
    public status: number,
    public detail: string,
  ) {
    super(detail);
  }
}

async function call<T>(token: string, path: string, method = "GET", body?: unknown): Promise<T> {
  const res = await fetch(`${apiBaseUrl}/admin${path}`, {
    method,
    headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store",
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      detail = ((await res.json()) as { detail?: string }).detail ?? detail;
    } catch {
      /* 내용 없음 */
    }
    if (res.status === 403 && detail === "mfa") throw new AdminError(403, "mfa");
    if (res.status === 401 || (res.status === 403 && detail === "관리자 권한이 없습니다"))
      throw new AdminError(res.status, "denied");
    throw new AdminError(res.status, detail);
  }
  return (await res.json()) as T;
}

const enc = encodeURIComponent;
export type Metrics = {
  devices: number;
  started: number;
  viewed: number;
  watched: number;
  calc: number;
  first_item_sec: number | null;
  cohort: number;
  returned: number;
};
export type Stats = {
  weeks: {
    wk: string;
    devices: number;
    views: number;
    watched: number;
    calc: number;
    new_users: number;
  }[];
  top: {
    item_id: string;
    views: number;
    devices: number;
    address: string | null;
    sale_date: string | null;
  }[];
};
// 낙찰가 예측(11/21) — API services/admin_predict.screen
export type PredictFactor = {
  u: "apt" | "villa";
  key: string;
  name: string;
  n: number;
  n_without: number;
  effect: number; // 같은 종류 · 같은 유찰 묶음 가운데 값과의 차이(%p)
  ratio: number; // 낙찰가 ÷ 시세(%) 가운데 값
  by_month: Record<string, number | null>;
  enough: boolean;
  steady: boolean;
  wrong_way: boolean;
  examples: { item_id: string; address: string | null; sale_date: string; ratio: number }[];
};
// 한 칸의 성적(현행 또는 그림자). n 만 있으면 비어 있음
export type PredictCell = {
  n: number;
  inside?: number;
  below?: number;
  above?: number;
  mid_err?: number;
};
export type PredictSplit = {
  kind: string;
  g: number; // 유찰 묶음 1 · 2 · 3(회 이상)
  n: number;
  few: boolean;
} & Partial<Omit<PredictCell, "n">>;
export type ShadowRow = {
  month: string;
  kind: string; // 종류 이름 또는 「전체」
  excluded: number;
  current: PredictCell;
  shadow: PredictCell;
};
export type PredictScreen = {
  score_split: PredictSplit[];
  shadow_market: { rows: ShadowRow[]; pool_min: number; pool_days: number };
  kept: { month: string; sold: number; failed: number; sold_market: number }[];
  score: { month: string; n: number; inside: number; below: number; above: number }[];
  misses: {
    sale_date: string;
    court: string;
    case_no: string;
    item_id: string | null;
    usage_name: string | null;
    address: string | null;
    sale_rate: number;
    p25: number;
    p75: number;
  }[];
  months: string[];
  sample: Partial<Record<"apt" | "villa", number>>;
  rule: { min_side: number; min_month: number; months: number };
  factors: PredictFactor[];
};
export type Screens = {
  jobs: {
    jobs: Jobs;
    errors: ErrorRow[];
    collect: Collect | null;
    reports?: CollectReport[];
    pcs?: PcStatus[];
  };
  review: {
    review: Review;
    hidden: { item_id: string; address: string | null; sale_date: string | null }[];
  };
  members: {
    users: UserPage;
    summary: MemberSummary;
    inquiries: Inquiry[];
    refunds: RefundReq[];
  };
  stats: { status: { metrics?: Metrics }; stats: Stats };
  plans: PlansScreen;
  predict: PredictScreen;
  settings: {
    rules: RuleRow[];
    flags: Flag[];
    dongs: DongAlias[];
    admins: AdminRow[];
    audit: AuditRow[];
  };
};
export type Target = { kind: "all" | "region" | "paid" | "free"; regions?: string[] };
export type Broadcast = {
  bc_id: number;
  title: string;
  body: string;
  link: string | null;
  target: Target;
  send_at: string;
  status: string;
  sent_n: number | null;
  sent_at: string | null;
};
export type PlansScreen = {
  prices: Record<string, { month?: number; year?: number; one?: number }>;
  price_rows: { valid_from: string; basis: string; reviewed_at: string | null }[];
  plans: Record<string, { grant?: number; paid?: number }>;
  payments: {
    payment_id: number;
    plan: string;
    period: string;
    amount_krw: number;
    refunded_krw: number;
    points_used: number;
    status: string;
    paid_at: string;
    email: string;
  }[];
  month: { krw: number; n: number };
  points: { earned: number; spent: number; left: number; people: number };
  uploads: { kind: string; status: string; n: number; pts: number }[];
  top: { user_id: string; email: string; earned: number; n: number }[];
  ledger: {
    entry_id: number;
    delta: number;
    reason: string;
    item_id: string | null;
    created_at: string;
    email: string;
  }[];
  orders: {
    order_id: string;
    order_name: string;
    amount_krw: number;
    method: string | null;
    status: string;
    fail_msg: string | null;
    created_at: string;
    email: string;
  }[];
  renew_failed: {
    payment_id: number;
    plan: string;
    valid_to: string;
    renew_fails: number;
    email: string;
  }[];
};
export type PointReview = {
  contrib_id: number;
  item_id: string;
  case_id: string;
  created_at: string;
};

// 포인트 벌기 확인용 원본(잠긴 보관함이라 서버가 대신 받아 줌, 11/12) — 새 창에서 열 수 있게 파일 주소로
export async function pointReviewPdf(token: string, id: number): Promise<string> {
  const res = await fetch(`${apiBaseUrl}/admin/points/review/${id}/pdf`, {
    headers: { Authorization: `Bearer ${token}` },
    cache: "no-store",
  });
  if (!res.ok) throw new AdminError(res.status, `HTTP ${res.status}`);
  return URL.createObjectURL(await res.blob());
}

// 서류 올리기(11/18): 사건번호로 찾은 물건
export type CaseItem = {
  item_id: string;
  court: string;
  case_no: string;
  item_no: number | null;
  address: string | null;
  usage: string | null;
  sale_date: string | null;
};

// 명세서 올리기(11/27): 지난 물건 중 매각물건명세서 원본이 없는 것
export type SpecItem = {
  item_id: string;
  court: string;
  case_no: string;
  item_no: number | null;
  address: string | null;
  usage: string | null;
  sale_date: string | null;
  spec: "court" | "upload" | null;
  spec_rows: number;
};
export type SpecSaved = { ok: boolean; why?: string; rows: number; none?: boolean; pages?: number };

async function uploadSpec(token: string, itemId: string, file: File): Promise<SpecSaved> {
  const fd = new FormData();
  fd.append("file", file);
  const res = await fetch(`${apiBaseUrl}/admin/spec-items/${encodeURIComponent(itemId)}`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
    body: fd,
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      detail = ((await res.json()) as { detail?: string }).detail ?? detail;
    } catch {
      /* 내용 없음 */
    }
    throw new AdminError(res.status, detail);
  }
  return (await res.json()) as SpecSaved;
}

export const adminApi = {
  specItems: (t: string, q: string, offset = 0) =>
    call<{ rows: SpecItem[]; total: number }>(
      t,
      `/spec-items?q=${encodeURIComponent(q)}&offset=${offset}`,
    ),
  uploadSpec,
  pointReviews: (t: string) => call<PointReview[]>(t, "/points/review"),
  decidePoint: (t: string, id: number, ok: boolean) =>
    call(t, `/points/review/${id}`, "PUT", { ok }),
  // 메뉴 한 화면 자료 한 번에(11/3 — 예전 메뉴마다 2~5번)
  screen: <K extends keyof Screens>(t: string, menu: K, days?: number) =>
    call<Screens[K]>(t, `/screen/${menu}${days ? `?days=${days}` : ""}`),
  stats: (t: string, days: number) => call<Stats>(t, `/stats?days=${days}`),
  status: (t: string) => call<{ metrics?: Metrics }>(t, "/status"),
  me: (t: string) => call<{ role: Role; mfa: boolean }>(t, "/me"),
  today: (t: string) => call<Today>(t, "/today"),
  jobs: (t: string) => call<Jobs>(t, "/jobs"),
  caseItems: (t: string, q: string) =>
    call<CaseItem[]>(t, `/case-items?q=${encodeURIComponent(q)}`),
  ackJob: (t: string, job_id: string) => call(t, `/jobs/${enc(job_id)}/ack`, "POST"),
  requestJob: (t: string, job_key: string) =>
    call<{ req_id: number; dup: boolean }>(t, "/job-requests", "POST", { job_key }),
  errors: (t: string) => call<ErrorRow[]>(t, "/errors"),
  errorFixed: (t: string, side: string, message: string) =>
    call(t, "/errors/fixed", "POST", { side, message }),
  review: (t: string) => call<Review>(t, "/review"),
  closeReport: (t: string, id: number, status: "fixed" | "rejected") =>
    call(t, `/reports/${id}`, "PUT", { status }),
  checkField: (t: string, id: number, value?: unknown) =>
    call(t, `/fields/${id}`, "PUT", { value: value ?? null }),
  decideSignal: (t: string, item_id: string, rule_id: string, status: "확정" | "없음") =>
    call(t, "/signals", "PUT", { item_id, rule_id, status }),
  hide: (t: string, id: string, hidden: boolean, reason?: string) =>
    call(t, `/items/${enc(id)}/hide`, "PUT", { hidden, reason: reason ?? null }),
  hidden: (t: string) =>
    call<{ item_id: string; address: string | null; sale_date: string | null }[]>(
      t,
      "/items/hidden",
    ),
  refunds: (t: string) => call<RefundReq[]>(t, "/refunds"),
  decideRefund: (t: string, id: number, ok: boolean, answer: string, amount_krw?: number) =>
    call(t, `/refunds/${id}`, "PUT", { ok, answer, amount_krw: amount_krw ?? null }),
  users: (t: string, q: string, f: MemberFilter = "all", sort: MemberSort = "joined", offset = 0) =>
    call<UserPage>(t, `/users?q=${enc(q)}&f=${f}&sort=${sort}&offset=${offset}`),
  user: (t: string, id: string) => call<UserDetail>(t, `/users/${id}`),
  revealEmail: (t: string, id: string) => call<{ email: string }>(t, `/users/${id}/email`, "POST"),
  grant: (t: string, id: string, plan: string, days: number, reason: string) =>
    call(t, `/users/${id}/grants`, "POST", { plan, days, reason }),
  points: (t: string, id: string, delta: number, reason: string) =>
    call<{ balance: number; delta: number }>(t, `/users/${id}/points`, "POST", { delta, reason }),
  limit: (t: string, id: string, reason: string | null) =>
    call(t, `/users/${id}/limit`, "PUT", { reason }),
  inquiries: (t: string, all = false) => call<Inquiry[]>(t, `/inquiries${all ? "?all=true" : ""}`),
  answer: (t: string, id: number, answer: string) => call(t, `/inquiries/${id}`, "PUT", { answer }),
  notices: (t: string) => call<Notice[]>(t, "/notices"),
  saveNotice: (t: string, n: Partial<Notice> & { title: string }, id?: number) =>
    call<Notice>(t, id ? `/notices/${id}` : "/notices", id ? "PUT" : "POST", n),
  endNotice: (t: string, id: number) => call(t, `/notices/${id}/end`, "POST"),
  broadcasts: (t: string) => call<Broadcast[]>(t, "/broadcasts"),
  bcPreview: (t: string, target: Target) =>
    call<{ users: number; push: number }>(t, "/broadcasts/preview", "POST", target),
  bcSend: (
    t: string,
    b: { title: string; body: string; link: string | null; target: Target; send_at: string | null },
  ) => call<{ bc_id: number; users: number }>(t, "/broadcasts", "POST", b),
  bcCancel: (t: string, id: number) => call(t, `/broadcasts/${id}/cancel`, "POST"),
  flags: (t: string) => call<Flag[]>(t, "/flags"),
  setFlag: (t: string, key: string, enabled: boolean) =>
    call<Flag>(t, `/flags/${enc(key)}`, "PUT", { enabled }),
  rules: (t: string) => call<RuleRow[]>(t, "/rule-tables"),
  newRule: (t: string, key: string, valid_from: string, value: unknown, basis: string) =>
    call(t, `/rule-tables/${enc(key)}`, "POST", { valid_from, value, basis }),
  ruleReviewed: (t: string, key: string, from: string) =>
    call(t, `/rule-tables/${enc(key)}/${from}/reviewed`, "POST"),
  dongAlias: (t: string) => call<DongAlias[]>(t, "/dong-alias"),
  addDong: (t: string, d: DongAlias) => call(t, "/dong-alias", "POST", d),
  admins: (t: string) => call<AdminRow[]>(t, "/admins"),
  addAdmin: (t: string, email: string, role: Role) => call(t, "/admins", "POST", { email, role }),
  removeAdmin: (t: string, id: string) => call(t, `/admins/${id}`, "DELETE"),
  audit: (t: string) => call<AuditRow[]>(t, "/audit"),
};

export function formatBytes(n: number): string {
  return `${Math.round(n / 1024 / 1024)}MB`;
}

export const can = (role: Role, need: Role) =>
  ({ viewer: 1, operator: 2, owner: 3 })[role] >= { viewer: 1, operator: 2, owner: 3 }[need];
