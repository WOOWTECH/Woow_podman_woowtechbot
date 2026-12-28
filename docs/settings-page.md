# Cockpit 設定頁（工具 → 應用軟體 → woowtechbot → 設定）

Cockpit「應用軟體」頁的「設定」分頁是通用表單：每個 Podman 套件自己說明有哪些設定、存在哪裡、怎麼生效，Cockpit 只負責顯示與送出（三平台設定對齊，設定協定 v2）。欄位名稱與說明盡量和 HA 外掛、PaaS 的 woowtechbot 設定同一句話。

## 怎麼運作

- `scripts/install.sh` 每次執行都把這個 checkout 的路徑寫進 `~/.config/woowtechbot/package-dir`（權限 0600）；`scripts/uninstall.sh`（不加 `--purge`）會移除它。
- Cockpit 以 bot 擁有者的身分（不是 root）執行 `scripts/settings.py get | apply | doc guide|changelog`。`scripts/settings.py` 只是薄殼，真正的程式是 `scripts/lib/woow_app_settings.py`，與 Woow_cockpit `app-settings/` 的引擎 2.0.8 逐位元相同（測試釘住 SHA-256），不要在這裡修改。
- 欄位清單在 `config/settings.json`。一般設定寫進 `~/.config/woowtechbot/woowtechbot.env`（保留註解與順序，0600）；帳密存成 podman secret，只經標準輸入傳入，頁面永遠不顯示內容。
- 套用在背景的暫時服務 `woowtechbot-settings-apply.service` 執行，狀態與紀錄在 `~/.local/state/woowtechbot/`（只記設定名稱，不記值）。

## 設定與生效方式

| 設定 | 寫到哪裡 | 生效方式 |
|---|---|---|
| 伺服器名稱、時區、同時任務數、OpenAI 相容模型輸出上限 | `WTB_SERVER_NAME`、`TZ`、`WTB_TURNS_MAX_RUNNING`、`WTB_LLM_GW_MAX_TOKENS` | 重新啟動 woowtechbot（約一分鐘）；服務停止中就不會被啟動，下次啟動時生效 |
| 模型輸出上限閘道、模型服務網址 | `WTB_LLM_GW_ENABLED`、`WTB_LLM_GW_UPSTREAM` | 重新執行 `scripts/install.sh --restart` |
| 公司登入信代寄網址、Cloudflare Access Client ID | `WTB_SIGNIN_RELAY_URL`、`WTB_SIGNIN_ACCESS_CLIENT_ID` | 同上 |
| Android 推播開關、中繼網址 | `WTB_ANDROID_PUSH_ENABLED`、`WTB_ANDROID_PUSH_RELAY_URL` | 同上 |
| 公司登入信專用權杖、Access Client Secret、Android 推播安裝權杖、兩個 Odoo MCP 私密網址 | podman secret `woowtechbot-*`（與 `scripts/secret.sh` 相同） | 同上（`Secret=` 由安裝程式產生） |
| 進階：手機可連線的服務網址、發布網站的獨立網址 | `WTB_PUBLIC_URL`、`WTB_PUBLISHED_URL` | 同上（發布網址會開或關 18781 埠；改服務網址要再次確認） |

只有容器啟動程式（`entry.cjs`）能單獨檢查的設定才直接重新啟動；彼此有關聯、或會改變服務單元的設定，一律重新執行安裝程式：它先在不連網的暫時容器裡檢查全部設定（與容器啟動時的檢查相同），再替換正在執行的容器。0.1.9 起所有設定都是選填：沒填齊或格式不對的功能不啟用，原因寫在套用紀錄（每項一行：功能名與原因代碼）與 woowtechbot 頁的「服務狀態」，其他功能照常啟動；只有映像本身拒絕預設值時（結束碼 78）才會停下，這時正在執行的 bot 不受影響。`--restart` 讓安裝程式在只有 secret 內容改變時也重新啟動 bot。

頁面會先擋下啟動程式不接受的值（網址格式與路徑、1–64 或 auto、1–1000000、權杖格式等）；`tests/test_settings_woowtechbot.py` 拿同一批值比對 `entry.cjs`，確保頁面接受的值啟動程式也接受。

## 帳密與「清除」

- 留空＝不變更。「清除」不會刪除 secret（Quadlet 的 `Secret=` 必須找得到），而是換成隨機的佔位值並加上標籤 `io.woowtech.placeholder=true`。
- `scripts/render-args.sh` 的 `wtb_secret_present` 把佔位 secret 當成未設定：安裝程式不產生它的 `Secret=`、設定檢查不掛載它、`scripts/secret.sh list` 顯示 `unset`。`scripts/secret.sh set` 會照常換成真正的值。
- 套件自帶的 Cockpit 管理頁（`scripts/cockpit-page.sh` 安裝的「工具 → woowtechbot」）的登入信設定用同一個規則：佔位 secret 顯示為尚未設定，不會被當成「留白＝保留原本權杖」要保留的東西，要填入新的權杖才能儲存代寄網址；填入新權杖會以 `--replace` 換掉佔位 secret（新的 secret 沒有佔位標籤）。判斷在 `cockpit/mail-settings.py` 的 `token_state()`：只讀標籤、不讀內容；podman 回答不出來時顯示錯誤，不當成「沒有權杖」。這個元件是安裝時複製到主機的，更新 checkout 後要再執行 `sudo scripts/cockpit-page.sh install`；`scripts/cockpit-page.sh status` 的「登入信元件」一行會說明主機上的複本是否和 repo 相同。
- 加密冷備份（`scripts/backup.sh --age-recipient`，以及 `scripts/restore.sh` 還原前存的 `pre-restore-*` 副本）只帶有值的 secret：佔位 secret 不備份（備份清單 `secrets=` 與 `secrets/` 都不會有它），所以 `--with-secrets` 還原後不會冒出內容隨機的一般 secret。本套件的 secret 只要沒有佔位標籤（`io.woowtech.placeholder=true`）就一個都不會漏；自己用 `podman` 補建這些 secret 時不要加這個標籤，加了就會被當成未設定，也不會備份。別的名稱的 secret 一直都不在備份裡。`podman` 回答不出某個 secret 是否有值時備份直接停下，不會略過它（略過的話，`--with-secrets` 還原會把它刪掉）。判斷用 `scripts/render-args.sh` 的 `wtb_secret_state`，和 `wtb_secret_present` 同一個標籤、同一個規則，只是分得出「未設定」和「podman 沒回答」。
- 這項修正之前做的加密備份可能帶有佔位 secret；用 `--with-secrets` 還原後它是內容隨機、沒有標籤的一般 secret，會被當成已設定。請在設定頁再清除一次，或用 `scripts/secret.sh clear 名稱` 刪掉它。

## 不在設定頁的項目

- `WOOW_WTB_*` 安裝參數（開放位址與埠、記憶體、CPU、程序數上限）：屬於平台自己管的設定，改設定檔後執行 `scripts/install.sh`。
- `WTB_FIRST_ADMIN_EMAIL`（只在還沒有管理員時套用一次）：用套件自帶的 Cockpit 管理頁或設定檔。
- 對外通道權杖 `tunnel-token`、`apps-tunnel-token`：用 `scripts/secret.sh`。
- 模型與金鑰、成員、配對與登出：在 woowtechbot 應用內或套件自帶的 Cockpit 管理頁操作。
