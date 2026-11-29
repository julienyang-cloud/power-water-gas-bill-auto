# schedule_task.ps1 - 管理 Windows 工作排程器（每兩個月自動整理水電瓦斯帳單）
# UTF-8 with BOM

param (
    [ValidateSet("Register", "Monthly", "Status", "Run", "Unregister", "Menu")]
    [string]$Action = "Menu",
    [int]$Day = 25,
    [string]$Time = "10:00"
)

$ErrorActionPreference = "Continue"
Set-Location -Path $PSScriptRoot

$TaskName = "BillAutomation_BiMonthly"
$BatchPath = Join-Path $PSScriptRoot "run_scheduled.bat"

function Show-Header {
    Write-Host "======================================================" -ForegroundColor Cyan
    Write-Host "  水電瓦斯帳單自動化 - Windows 工作排程管理" -ForegroundColor Cyan
    Write-Host "======================================================" -ForegroundColor Cyan
    Write-Host "工作名稱：$TaskName"
    Write-Host "執行腳本：$BatchPath"
    Write-Host ""
}

function Register-BiMonthlyTask {
    param([int]$DayOfMonth, [string]$StartTime)
    Write-Host "正在設定「每兩個月自動整理」排程（每月 $DayOfMonth 號 $StartTime，間隔 2 個月）..." -ForegroundColor Yellow
    
    # 使用 schtasks.exe 建立每兩個月執行的排程（陣列傳參，避免 Invoke-Expression）
    $taskRun = '"' + $BatchPath + '"'
    $schtasksArgs = @(
        "/Create", "/F",
        "/TN", $TaskName,
        "/TR", $taskRun,
        "/SC", "MONTHLY",
        "/MO", "2",
        "/D", "$DayOfMonth",
        "/ST", $StartTime
    )
    & schtasks.exe @schtasksArgs
    
    if ($LASTEXITCODE -eq 0) {
        Write-Host ""
        Write-Host "✓ 成功建立工作排程！" -ForegroundColor Green
        Write-Host "  排程頻率：每 2 個月"
        Write-Host "  執行日期：每月 $DayOfMonth 號"
        Write-Host "  執行時間：$StartTime"
        Write-Host "  日誌路徑：logs\scheduled_run.log"
    } else {
        Write-Host "✗ 建立排程失敗，請確認權限或時間格式。" -ForegroundColor Red
    }
}

function Register-MonthlyTask {
    param([int]$DayOfMonth, [string]$StartTime)
    Write-Host "正在設定「每月自動整理」排程（每月 $DayOfMonth 號 $StartTime）..." -ForegroundColor Yellow
    Write-Host "說明：台灣水電單雙月出帳不同，每月檢查可自動整理到期的雙月帳單。" -ForegroundColor Gray
    
    $taskRun = '"' + $BatchPath + '"'
    $schtasksArgs = @(
        "/Create", "/F",
        "/TN", $TaskName,
        "/TR", $taskRun,
        "/SC", "MONTHLY",
        "/D", "$DayOfMonth",
        "/ST", $StartTime
    )
    & schtasks.exe @schtasksArgs
    
    if ($LASTEXITCODE -eq 0) {
        Write-Host ""
        Write-Host "✓ 成功建立工作排程！" -ForegroundColor Green
        Write-Host "  排程頻率：每月一次（自動處理各月份寄達之水電瓦斯帳單）"
        Write-Host "  執行日期：每月 $DayOfMonth 號"
        Write-Host "  執行時間：$StartTime"
        Write-Host "  日誌路徑：logs\scheduled_run.log"
    } else {
        Write-Host "✗ 建立排程失敗，請確認權限或時間格式。" -ForegroundColor Red
    }
}

function Get-TaskStatus {
    Write-Host "查詢排程狀態..." -ForegroundColor Yellow
    $res = schtasks /Query /TN "$TaskName" /FO LIST /V 2>&1
    if ($LASTEXITCODE -eq 0) {
        $res | Select-String -Pattern "工作名稱|下次執行時間|上次執行時間|上次結果|狀態|排程類型|要執行的工作" | ForEach-Object {
            Write-Host "  $_" -ForegroundColor Green
        }
    } else {
        Write-Host "目前未建立排程「$TaskName」。" -ForegroundColor Gray
    }
}

function Run-TaskNow {
    Write-Host "立即手動觸發排程執行..." -ForegroundColor Yellow
    schtasks /Run /TN "$TaskName"
    if ($LASTEXITCODE -eq 0) {
        Write-Host "已觸發背景執行。請查看 logs\scheduled_run.log 追蹤進度。" -ForegroundColor Green
    } else {
        Write-Host "觸發失敗，請先確認排程是否已建立。" -ForegroundColor Red
    }
}

function Unregister-Task {
    Write-Host "正在移除排程「$TaskName」..." -ForegroundColor Yellow
    schtasks /Delete /F /TN "$TaskName" 2>$null
    if ($LASTEXITCODE -eq 0) {
        Write-Host "✓ 已成功移除排程。" -ForegroundColor Green
    } else {
        Write-Host "排程不存在或已被移除。" -ForegroundColor Gray
    }
}

Show-Header

if ($Action -eq "Register") {
    Register-BiMonthlyTask -DayOfMonth $Day -StartTime $Time
    exit $LASTEXITCODE
} elseif ($Action -eq "Monthly") {
    Register-MonthlyTask -DayOfMonth $Day -StartTime $Time
    exit $LASTEXITCODE
} elseif ($Action -eq "Status") {
    Get-TaskStatus
    exit 0
} elseif ($Action -eq "Run") {
    Run-TaskNow
    exit $LASTEXITCODE
} elseif ($Action -eq "Unregister") {
    Unregister-Task
    exit 0
}

# 互動式選單
while ($true) {
    Write-Host "請選擇操作項目：" -ForegroundColor Yellow
    Write-Host "  [1] 建立「每兩個月 25 號」自動整理排程（推薦）"
    Write-Host "  [2] 建立「每月 25 號」自動整理排程（涵蓋單雙月不同帳單）"
    Write-Host "  [3] 檢查排程狀態與下次執行時間"
    Write-Host "  [4] 立即手動測試執行一次"
    Write-Host "  [5] 移除排程"
    Write-Host "  [0] 離開"
    Write-Host ""
    $choice = Read-Host "請輸入選項 (0-5)"

    switch ($choice) {
        "1" {
            Register-BiMonthlyTask -DayOfMonth $Day -StartTime $Time
            Write-Host ""
            Get-TaskStatus
            break
        }
        "2" {
            Register-MonthlyTask -DayOfMonth $Day -StartTime $Time
            Write-Host ""
            Get-TaskStatus
            break
        }
        "3" {
            Get-TaskStatus
            break
        }
        "4" {
            Run-TaskNow
            break
        }
        "5" {
            Unregister-Task
            break
        }
        "0" {
            exit 0
        }
        default {
            Write-Host "無效選項，請重新輸入。" -ForegroundColor Red
        }
    }
    Write-Host ""
}
