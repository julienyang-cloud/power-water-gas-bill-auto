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

## 使用提醒

- 請勿將 `.env`、`credentials.json`、`token.json`、`config/properties.json` 提交到任何 repo。
- 建議定期到 Google 帳號的「安全性」頁面檢查已授權的應用程式。
- PDF 解密密碼請存放於 Windows 認證管理員（Keyring），不要寫進程式碼或 `.env`。
