# AGENTS.md — power-water-gas-bill-auto

Windows tool: downloads Taiwan Power/Water/Hsinchu Gas e-bill PDFs from Gmail,
decrypts, parses, classifies by property, archives one notice PDF per bill,
and writes rows to a Google Sheet. Public repo — treat every commit as
publishable. See `README.md` for user docs, `SECURITY.md` for security scope.

## Environment — traps that bite

- **Python 3.11 or 3.12 only.** 3.13+ has no wheels for `paddlepaddle`/`pikepdf`;
  install fails. Use the venv interpreter explicitly, never bare `python`:
  `.\.venv\Scripts\python.exe`
- **Install through the lock constraints**, not the requirements alone:
  `pip install -r requirements.txt -c requirements.lock` (same for `-ocr`).
  Direct deps are `==`-pinned in `requirements*.txt`; `requirements.lock`
  pins the full transitive set and is the `pip-audit` target in CI.
- **After merging a Dependabot bump, sync `requirements.lock` yourself** —
  Dependabot only edits `requirements*.txt`. Transitive companions move with
  their parent (e.g. `pymupdf` ⇒ `pymupdf-layout`/`pymupdf4llm` same version;
  `paddleocr` 3.8 ⇒ `paddlex>=3.8,<3.9`). Verify with
  `pip install --dry-run -r requirements.txt -r requirements-ocr.txt -c requirements.lock`
  and re-run `pip-audit -r requirements.lock` (CI pins `pip-audit==2.10.1`).
- **Console encoding:** PowerShell defaults to cp950 and mangles Chinese
  output. Prefix commands with:
  `chcp 65001 > $null; [Console]::OutputEncoding=[Text.Encoding]::UTF8; $env:PYTHONIOENCODING="utf-8"`
- **File encodings are load-bearing:**
  - `.cmd` / `.bat` must stay **pure ASCII** (non-ASCII breaks cmd parsing).
  - `.ps1` must be **UTF-8 with BOM**, or PowerShell 5.1 reads it as ANSI and
    corrupts Chinese strings.
  - Comments in `requirements*.txt` must stay ASCII (cp950 decode failures).

## Commands & verification

There is **no test suite, linter, or typecheck config** in this repo — do not
invent pytest/ruff steps. Verification = compile + offline parse + smoke run:

```powershell
.\.venv\Scripts\python.exe -m compileall -q core parsers main.py set_password.py test_local.py
.\.venv\Scripts\python.exe test_local.py --no-ocr          # offline; PDFs in test_samples/
.\.venv\Scripts\python.exe main.py --dry-run --no-sheet --limit 1   # safe smoke (hits Gmail, read-only)
```

- `test_local.py` needs no Gmail/Sheets. `--dump-text` writes extracted text
  to `test_output/text/` for regex debugging — that output is PII, never commit it.
- ⚠️ **`main.py --dry-run` still writes to the real Google Sheet** (it only
  skips archiving and Gmail labelling). Add `--no-sheet` for a side-effect-free
  smoke test. A formal run archives PDFs, appends sheet rows, and labels mail.
- Exit codes: `0` all ok, `1` some failures, `2` config/init error.
- Passwords: interactive only (`set_password.py`, `main.py --set-password`,
  both via `getpass`). **Never** accept or pass a password on the command
  line — it lands in shell history and the process list.

## Layout / entrypoints

- `main.py` — orchestration (single-instance lock, temp purge, per-mail loop).
- `core/` — `config` (settings, Keyring, ACL helper, `SHEET_HEADERS`),
  `gmail_client`, `pdf_tools` (pikepdf → pymupdf decrypt fallback; pdfplumber
  → PaddleOCR), `classifier`, `archiver`, `sheets_client`, `google_auth`, `logger`.
- `parsers/` — `base.BillRecord` (8-column `sheet_row()`, ROC-year +1911,
  text normalization) + one parser per utility, dispatched by `parse_bill`.
- `config/properties.json` — property → keywords/folder/sheet-tab mapping
  (local only; `config/properties.json.example` is the public template).

## Invariants — do not break

- **Sheet shape:** exactly the 8 headers in `core/config.SHEET_HEADERS`
  (帳單類型, 收費年月, 計費期間, 實用度數, 應繳總金額, 預定扣繳日, 歸檔檔名, 處理時間;
  user-id/address columns were deliberately removed). Column B sorted
  ascending via `worksheet.sort((2, "asc"))`. Dedupe key is
  (帳單類型, 計費期間). Writes use `RAW` + `_neutralize_formula()` — keep both.
- **Gmail trust boundary:** query matches verified sender domains only
  (`taipower.com.tw`, `water.gov.tw`, `hsinchugas.com`). Do **not** re-add
  subject-based OR matching. Attachment size/count/`%PDF-` checks and
  `MAX_PDF_PAGES` (enforced in decrypt, extract, *and* OCR) stay as-is.
- **Archive:** `ARCHIVE_DOC_KIND=notice` default — one notice PDF per bill
  period per property; a receipt kept as fallback is replaced when the
  notice arrives. SHA-256 dedupe; paths must pass `_assert_within_base()`
  containment in `core/archiver.py`. `cleanup_archive_duplicates.py` is
  dry-run by default; deletion requires `--apply`.
- **Secrets/PII:** `.env`, `credentials.json`, `token.json`,
  `config/properties.json`, `test_samples/`, `logs/`, `temp_downloads/` are
  gitignored — never commit, print, or log their contents. Passwords live in
  Windows Keyring (`bill_automation`/`pdf_passwords`); the `.env`
  `PDF_PASSWORDS` plaintext fallback must keep its startup warning. Use
  `logger.mask()` in log lines; never log full addresses, account IDs, or
  passwords. In `logging` format strings a literal `%` must be `%%`
  (e.g. `%%PDF-`), or formatting crashes.
- **Temp files:** decrypted PDFs in `temp_downloads/` are deleted every run
  (success or failure) and purged at startup past `TEMP_MAX_AGE_HOURS`.
  Don't run two instances at once — `main.py` holds a single-instance lock.
- **Credential files:** loading restricts `.env`/`credentials.json`/
  `token.json`/`properties.json` to the current user (`icacls`/`chmod 600`
  via `core.config.restrict_file_permissions`); `token.json` writes are
  atomic. Route new secret files through the same helper.
- **OCR quirks:** PaddleOCR runs only when extracted text < 50 chars, and
  must keep `enable_mkldnn=False` (oneDNN crash on some CPUs). First run
  downloads ~100 MB of models to `~/.paddlex`; absence of OCR auto-disables.

## Scheduling

`schedule_task.cmd` (interactive) registers `BillAutomation_BiMonthly`
(Feb/Apr/Jun/Aug/Oct/Dec 25, 10:00) running `run_scheduled.bat` →
`logs/scheduled_run.log`. `main.py --scheduled` date-checks the cycle;
`--force` bypasses it.
