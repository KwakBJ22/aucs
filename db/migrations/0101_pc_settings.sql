-- 0101 수집 PC 설정(12/17 대표님 「매번 내가 PC 앞에서 명령 치지 않고 서버에 올려 두고」):
--   PC 마다 한 줄 — 맡을 일 · 감정평가서 켬/끔 · 하루 건수 · 시작/끝 시각. 수집기는 매시 차례마다 자기 PC 이름(hostname)으로 읽음.
--   처음 보는 PC 는 role 없이 한 줄이 저절로 생김(last_seen_at) — 그때는 예전처럼 .env · setx 값대로 돎.
--   role: main(아침 묶음 · 매시 서류 · 공시가격 …) · docs(명세서 · 전국 목록 · 서류 보관) · kapa(감정평가서만) · off(아무것도 안 함)
create table if not exists ops.pc_settings (
  hostname text primary key,               -- socket.gethostname() 소문자
  pc smallint check (pc in (1, 2, 3)),     -- 대표님이 부르는 번호
  role text check (role in ('main', 'docs', 'kapa', 'off')),
  kapa_on boolean not null default false,  -- 감정평가서 받기
  kapa_cap int check (kapa_cap between 1 and 300),  -- 하루 건수(없으면 단계 100 → 130 …)
  kapa_start text check (kapa_start ~ '^\d{2}:\d{2}$'),  -- 예 08:30 (없으면 7:10)
  kapa_end text check (kapa_end ~ '^\d{2}:\d{2}$'),      -- 예 16:00 (없으면 끝 없음)
  note text,
  last_seen_at timestamptz,                -- PC 가 마지막으로 읽은 때
  last_rev text,                           -- 그때 PC 의 코드(git 커밋)
  updated_at timestamptz not null default now()
);

alter table ops.pc_settings enable row level security;  -- 손님 쪽(anon · authenticated)에서는 못 봄 — 수집 PC · 관리자 서버만(서비스 키 · DB 직접)

-- 1번(desktop-a9u3gt4)은 12/17 대표님 「1번은 아무것도 받지 마」
insert into ops.pc_settings (hostname, pc, role, kapa_on, note)
values ('desktop-a9u3gt4', 1, 'off', false, '들고 다님 · D:\Auction\auction-platform')
on conflict (hostname) do nothing;
