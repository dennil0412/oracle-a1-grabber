# Oracle A1 搶機機器人（GitHub Actions）

每小時啟動一次，連續約 55 分鐘，每 75–105 秒嘗試建立一台
Ampere A1（2 OCPU / 12 GB、Ubuntu 24.04、100 GB 開機磁碟、公開 IP）。
搶到後建立 Issue 通知；之後檢查到已有 A1 主機就不再嘗試。

## 設定步驟

1. 在 GitHub 建立一個 **Public** repository（例如 `oracle-a1-grabber`）。
   公開 repo 的 Actions 不限免費分鐘；程式碼不含任何帳號 ID 或金鑰。
2. 把本資料夾所有檔案上傳到 repo，保留 `.github/workflows/` 路徑。
3. 到 repo 的 **Settings → Secrets and variables → Actions**，
   新增下列 Repository secrets：

   | Secret 名稱 | 內容 | 取得方式 |
   |---|---|---|
   | `OCI_TENANCY_OCID` | 租用戶 OCID | Oracle 主控台 → 個人資料 → Tenancy |
   | `OCI_USER_OCID` | 使用者 OCID | Oracle 主控台 → Identity → Users → 你的使用者 |
   | `OCI_FINGERPRINT` | API key 指紋 | 同上 → API keys（建議新建一組專用） |
   | `OCI_PRIVATE_KEY` | API 私鑰全文 | 建立 API key 時下載的 .pem 檔內容 |
   | `OCI_AVAILABILITY_DOMAIN` | 可用性網域名稱 | 建立主機頁面顯示，例如 `xxxx:US-SANJOSE-1-AD-1` |
   | `OCI_SUBNET_OCID` | 公開 subnet 的 OCID | Networking → Virtual cloud networks → 選 VCN → Subnets |
   | `OCI_IMAGE_OCID` | Ubuntu 24.04 ARM 映像 OCID | 建立主機頁面選 Ubuntu 24.04 後查看映像資訊 |
   | `SSH_PUBLIC_KEY` | SSH 公鑰 | 本機 `ssh-keygen -t ed25519` 後的 .pub 內容 |

4. 到 repo 的 **Actions** 分頁，啟用 workflows，
   先手動執行 **Grab Oracle A1** 並勾選 dry_run，確認金鑰正確。
5. 之後排程會每小時自動執行。搶到後請停用 workflow，
   並到 Oracle 主控台查看公開 IP。

## 安全提醒

- 私鑰只填在 GitHub Secrets，不要寫進程式碼或 commit。
- 不再使用時，刪除 Oracle 後台的 API key，機器人即失效。
- 本機器人只建立 Always Free 規格（A1 2 OCPU / 12 GB、100 GB 磁碟）。
