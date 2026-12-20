-- 12/20 12:41 대표님 「비밀번호 모르니 kbj… 를 관리자 계정으로 넣어줘」: kbjkwak@gmail.com 을 관리자(owner)로 다시 넣음.
-- 11/27(0088)에 뺀 까닭 — 이 계정으로 관리자 2단계 인증(OTP)을 하면 Supabase 가 그 계정의 다른 로그인(휴대폰)을 지움 — 은 대표님께 말씀드림.
-- futuregram7@gmail.com(owner)은 그대로 둠.
insert into app.admins (user_id, role)
select id, 'owner' from auth.users where email = 'kbjkwak@gmail.com'
on conflict (user_id) do update set role = excluded.role;
