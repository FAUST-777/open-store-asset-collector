# 註冊 Windows 排程：每小時自動收一次店家素材
# 用法：在本資料夾按右鍵 →「用 PowerShell 執行」，或
#       powershell -ExecutionPolicy Bypass -File setup_schedule.ps1

$ErrorActionPreference = "Stop"

$here     = Split-Path -Parent $MyInvocation.MyCommand.Path
$taskName = "店家素材自動收集"

# 用 pythonw.exe 執行，排程跑的時候不會跳出黑色視窗
$python = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
if (-not $python) {
    $python = (Get-Command python.exe -ErrorAction SilentlyContinue).Source
}
if (-not $python) {
    throw "找不到 Python，請先安裝 Python 3.10 以上並勾選 Add to PATH。"
}

if (-not (Test-Path (Join-Path $here "token.json"))) {
    throw "還沒授權過。請先執行一次： python main.py --auth"
}

$action    = New-ScheduledTaskAction -Execute $python -Argument "main.py" -WorkingDirectory $here
$trigger   = New-ScheduledTaskTrigger -Once -At (Get-Date).Date.AddMinutes(5) `
                -RepetitionInterval (New-TimeSpan -Hours 1) -RepetitionDuration (New-TimeSpan -Days 3650)
$settings  = New-ScheduledTaskSettingsSet -StartWhenAvailable -DontStopIfGoingOnBatteries `
                -AllowStartIfOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 30)

$existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($existing) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    Write-Host "已移除舊的排程，重新建立中..."
}

Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings `
    -Description "每小時掃 Gmail 店家來信，把餐點圖片附件上傳到 Google Drive" | Out-Null

Write-Host ""
Write-Host "排程已建立：$taskName（每小時執行一次）" -ForegroundColor Green
Write-Host "要停用：工作排程器 → 找到「$taskName」→ 停用"
Write-Host "要立刻測一次：Start-ScheduledTask -TaskName '$taskName'"
