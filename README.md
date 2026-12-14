# 房東水電瓦斯帳單自動化

從 Gmail 抓取台灣電力、台灣自來水、新竹瓦斯的代繳電子帳單 PDF，自動解密、解析、依地址分類歸檔，並把明細寫入 Google 試算表（每個地址一個獨立分頁）。

## 功能總覽

| 步驟 | 內容 |
|---|---|
| 1 | 依 `GMAIL_QUERY` 搜尋未處理郵件，下載 PDF 附件到 `temp_downloads/` |
| 2 | 由 Windows Keyring（或 `.env`）讀取密碼依序嘗試解密，另存為無加密 PDF |
| 3 | `pdfplumber` 擷取文字；少於 50 字才啟用 `PaddleOCR`（300 DPI） |
| 4 | 三家專用解析器擷取水號/電號/瓦斯號、年月、期間、度數、金額、扣繳日 |
| 5 | 依水號/電號/瓦斯號或地址關鍵字分類，歸檔為 `{年月}_{帳單類型}.pdf`（每期只留通知單） |
| 6 | 寫入 Google Sheet 對應分頁，`帳單類型 + 計費期間` 重複時跳過，並按收費年月由遠到近排序 |
| 7 | 成功後加上 `已處理_已歸檔` 標籤（**不移出收件匣**），刪除暫存檔 |

未命中任何物件的帳單會歸到 `未分類_待確認` 資料夾與分頁。

---

## 系統需求（重要）

**請使用 Python 3.11 或 3.12。**

Python 3.13 以上（包含 3.15）目前沒有 `paddlepaddle` / `pikepdf` 的預編譯 wheel，`pip install` 會失敗。程式雖有 `pymupdf` 解密備援與 OCR 自動停用機制，但建議直接用 3.11 以獲得完整功能。

```powershell
winget install Python.Python.3.11
```

安裝後 **重新開啟 PowerShell**，再執行：

```powershell
.\setup_env.cmd
```

`.cmd` 會自動用 `-ExecutionPolicy Bypass` 呼叫 PowerShell，不會被執行原則擋下。

若你想直接執行 PowerShell 腳本，改用：

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\setup_env.ps1
```

腳本會自動：建立 `.venv`、依 `requirements.txt`（版本已鎖定）安裝套件、嘗試安裝 PaddleOCR、複製 `.env`、執行環境檢查。

### 手動安裝

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -c requirements.lock
.\.venv\Scripts\python.exe -m pip install -r requirements-ocr.txt -c requirements.lock   # 可選，掃描件才需要
```

所有版本均以 `==` 精確鎖定；安裝時以 `requirements.lock` 作為 constraints 鎖定 transitive 相依（OCR 仍為選用）。需要完全可重現（含 OCR 套件）時可直接安裝 lock：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
```

GitHub Actions 每次 push／PR 及每週會對 `requirements.lock` 執行 `pip-audit` 弱點掃描（`.github/workflows/security-audit.yml`，actions 已以 SHA 釘版）。Dependabot 更新直接版本後，請重新產生 lock（`pip freeze > requirements.lock`，保留檔頭註解）。

---

## Google 設定

### 1. 啟用 API

到 [Google Cloud Console](https://console.cloud.google.com/)：

1. 建立專案（或使用既有專案）。
2. 「API 和服務」→「已啟用的 API 和服務」→ 啟用：
   - **Gmail API**
   - **Google Sheets API**

### 2. 建立 OAuth 用戶端

1. 「API 和服務」→「OAuth 同意畫面」：選 External，填入應用程式名稱與測試使用者（填入你的 Gmail）。
2. 「憑證」→「建立憑證」→「OAuth 用戶端 ID」→ 應用程式類型選 **桌面應用程式**。
3. 下載 JSON，改名為 `credentials.json`，放在專案根目錄。

首次執行 `main.py` 會開啟瀏覽器要求授權，完成後會在專案根目錄產生 `token.json`（含 Gmail 與 Sheets 權限）。

### 3. 建立試算表

開一個新的 Google 試算表，從網址取得 ID：

```
https://docs.google.com/spreadsheets/d/【這段就是 GOOGLE_SHEET_ID】/edit
```

分頁會由程式自動建立，不需要先手動開。

---

## 設定檔

### 1. PDF 密碼設定（推薦使用 Windows Keyring）

為了隱私安全，強烈建議不要在 `.env` 內存放身分證字號明文。本專案整合 **Windows 認證管理員 (Keyring)**，提供專屬設定捷徑：

```powershell
.\set_password.cmd
```

或直接執行 Python（同樣為互動式輸入）：

```powershell
.\.venv\Scripts\python.exe set_password.py
```

- 密碼會加密存放於 Windows 系統憑證存放區，只有目前使用者帳號可讀取。
- **預設為「新增」**：再次執行只會把新密碼加進去，不會覆蓋已儲存的密碼；重複者會自動略過。
- 若要一次清空並重設，請加 `--replace`：`python set_password.py --replace`（仍為互動式輸入）。
- 設定後，`.env` 中的 `PDF_PASSWORDS` 即可刪除或留空。
- 可用 `python set_password.py --show` 檢查設定狀態（會自動遮罩）。
- 基於安全，程式**不接受**把密碼直接寫在命令列參數，避免密碼留在 PowerShell/CMD 歷史或行程清單。

### 2. `.env`

複製 `.env.example` 為 `.env`：

```ini
GMAIL_QUERY=((from:(taipower.com.tw OR water.gov.tw OR hsinchugas.com)) has:attachment filename:pdf -label:已處理_已歸檔
PDF_PASSWORDS=                 # 若已使用 set_password.cmd 設定 Keyring，此處請留空（明文備援會觸發啟動警告）
OUTPUT_BASE_DIR=C:/Bills_Archive
GOOGLE_SHEET_ID=你的試算表ID
MIN_BILL_YEAR=2026             # 帳單起始年份篩選（預設 2026 年，2026 年以前將略過）
```

- `.env`、`credentials*.json`、`token*.json` 皆已列入 `.gitignore`，不會誤推至版控。

### 3. `config/properties.json`

每個物件一筆：

```json
[
  {
    "property_name": "範例物件_大安區信義路",
    "keywords": ["12345678", "01-23-4567-89-0", "9876543", "信義路四段100號3樓", "信義路四段100號3F"],
    "folder_name": "範例物件_大安區信義路",
    "sheet_tab": "範例物件_大安區信義路"
  }
]
```

- `config/properties.json` 包含實際地址與水電用戶號碼個資，**已列入 `.gitignore` 排除版控**。
- 專案附有 `config/properties.json.example` 作為範本。
- `keywords` 可放：水號、電號、瓦斯用戶號碼/電腦編號、地址片段。
- 地址比對會自動兼容 **5樓 / 五樓 / 5F**、全形半形、有無空格、有無連字號、`臺/台`。
- 命中多個物件時，以「命中關鍵字總長度」最高者勝出。
- 全部未命中 → `未分類_待確認`。

---

## 使用方式

### 1. 本地測試（不連 Gmail / Sheets）

把加密 PDF 放進 `test_samples/`：

```powershell
.\.venv\Scripts\python.exe test_local.py
```

輸出範例：

```
[1/1] 11510_water.pdf
----------------------------------------------------------------------
[解密] 已解密（使用第 2 組密碼）
[擷取] pdfplumber，1284 字
[類型] 水費｜收費年月 2026-10｜用戶 12-34567890-1
[分類] 範例物件_大安區信義路（命中：12345678）
[歸檔預覽] C:/Bills_Archive/範例物件_大安區信義路/2026-10_水費.pdf
[欄位完整度] 8/8
{ ...完整 JSON... }
```

參數：

| 參數 | 說明 |
|---|---|
| `--dir <路徑>` | 指定測試資料夾（預設 `test_samples`） |
| `--save` | 保留解密後 PDF 到 `test_output/decrypted/` |
| `--dump-text` | 另存擷取文字到 `test_output/text/`，方便調整 regex |
| `--no-ocr` | 停用 OCR（快速測試） |

### 2. 測試執行（dry-run 寫入試算表，不歸檔、不貼標籤）

```powershell
.\.venv\Scripts\python.exe main.py --dry-run --limit 5
```

- **dry-run 會寫入 Google 試算表**，讓你能直接在試算表中檢視分類、金額、度數等欄位是否正確！
- **不會搬動或複製 PDF 到歸檔目錄**（只印出歸檔路徑預覽），避免重複執行產生 `_2`、`_3` 檔。
- **不會加上 Gmail `已處理_已歸檔` 標籤**，信件依然保留於收件匣，供後續正式執行。
- 預設只處理 **2026 年（含）之後的帳單**，2026 年以前的歷史信件自動略過。
- 若想進行不連 Google Sheets 的純本機測試，請使用 `test_local.py` 或加 `--no-sheet`。

### 3. 正式執行

```powershell
.\.venv\Scripts\python.exe main.py
```

- 完整執行：下載 → 解密 → 解析 → 歸檔至 `OUTPUT_BASE_DIR` → 寫入試算表 → Gmail 加上標籤。
- 終端會印出結構化樹狀進度，並在最後產出美觀清晰的對齊摘要報表。

參數：

| 參數 | 說明 |
|---|---|
| `--limit N` | 最多處理 N 封郵件（預設 20，`0` 表示不限） |
| `--dry-run` | dry-run 測試模式：寫入試算表並預覽歸檔路徑，但不搬檔、不貼 Gmail 標籤 |
| `--min-year YYYY` | 只處理此年份（含）之後的帳單（預設 2026，略過 2026 以前） |
| `--year YYYY` | 只處理特定年份（例如 `--year 2026`） |
| `--no-sheet` | 不寫入試算表（純本機測試） |
| `--no-archive` | 不複製 PDF 到歸檔資料夾 |
| `--no-ocr` | 停用 OCR 備援 |
| `--keep-temp` | 保留暫存檔（排查失敗用） |
| `--query "..."` | 暫時覆寫 `GMAIL_QUERY` |
| `--debug` | 錯誤時印出完整 traceback |
| `--quiet` | 只顯示警告與錯誤 |

結束碼：`0` 全部成功；`1` 有失敗項目；`2` 設定或初始化錯誤。

---

## 自動排程（每兩個月自動整理一次）

台灣水電費多為每兩個月開單一次。專案提供 Windows 工作排程管理腳本：

```powershell
.\schedule_task.cmd
```

會開啟互動選單，可選擇：
- **[1] 建立「每兩個月 25 號」自動整理排程**（每 2 個月自動執行一次，預設 25 號 10:00）
- **[2] 建立「每月 25 號」自動整理排程**（適合不同物件有單雙月出帳差別的情況；已處理的信件有標籤保護不會重複處理）
- **[3] 檢查目前排程狀態與上次執行時間**
- **[4] 立即手動測試執行一次**
- **[5] 移除排程**

排程會在背景執行 `run_scheduled.bat`，執行日誌會自動寫入 `logs/scheduled_run.log`。

---

## Google Sheet 欄位

每個分頁第一列固定為 8 欄：

| 欄 | 欄位 |
|---|---|
| A | 帳單類型（水費 / 電費 / 瓦斯費） |
| B | 收費年月（YYYY-MM，自動依遠到近排序） |
| C | 計費期間（民國年原始格式，如 `115/08/01-115/10/01`） |
| D | 實用度數 |
| E | 應繳總金額 |
| F | 預定扣繳日（YYYY-MM-DD） |
| G | 歸檔檔名（相對路徑） |
| H | 處理時間 |

排序與去重規則：
- 排序：各分頁隨時自動依 **B 欄（收費年月）從遠到近（升冪：2026-01 → 2026-11）** 排列。
- 去重：同一分頁中「**帳單類型 + 計費期間**」已存在就跳過寫入（仍視為成功，會加標籤）。B、C 欄設為純文字格式，E 欄設為千分位數值格式。

---

## 解析規則摘要

| 欄位 | 水費 | 電費 | 瓦斯費 |
|---|---|---|---|
| 用戶編號 | `站所/編號/檢號` → `12-34567890-1` | `\d{2}-\d{2}-\d{4}-\d{2}-\d` | 「用戶號碼」後 7 碼 |
| 收費年月 | `收費年月 115/10` | 標題 `115年10月` | `收費月份 115 年 10 月` |
| 計費期間 | `115/08/01-115/10/01` | `115/08/01至115/10/01` | `1150604-1150803` |
| 度數 | 本期實用度數 | 經常度數 | 實用度數 |
| 金額 | 應繳總金額 | 繳費總金額（過濾 `****`） | 應繳總金額 |
| 扣繳日 | 扣繳日期 | 繳費日期 / 本次抄表日扣款日 | 預定扣繳日期 |

民國年轉西元：`115 → 2026`（`+1911`）。

若某欄位抓不到，會在日誌印出「欄位缺漏」警告，但不會中斷流程；可用 `python test_local.py --dump-text` 查看實際文字後調整 regex。

---

## 歸檔規則

```
C:/Bills_Archive/
├─ 範例物件_大安區信義路/
│  ├─ 2026-08_電費.pdf
│  └─ 2026-10_水費.pdf
├─ 範例物件_板橋區文化路/
│  └─ 2026-10_瓦斯費.pdf
└─ 未分類_待確認/
   └─ 2026-10_水費_2.pdf
```

每期每個物件只會保留 **1 份 PDF**，預設保留「通知單」（扣款前寄出，已含金額、度數、預定扣繳日）；
「繳費憑證／收執聯」會自動略過。若該期通知單尚未寄達，會先暫存憑證，等通知單到了再自動取代。
內容完全相同的 PDF 也不會重複歸檔。

若要改變行為，可在 `.env` 設定 `ARCHIVE_DOC_KIND`：

| 值 | 行為 |
|---|---|
| `notice` | 只留通知單（預設） |
| `receipt` | 只留繳費憑證／收執聯 |
| `both` | 兩種都留，檔名衝突時才加 `_2`、`_3` |

---

## 常見問題

**Q：`paddlepaddle` 安裝失敗？**
A：Python 版本太新（3.13+）。改用 Python 3.11，或不安裝 PaddleOCR——文字型 PDF 不需要它，程式會自動停用並在日誌註明。

**Q：OCR 完全沒有結果，日誌出現 `ConvertPirAttribute2RuntimeAttribute not support`？**
A：這是 `paddlepaddle` 3.3.x 的 oneDNN 在部分 CPU 上的已知問題，不是帳單或圖片有問題。程式已預設以 `enable_mkldnn=False` 初始化 PaddleOCR 來避開。若你自行改過 `core/pdf_tools.py` 的初始化參數，請把 `enable_mkldnn=False` 加回去。

**Q：首次 OCR 很慢，或卡在 `Fetching ...`？**
A：第一次執行會下載約 100 MB 的 PP-OCR 模型到 `C:\Users\<你>\.paddlex\official_models`，之後就會快取。想跳過連線檢查可設環境變數：

```powershell
$env:PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK="True"
```

**Q：PDF 解密失敗？**
A：確認 `PDF_PASSWORDS` 是身分證字號（大寫英文字母），且沒有多餘引號。可先用 `test_local.py` 驗證。若帳單只限制權限、沒有密碼，程式會用空密碼開啟。

**Q：`setup_env.ps1` 無法執行（執行原則錯誤）？**
A：改用包裝腳本，它會自動帶 `-ExecutionPolicy Bypass`：

```powershell
.\setup_env.cmd
```

或只在目前視窗放行：

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\setup_env.ps1
```

若公司群組原則（`Get-ExecutionPolicy -List` 的 `MachinePolicy`）強制封鎖，`Bypass` 也無效，請改用手動安裝指令，或直接使用完整路徑執行 Python：

```powershell
.\.venv\Scripts\python.exe main.py --dry-run
```

**Q：修改 `setup_env.ps1` 後出現「字串遺漏結尾字元」？**
A：Windows PowerShell 5.1 會用系統 ANSI 編碼讀取沒有 BOM 的 `.ps1`，中文字因此被切壞。請用 VS Code 或 Notepad 另存為 **UTF-8 with BOM**，或執行：

```powershell
python -c "from pathlib import Path; p=Path('setup_env.ps1'); p.write_text(p.read_text(encoding='utf-8-sig'), encoding='utf-8-sig')"
```

**Q：Gmail 找不到信？**
A：`GMAIL_QUERY` 中的 `已處理_已歸檔` 標籤會在首次執行時自動建立。若信件已被舊標籤處理過，查詢會排除它們。可先用 `--query "..."` 測試。

**Q：分類錯誤？**
A：在 `config/properties.json` 加入更長的地址片段或完整用戶號碼。地址變體（5樓/五樓/5F）已自動處理。

**Q：信件處理失敗後重跑，會產生重複檔案嗎？**
A：不會。內容相同的 PDF 會自動略過，每期也只保留一份通知單。失敗的信件不會貼標籤，下次會重試。

**Q：以前的測試執行留下了很多 `_2`、`_3` 檔，要怎麼清？**
A：清理程式預設為 dry-run，只預覽不刪除；確認無誤後加 `--apply` 才會真的刪除重複檔（被其他程式開啟的檔案會跳過）：

```powershell
.\.venv\Scripts\python.exe cleanup_archive_duplicates.py            # 預覽
.\.venv\Scripts\python.exe cleanup_archive_duplicates.py --apply    # 執行
```

**Q：地址或帳號會被寫進日誌嗎？**
A：日誌中的用戶編號只顯示前 4 碼；分類命中只記數量、歸檔只記檔名、試算表 ID 只記末 4 碼，不寫地址、比對關鍵字原文或完整帳號。完整資料只寫進你私有的 Google Sheet 與本機 PDF。日誌預設保留 60 天（`LOG_RETENTION_DAYS`）。

---

## 安全性

- `.env`、`credentials.json`、`token.json`、`config/properties.json`、`test_samples/`、`logs/`、`temp_downloads/` 均已列入 `.gitignore`。
- PDF 解密密碼存放於 Windows 認證管理員（Keyring），程式與日誌**不會印出明文密碼**，只顯示「使用第 N 組密碼」。若 Keyring 沒有密碼而改用 `.env` 明文備援，啟動時會警告。
- `.env`、`credentials.json`、`token.json`、`config/properties.json` 每次載入都會限縮為僅目前 Windows 使用者可讀寫（`icacls`）；仍請勿提交或分享。
- Gmail 只認證寄件域名，附件須通過大小上限與 `%PDF-` 標頭驗證；PDF 超過頁數上限（`MAX_PDF_PAGES`）會略過，避免異常檔案耗盡資源。
- 日誌會過濾參數中的換行與控制字元，避免帳單內容偽造日誌行；並遮罩用戶編號/物件名稱/試算表 ID，啟動時清除超過保留天數（預設 60 天）的舊日誌。
- 寫入 Google Sheet 採 RAW 模式並防護公式注入（`=,+,-,@` 開頭文字會被中和）。
- 解密後的 PDF 暫存在 `temp_downloads/`，**每次執行結束（不論成功或失敗）都會刪除**；僅在加上 `--keep-temp` 時保留。程式啟動時另會清除超過 `TEMP_MAX_AGE_HOURS`（預設 24 小時）的殘留 PDF。
- 歸檔目錄與暫存目錄會包含解密後的帳單（含地址、用戶號碼、金額）。程式不加密這些檔案以維持可直接開啟，請將 `OUTPUT_BASE_DIR` 與 `temp_downloads/` 放在受 **BitLocker / EFS** 保護的磁碟區，並限制 Windows 帳戶權限。
- 程式不會上傳 PDF 內容到任何第三方服務；OCR 在本機執行。
- 本程式**不含任何遙測、追蹤或第三方上傳**；唯一對外連線是 Google 官方 API（Gmail / Sheets）。
- 未使用 `eval` / `exec` / 動態下載執行，無遠端程式碼載入行為。
- 使用者需自備自己的 `credentials.json` 與 Google 授權，本 repo 不含任何金鑰。
- **請勿**把自己填好的 `.env`、`config/properties.json`、`token.json` commit 進版控。

---

## 免責聲明

- 本工具僅供個人管理**自己名下**的水電瓦斯帳單使用。
- 使用前請確認符合各事業單位（台電、台水、新竹瓦斯）的服務條款與電子帳單規範。
- 程式會存取你的 Gmail 與 Google Sheet，請自行保管 `credentials.json`、`token.json` 與解密密碼。
- 作者不對任何帳務錯誤、資料遺失或帳號安全事件負責。

---

## 授權

本專案採用 [MIT License](LICENSE)。
