# Cockpit 設定頁（工具 → 應用軟體 → woowtechbot → 設定）

Cockpit「應用軟體」頁的「設定」分頁是通用表單：每個 Podman 套件自己說明有哪些設定、存在哪裡、怎麼生效，Cockpit 只負責顯示與送出（三平台設定對齊，設定協定 v2）。欄位名稱與說明盡量和 HA 外掛、PaaS 的 woowtechbot 設定同一句話。

## 怎麼運作

- `scripts/install.sh` 每次執行都把這個 checkout 的路徑寫進 `~/.config/woowtechbot/package-dir`（權限 0600）；`scripts/uninstall.sh`（不加 `--purge`）會移除它。
- Cockpit 以 bot 擁有者的身分（不是 root）執行 `scripts/settings.py get | apply | doc guide|changelog`。`scripts/settings.py` 只是薄殼，真正的程式是 `scripts/lib/woow_app_settings.py`，與 Woow_cockpit `app-settings/` 的引擎 2.0.8 逐位元相同（測試釘住 SHA-256），不要在這裡修改。
- 欄位清單在 `config/settings.json`。設定寫進 `~/.config/woowtechbot/woowtechbot.env`（保留註解與順序，0600）。0.1.14-1 起設定頁沒有任何帳密欄位。
- 套用在背景的暫時服務 `woowtechbot-settings-apply.service` 執行，狀態與紀錄在 `~/.local/state/woowtechbot/`（只記設定名稱，不記值）。

## 設定與生效方式

| 設定 | 寫到哪裡 | 生效方式 |
|---|---|---|
| 伺服器名稱、時區、同時任務數 | `WTB_SERVER_NAME`、`TZ`、`WTB_TURNS_MAX_RUNNING` | 重新啟動 woowtechbot（約一分鐘）；服務停止中就不會被啟動，下次啟動時生效 |
| 進階：手機可連線的服務網址、發布網站的獨立網址 | `WTB_PUBLIC_URL`、`WTB_PUBLISHED_URL` | 重新執行 `scripts/install.sh --restart`（發布網址會開或關 18781 埠；改服務網址要再次確認） |

### 0.1.14-1 拿掉的設定（三平台設定整理成 7 欄）

本人 2026-12-30 定案，HA 外掛、Podman、PaaS 一起拿掉下面 12 個設定，背後的程式也一起移除：

| 拿掉的設定 | 原本的鍵 |
|---|---|
| Apporo Odoo MCP 私密網址、WOOWTECH Odoo 正式站 MCP 私密網址 | podman secret `woowtechbot-apporo-odoo-mcp-url`、`woowtechbot-woow-prod-odoo-mcp-url` |
| OpenAI 相容模型輸出上限 | `WTB_LLM_GW_MAX_TOKENS` |
| 啟用模型輸出上限閘道、模型服務網址 | `WTB_LLM_GW_ENABLED`、`WTB_LLM_GW_UPSTREAM` |
| 公司登入信代寄網址、Cloudflare Access Client ID | `WTB_SIGNIN_RELAY_URL`、`WTB_SIGNIN_ACCESS_CLIENT_ID` |
| 公司登入信專用權杖、Cloudflare Access Client Secret | podman secret `woowtechbot-signin-relay-token`、`woowtechbot-signin-access-client-secret` |
| 啟用 Android 直裝版遠端推播、Android 推播中繼網址 | `WTB_ANDROID_PUSH_ENABLED`、`WTB_ANDROID_PUSH_RELAY_URL` |
| Android 推播安裝權杖 | podman secret `woowtechbot-android-push-credential` |

- 直接模型連線的預設輸出上限仍是 32000，寫在程式裡（HA 外掛的 launcher 在沒有這個選項時用 32000），不再能調。
- 升級後設定檔裡留著這些鍵也能正常啟動：容器不讀它們（`WTB_*` 也不會傳給應用），只在日誌與 `scripts/install.sh` 的設定檢查各寫一行「這些設定已在 0.1.14-1 移除、不再使用」並列出鍵名（不印值；舊範例檔原本的 `32000`／`false` 不算）。可以自己從設定檔刪掉。
- 舊版留下的 podman secret 不再掛進容器、也不會被讀。`scripts/install.sh` 會提醒還留著哪些；`scripts/secret.sh list` 列成 `unused`，`scripts/secret.sh clear <名稱>` 可刪除（不能再 `set`）。套件不會自己刪：舊版做的加密備份帶著它們，照樣能驗證與還原；`scripts/uninstall.sh --purge` 會一起刪。
- 套件自帶的 Cockpit 管理頁（工具 → woowtechbot）的「Email 登入設定」改成「首位管理員設定」，只剩首位管理員 email；「Email 登入服務」那一行拿掉。沒有公司登入信代寄之後，Podman 版的成員用配對碼登入（Cockpit 頁或 `scripts/pair.sh`）。

只有容器啟動程式（`entry.cjs`）能單獨檢查的設定才直接重新啟動；彼此有關聯、或會改變服務單元的設定，一律重新執行安裝程式：它先在不連網的暫時容器裡檢查全部設定（與容器啟動時的檢查相同），再替換正在執行的容器。0.1.9 起所有設定都是選填：格式不對的功能不啟用，原因寫在套用紀錄（每項一行：功能名與原因代碼）與 woowtechbot 頁的「服務狀態」，其他功能照常啟動；只有映像本身拒絕預設值時（結束碼 78）才會停下，這時正在執行的 bot 不受影響。`--restart` 讓安裝程式在設定檔看起來沒變時也重新啟動 bot。

頁面會先擋下啟動程式不接受的值（網址格式與路徑、1–64 或 auto 等）；`tests/test_settings_woowtechbot.py` 拿同一批值比對 `entry.cjs`，確保頁面接受的值啟動程式也接受。

## 帳密與「清除」（0.1.13-1 以前的帳密欄位）

- 0.1.13-1 以前，設定頁的帳密欄位「清除」不會刪除 secret，而是換成隨機的佔位值並加上標籤 `io.woowtech.placeholder=true`。0.1.14-1 拿掉了這些欄位，但主機上可能還留著真的或佔位的 secret。
- `scripts/render-args.sh` 的 `wtb_secret_present` 把佔位 secret 當成未設定：對外通道權杖照這個規則決定要不要起連線器，`scripts/secret.sh list` 顯示 `unset`。`scripts/secret.sh set` 會照常換成真正的值（只限對外通道權杖）。
- 套件自帶的 Cockpit 管理頁（`scripts/cockpit-page.sh` 安裝的「工具 → woowtechbot」）的首位管理員設定元件（`cockpit/mail-settings.py`，檔名沿用當初也管登入信的時候）0.1.14-1 起不碰任何 podman secret。這個元件是安裝時複製到主機的，更新 checkout 後要再執行 `sudo scripts/cockpit-page.sh install`；`scripts/cockpit-page.sh status` 的「管理員設定元件」一行會說明主機上的複本是否和 repo 相同（沒重新 install 的話，主機上還是舊版：頁面會顯示已不存在的代寄欄位）。
- 加密冷備份（`scripts/backup.sh --age-recipient`，以及 `scripts/restore.sh` 還原前存的 `pre-restore-*` 副本）只帶有值的 secret：佔位 secret 不備份（備份清單 `secrets=` 與 `secrets/` 都不會有它），所以 `--with-secrets` 還原後不會冒出內容隨機的一般 secret。本套件的 secret 只要沒有佔位標籤（`io.woowtech.placeholder=true`）就一個都不會漏；自己用 `podman` 補建這些 secret 時不要加這個標籤，加了就會被當成未設定，也不會備份。別的名稱的 secret 一直都不在備份裡。`podman` 回答不出某個 secret 是否有值時備份直接停下，不會略過它（略過的話，`--with-secrets` 還原會把它刪掉）。判斷用 `scripts/render-args.sh` 的 `wtb_secret_state`，和 `wtb_secret_present` 同一個標籤、同一個規則，只是分得出「未設定」和「podman 沒回答」。
- 這項修正之前做的加密備份可能帶有佔位 secret；用 `--with-secrets` 還原後它是內容隨機、沒有標籤的一般 secret，會被當成已設定。請在設定頁再清除一次，或用 `scripts/secret.sh clear 名稱` 刪掉它。

## 不在設定頁的項目

- `WOOW_WTB_*` 安裝參數（開放位址與埠、記憶體、CPU、程序數上限）：屬於平台自己管的設定，改設定檔後執行 `scripts/install.sh`。
- `WTB_FIRST_ADMIN_EMAIL`（首位管理員 email，只在還沒有管理員時套用一次）：用套件自帶的 Cockpit 管理頁（工具 → woowtechbot）或設定檔。
- HA 外掛的 `ingress_origin`（Home Assistant 網址）：Podman 沒有 HA Ingress，由手機可連線的服務網址推出，沒有欄位。
- 對外通道權杖 `tunnel-token`、`apps-tunnel-token`：用 `scripts/secret.sh`。
- 模型與金鑰、成員、配對與登出：在 woowtechbot 應用內或套件自帶的 Cockpit 管理頁操作。
