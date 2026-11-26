# 建立 Python 3.11 虛擬環境並安裝套件
# 使用方式：在 PowerShell 執行  .\setup_env.ps1

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

Write-Host "=== 1. 尋找 Python 3.11 / 3.12 ===" -ForegroundColor Cyan

$pythonExe = $null
$pythonArgs = @()

if (Get-Command py -ErrorAction SilentlyContinue) {
    $detected = & py -3.11 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
    if ($detected -eq "3.11") {
        $pythonExe = "py"
        $pythonArgs = @("-3.11")
    }
}

if (-not $pythonExe -and (Get-Command python -ErrorAction SilentlyContinue)) {
    $detected = & python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
    if ($detected -in @("3.11", "3.12")) {
        $pythonExe = "python"
    }
}

if (-not $pythonExe) {
    Write-Host ""
    Write-Host "找不到 Python 3.11 / 3.12。" -ForegroundColor Red
    Write-Host "請先安裝（不影響現有的 Python 3.15）：" -ForegroundColor Yellow
    Write-Host "  winget install Python.Python.3.11"
    Write-Host "安裝後重新開啟 PowerShell 再執行本腳本。"
    exit 1
}

Write-Host "使用：$pythonExe $($pythonArgs -join ' ')"

Write-Host ""
Write-Host "=== 2. 建立虛擬環境 .venv ===" -ForegroundColor Cyan
$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $venvPython)) {
    & $pythonExe @pythonArgs -m venv .venv
    if ($LASTEXITCODE -ne 0) {
        Write-Host "建立虛擬環境失敗。" -ForegroundColor Red
        exit 1
    }
}

# 防毒或背景掃描偶爾會暫時鎖住剛寫入的檔案（WinError 32），自動重試即可
function Invoke-Pip {
    param(
        [string[]]$Arguments,
        [int]$Retries = 3
    )
    for ($attempt = 1; $attempt -le $Retries; $attempt++) {
        & $venvPython -m pip @Arguments
        if ($LASTEXITCODE -eq 0) {
            return $true
        }
        if ($attempt -lt $Retries) {
            Write-Warning "pip 失敗（第 $attempt 次），10 秒後重試…"
            Start-Sleep -Seconds 10
        }
    }
    return $false
}

if (-not (Invoke-Pip -Arguments @("install", "--upgrade", "pip"))) {
    Write-Host "pip 升級失敗。" -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "=== 3. 安裝主要套件 ===" -ForegroundColor Cyan
$corePackages = @(
    "google-api-python-client",
    "google-auth-oauthlib",
    "gspread",
    "python-dotenv",
    "keyring",
    "pikepdf",
    "pdfplumber",
    "pymupdf"
)
if (-not (Invoke-Pip -Arguments (@("install") + $corePackages))) {
    Write-Host "主要套件安裝失敗，請檢查網路或 Python 版本。" -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "=== 4. 安裝 PaddleOCR（掃描件備援，可選） ===" -ForegroundColor Cyan
if (-not (Invoke-Pip -Arguments @("install", "paddlepaddle", "paddleocr") -Retries 2)) {
    Write-Warning "PaddleOCR 安裝失敗。文字型 PDF 仍可正常處理，只有掃描件無法 OCR。"
}

Write-Host ""
Write-Host "=== 5. 建立 .env ===" -ForegroundColor Cyan
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "已從 .env.example 建立 .env，請填入 PDF_PASSWORDS、GOOGLE_SHEET_ID 等設定。" -ForegroundColor Yellow
} else {
    Write-Host ".env 已存在，未覆寫。"
}

Write-Host ""
Write-Host "=== 6. 環境檢查 ===" -ForegroundColor Cyan
& $venvPython check_env.py

Write-Host ""
Write-Host "完成。後續請使用：" -ForegroundColor Green
Write-Host "  .\.venv\Scripts\python.exe check_env.py"
Write-Host "  .\.venv\Scripts\python.exe test_local.py"
Write-Host "  .\.venv\Scripts\python.exe main.py --dry-run"
Write-Host "  （若要用 activate，請在 CMD 執行 .venv\Scripts\activate.bat）"
