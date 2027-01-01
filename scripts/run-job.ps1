# 옥스 수집·분석 실행기 — 작업 스케줄러가 부릅니다. 결과는 logs\ 에 남깁니다.
param([Parameter(Mandatory = $true)][ValidateSet('items', 'results', 'docs', 'analyze', 'notify', 'morning', 'daily', 'trades', 'redev', 'buildings', 'buildings_retry', 'onbid', 'onbid_first', 'watched', 'regions', 'slim', 'purge', 'photos', 'court_hourly')][string]$Job)
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
New-Item -ItemType Directory -Force -Path "$root\logs" | Out-Null
$log = "$root\logs\{0}_{1}.log" -f $Job, (Get-Date -Format 'yyyyMMdd_HHmm')
$env:PYTHONIOENCODING = 'utf-8'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8  # 창에 한글이 깨지지 않게(10/28)
$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
if (-not $uv) { $uv = "$env:USERPROFILE\.local\bin\uv.exe" }
$mod = @{ items = 'aucs_workers.collectors.court_items'; results = 'aucs_workers.collectors.court_results';
          docs = 'aucs_workers.collectors.court_docs --archive'; analyze = 'aucs_workers.jobs.analyze'; notify = 'aucs_workers.jobs.notify'; morning = 'aucs_workers.jobs.notify --morning'; daily = 'aucs_workers.jobs.daily'; trades = 'aucs_workers.collectors.trades --months 3'; redev = 'aucs_workers.collectors.redev'; buildings = 'aucs_workers.collectors.buildings --cap 3000'; buildings_retry = 'aucs_workers.collectors.buildings --retry-none --cap 3000'; onbid = 'aucs_workers.collectors.onbid'; onbid_first = 'aucs_workers.collectors.onbid --result-days 60'; watched = 'aucs_workers.jobs.watched'; regions = 'aucs_workers.collectors.regions'; slim = 'aucs_workers.jobs.slim'; purge = 'aucs_workers.jobs.purge'; photos = 'aucs_workers.collectors.court_docs --photos'; court_hourly = 'aucs_workers.jobs.court_hourly' }[$Job]
# 12/17 대표님 「PC 앞에서 명령 치지 않게」: 매시 차례 때 GitHub 새 코드를 스스로 받음(빨리 감기만 · 받은 코드가 안 읽히면 되돌림)
if ($Job -eq 'court_hourly') {
  $env:GIT_TERMINAL_PROMPT = '0'
  $before = (git rev-parse HEAD 2>$null)
  git pull --ff-only -q 2>$null | Out-Null
  $after = (git rev-parse HEAD 2>$null)
  if ($before -and $after -and $before -ne $after) {
    & $uv run python -c "import aucs_workers.jobs.court_hourly, aucs_workers.collectors.kapa_pdf, aucs_workers.pc_settings" *>> $log
    if ($LASTEXITCODE -ne 0) { git reset -q --hard $before; "새 코드가 안 읽혀 되돌림 ($after → $before)" | Tee-Object -FilePath $log -Append }
    else { "새 코드 받음 ($before → $after)" | Tee-Object -FilePath $log -Append }
  }
}
# 12/17: 이 PC 가 이 작업을 하는지 DB 설정(ops.pc_settings)으로 — off 면 모두 쉼, docs · kapa 는 매시 차례만
& $uv run python -m aucs_workers.pc_settings gate $Job *>> $log
if ($LASTEXITCODE -eq 3) { exit 0 }
$parts = $mod -split ' '
# 공매 처음 한 번: 받아 둔 DuckDB 입찰결과(5/4~9/2)를 먼저 옮긴 뒤 수집(10/28)
if ($Job -eq 'onbid_first') { & $uv run --with duckdb python tools/duckdb_export/export_onbid_results.py *>&1 | Tee-Object -FilePath $log }
& $uv run python -m @parts *>&1 | Tee-Object -FilePath $log -Append
if ($LASTEXITCODE -eq 75) { exit 75 }  # 12/31: 앞 차례가 도는 중이라 건너뜀(polite.BUSY_EXIT) — 알림창 없음
if ($LASTEXITCODE -ne 0) {
  Add-Type -AssemblyName System.Windows.Forms
  # 11/22: 아침 묶음은 끝까지 돌고 한 단계만 실패해도 여기로 옴 → 「멈췄습니다」 대신 무엇이 빠졌는지(다음 날 아침에 다시 돎)
  $fail = Get-Content $log -ErrorAction SilentlyContinue | Where-Object { $_ -match '^끝 · 실패: ' } | Select-Object -Last 1
  if ($fail) {
    $msg = "옥스 $Job 작업은 끝까지 돌았지만 실패한 단계가 있습니다.`n`n" + ($fail -replace '^끝 · 실패: ', '') + "`n`n다음 날 아침에 다시 받습니다. 로그: $log"
  } else {
    $msg = "옥스 $Job 작업이 멈췄습니다.`n`n로그: $log`n`n코워크에 알려 주세요."
  }
  [System.Windows.Forms.MessageBox]::Show($msg, '옥스 — 수집 확인') | Out-Null
}
