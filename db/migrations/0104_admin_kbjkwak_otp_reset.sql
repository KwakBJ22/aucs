-- 12/20 12:46 대표님: kbjkwak@gmail.com 의 OTP(11/2 등록)가 휴대폰 OTP 앱에 없음
-- (앱에는 「aucs.co.kr: futuregram7@gmail.com」 · 「vercel: kbjkwak@gmail.com」만 — 둘 다 이 계정 옥스 OTP 아님).
-- 옛 등록을 지워, 다음에 관리자 화면을 열면 QR 이 새로 떠 다시 등록하게 함(gate.tsx 가 등록된 것이 없으면 새로 만듦).
delete from auth.mfa_factors
where user_id = (select id from auth.users where email = 'kbjkwak@gmail.com');
