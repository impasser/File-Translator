# File Translator (Docker / Portainer 版)

基於 Flask + Azure Document Translation + SQLite 的多使用者文件翻譯平台。

## 主要特色

- **無需前端輸入金鑰**：Azure Translator Key 與 Blob Storage 連線字串全部由伺服器端環境變數管理，移除前端加解密流程。
- **公開首頁 + 使用者登入 + 獨立管理後台**：
  - `/`：現代科技感公開首頁與使用者登入工作台。
  - `/<ADMIN_PATH>`：可自訂路徑的管理後台（帳號、密碼由環境變數設定）。
- **額度與計費管理**：
  - 支援 **每月額度（每月自動重置）** 與 **總額度（不重置）**。
  - 翻譯完成後自動讀取 Azure `totalCharacterCharged`，依設定費率計算預估金額並扣除使用者額度。
- **稽核紀錄**：
  - 管理後台可查看每位使用者的翻譯時間、檔案名稱、語言、計費字元、預估金額、**來源 IP** 與登入紀錄。
- **任務隔離**：
  - 每個任務以獨立 `task_id` 隔離本地暫存路徑與 Azure Blob 路徑，避免多人同時上傳同名檔案互相覆蓋，下載時還原原始檔名。

## Portainer Community Edition 部署

1. 在 Portainer 建立 Stack（選擇 Repository：`https://github.com/impasser/File-Translator` 或貼上 `docker-compose.yml`）。
2. 設定環境變數（可參考 `.env.example`）：
   - `DOCKER_NETWORK`：填入您 Portainer 現有的 Docker 網路名稱。
   - `TRANSLATION_ENDPOINT`、`TRANSLATION_KEY`、`STORAGE_CONNECTION_STRING`
   - `ADMIN_PATH`、`ADMIN_USERNAME`、`ADMIN_PASSWORD`、`SECRET_KEY`
   - `PRICE_PER_MILLION_CHARS`（預設 `15.0`）、`IMAGE_PRICE_PER_MILLION_CHARS`（預設 `15.0`）
3. 部署後開啟 `http://<host>:8000/` 即可使用，管理後台位於 `http://<host>:8000/<ADMIN_PATH>`。
