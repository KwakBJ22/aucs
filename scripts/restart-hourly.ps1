# 옥스 매시 차례 깨끗이 다시 시작(12/21 대표님 — Stop-ScheduledTask 만으로는 python · uv 가 남고 court_hourly.lock 도 남아 새 차례가 「이미 돌고 있음」으로 끝났음)
# 쓰는 법:  powershell -File scripts\restart-hourly.ps1
# 하는 일: ① 법원_매시 작업 멈춤 ② 잠금 파일(logs\court_hourly.lock)의 PID 와 court_hourly 가 부른 프로세스를 자식까지 모두 끔
#          ③ 다 꺼진 것을 확인한 뒤에만 잠금을 지움 ④ 법원_매시 다시 시작. 다른 매시 · 요청 작업의 프로세스는 건드리지 않음.
# 주의: 이 차례가 띄운 감정평가서 창(kapa_pdf)도 같이 꺼짐 — 다시 시작하면 설정대로 새로 뜸.
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent $PSScriptRoot
$lock = Join-Path $root 'logs\court_hourly.lock'
$tp = '\Aucs\'; $tn = '법원_매시'

Stop-ScheduledTask -TaskPath $tp -TaskName $tn -ErrorAction SilentlyContinue

# 이 차례의 뿌리: 잠금의 PID + 명령줄에 court_hourly 가 들어 있는 python · uv · run-job(다른 작업은 이름이 달라 안 걸림)
$roots = New-Object System.Collections.Generic.HashSet[int]
if (Test-Path $lock) {
  $txt = (Get-Content $lock -Raw -ErrorAction SilentlyContinue)
  if ($txt -and $txt.Trim() -match '^\d+$') { [void]$roots.Add([int]$txt.Trim()) }
  else { Write-Host "잠금 내용이 PID 모양이 아님: [$txt] — 명령줄로만 찾음" }
}
$self = $PID
Get-CimInstance Win32_Process | Where-Object {
  $_.ProcessId -ne $self -and $_.CommandLine -match 'court_hourly' -and $_.CommandLine -notmatch 'restart-hourly'
} | ForEach-Object { [void]$roots.Add([int]$_.ProcessId) }

foreach ($id in $roots) {
  if (Get-Process -Id $id -ErrorAction SilentlyContinue) {
    Write-Host "끔: PID $id (자식까지)"
    & taskkill /PID $id /T /F | Out-Null
  }
}

# 다 꺼졌는지 — 5초까지 기다려 봄
$left = @()
for ($i = 0; $i -lt 10; $i++) {
  $left = @($roots | Where-Object { Get-Process -Id $_ -ErrorAction SilentlyContinue })
  if ($left.Count -eq 0) { break }
  Start-Sleep -Milliseconds 500
}
if ($left.Count -gt 0) {
  Write-Host "아직 살아 있음: $($left -join ', ') — 잠금을 지우지 않고 멈춤. 작업 관리자에서 확인해 주세요."
  exit 1
}
if (Test-Path $lock) { Remove-Item $lock -Force; Write-Host '잠금 지움' }
Start-ScheduledTask -TaskPath $tp -TaskName $tn
Write-Host '법원_매시 다시 시작함'
