"""모든 시험: 운영 DB 에 붙지 않음(12/27 — 시험이 가짜 주소를 운영 표에 남겼음).

.env 를 읽어도 이미 있는 환경변수는 안 덮으므로 빈 값이 남고, connect() 는 「DATABASE_URL 이 비어 있습니다」로 멈춤."""

import os

os.environ["DATABASE_URL"] = ""
