# 安全性政策

## 支援版本

本專案為個人自用工具，僅維護最新版本。

## 回報漏洞

若你發現安全性問題（例如憑證外洩、路徑穿越、指令注入等），**請勿直接開公開 Issue**。

請改用 GitHub 的 **Private vulnerability reporting**：

1. 進入本 repo 的 **Security** 分頁
2. 點選 **Report a vulnerability**
3. 描述問題、重現步驟與影響範圍

我會盡快確認並回覆。

## 範圍

以下項目屬於本專案的安全範圍：

- 憑證／權杖處理（`credentials.json`、`token.json`、Keyring 密碼）
- 檔案路徑處理（歸檔路徑是否可被帳單內容操控）
- 外部指令或程式碼執行
- 資料外傳行為

## 不在範圍內

- 各事業單位（台電、台水、新竹瓦斯）網站或 PDF 格式本身的安全性
- 使用者自行外洩 `.env`、`config/properties.json` 或 `token.json` 所造成的問題
- 使用者未依文件設定 Google OAuth 權限範圍所造成的問題

## 資料落地（at-rest）保護

- 歸檔目錄（`OUTPUT_BASE_DIR`）與 `temp_downloads/` 會包含**解密後**的帳單 PDF（地址、用戶號碼、金額）。
- 程式預設不加密歸檔檔案，以維持可直接開啟；請務必將這兩個目錄放在受 **BitLocker**（或 EFS）保護的磁碟區，並限制 Windows 帳戶權限。
- 暫存 PDF 於每次執行結束後刪除（`--keep-temp` 除外）；程式啟動時另會清除超過 `TEMP_MAX_AGE_HOURS`（預設 24 小時）的殘留檔。

## 憑證與日誌

- `.env`、`credentials.json`、`token.json`、`config/properties.json` 每次載入均以 `icacls`（Windows）或 `chmod 600`（POSIX）限縮為僅目前使用者可讀寫；`token.json` 以原子方式（暫存+replace）寫入。
- 基於安全，`set_password.py` 與 `main.py --set-password` 一律採互動式輸入，**不接受命令列密碼**，避免密碼留在 shell 歷史或行程清單。若 Keyring 無密碼而回退到 `.env` 的 `PDF_PASSWORDS`，啟動時會印警告。
- Gmail 僅接受認證寄件域名；附件須通過大小上限與 `%PDF-` 驗證，頁數上限內的 PDF 才進入解析（資源耗盡防護）。
- 日誌參數會移除 `\r`、`\n` 與控制字元，降低日誌注入（偽造日誌行）風險；用戶編號/物件名稱/試算表 ID 均遮罩，日誌預設保留 60 天後清除。
- 程式同時只允許一個實例執行（避免排程與手動執行並行造成競態），寫入試算表使用 RAW 並中和公式注入前綴。
- `cleanup_archive_duplicates.py` 預設為 dry-run，須加 `--apply` 才會刪除檔案。

## 使用提醒

- 請勿將 `.env`、`credentials.json`、`token.json`、`config/properties.json` 提交到任何 repo。
- 建議定期到 Google 帳號的「安全性」頁面檢查已授權的應用程式。
- PDF 解密密碼請存放於 Windows 認證管理員（Keyring），不要寫進程式碼或 `.env`。
