# 옥스 관리자 「다시 돌리기 요청」 확인 — 작업 스케줄러가 5분마다 부름(11/2). 요청이 없으면 몇 초 만에 끝남.
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
# 11/30 대표님 「작업해」: API 서버 깨워 두기 — Vercel 서버는 잠시 안 쓰면 잠들어 첫 손님이 5~6초 기다렸음
#   (Fluid compute 는 이미 켜져 있음 · 유료로 올려도 그대로). 5분마다 가장 가벼운 주소를 한 번 부름. 실패해도 아래는 그대로.
try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 20 -Uri 'https://api.aucs.co.kr/health' | Out-Null } catch { }
$env:PYTHONIOENCODING = 'utf-8'
$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
if (-not $uv) { $uv = "$env:USERPROFILE\.local\bin\uv.exe" }
& $uv run python -m aucs_workers.jobs.requests *>&1 | Out-File -Append -Encoding utf8 "$root\logs\requests.log"
