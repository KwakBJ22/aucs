# 3번 PC 설치(감정평가서 담당) — 12/15

회사 PC(`D:\개인\옥스`). 같은 DB 를 쓰고, 감정평가서 원본(KAPA)만 받음 — 2번 PC 와 사건을 반씩(2번 PC 0 · 3번 PC 1).
1번 PC 는 감정평가서를 받지 않음(12/15 대표님 「1번은 감평서 받지 말고 나머지」). 한쪽이 그날 3단계로 막히면 다른 쪽이 그 몫까지 받음.

1. Git · uv 설치(`winget install Git.Git`, `winget install astral-sh.uv`)
2. `D:\개인\옥스` 에서 `git clone https://github.com/KwakBJ22/aucs .` → `uv sync --all-packages`
3. 1번 PC 의 `.env` 를 USB 등으로 복사(인터넷에 올리지 말 것) → 맨 아래에 `AUCS_ROLE=kapa` 한 줄
4. PowerShell 로 `.\scripts\register-tasks-docs.ps1` (2번 PC 와 같은 파일 — 법원_매시 하나)

코드를 바꾼 뒤에는 2번 · 3번 PC 모두 `git pull`. 2번 PC 가 옛 코드면 3번 PC 몫까지 받아 겹침.
