# Changelog

Versions are `<HA add-on version>-<Podman revision>`: the HA add-on image the edition runs, and
the revision of this repo's packaging on it.

## 0.1.14-1（草稿：基底固定值等 HA 0.1.14 發布後才產生）

**設定整理成 7 欄**（本人 2026-12-30 定案；HA 外掛、Podman、PaaS 一起改）。保留手機可連線的服務網址、Home Assistant 網址（Podman 由服務網址推出，沒有欄位）、伺服器名稱、時區、同時任務數、首位管理員 email、發布網站的獨立網址，行為不變、仍全部選填。拿掉下面 12 個設定，Podman 這一側把設定轉進容器的程式一起移除：

- 公司登入信代寄：`WTB_SIGNIN_RELAY_URL`、`WTB_SIGNIN_ACCESS_CLIENT_ID` 與 podman secret `woowtechbot-signin-relay-token`、`woowtechbot-signin-access-client-secret`。Podman 版不再寄 Email 驗證碼，成員用配對碼登入。Cockpit 管理頁的「Email 登入設定」改為「首位管理員設定」（只剩首位管理員 email），「Email 登入服務」一行拿掉；`cockpit/mail-settings.py` 只管 `WTB_FIRST_ADMIN_EMAIL`，不再碰 podman secret（檔名與主機上的安裝位置不變）。
- 模型輸出上限閘道：`WTB_LLM_GW_ENABLED`、`WTB_LLM_GW_UPSTREAM`，以及 OpenAI 相容模型輸出上限 `WTB_LLM_GW_MAX_TOKENS`。**直接模型連線的預設輸出上限仍是 32000**，由 HA 外掛的 launcher 內建（選項不存在時就是 32000），不再能調。原本把模型端點設成 `http://127.0.0.1:8092/v1` 的，升級前要改回上游網址。
- Android 直裝版遠端推播：`WTB_ANDROID_PUSH_ENABLED`、`WTB_ANDROID_PUSH_RELAY_URL` 與 podman secret `woowtechbot-android-push-credential`。
- 兩個 Odoo MCP 私密網址：podman secret `woowtechbot-apporo-odoo-mcp-url`、`woowtechbot-woow-prod-odoo-mcp-url`（容器內的兩個唯讀 Odoo 閘道不再啟動）。

升級與相容：

- `entry.cjs` 不讀上面的鍵，`WTB_*` 照舊不傳給應用；設定檔留著它們也能正常啟動，日誌與 `scripts/install.sh` 的設定檢查各寫一行「這些設定已在 0.1.14-1 移除、不再使用」並列出鍵名（不印值；舊範例檔原本的 `32000`、`false` 不算）。功能狀態檔與 Cockpit 頁不再出現這些功能名。
- bot 的容器不再掛任何 podman secret（`Secret=` 行與 `WTB_SECRET_LINES` 拿掉）。舊版留下的 5 個 secret 不會自動刪：`scripts/install.sh` 會提醒還留著哪些，`scripts/secret.sh list` 列成 `unused`，`scripts/secret.sh clear <名稱>` 可刪除（不能再 `set`）；舊版做的加密備份帶著它們，照樣能驗證與 `--with-secrets` 還原；`scripts/uninstall.sh --purge` 會一起刪。
- 共用核心（`config/core.lock.json`、補丁）不動：核心裡的公司登入信代寄與 Android 直裝版推播功能仍在（PaaS 正式站在用），Podman 只是不再有入口，環境變數不設就是關。
- 修正（舊問題，這次實測發現）：`scripts/restore.sh --with-secrets` 還原加密備份時，備份裡有、主機上已經沒有的 secret（例如用 `secret.sh clear` 刪掉的舊設定密鑰，或搬到新主機）在 podman 4.9 會失敗（`podman secret create --replace` 遇到不存在的名稱報「no secret data with ID」），整個還原退回。現在不存在的名稱改成直接建立。
- 更新 checkout 後要再執行 `sudo scripts/cockpit-page.sh install`，主機上的 Cockpit 管理頁才會換成新版（`scripts/cockpit-page.sh status` 的「管理員設定元件」一行會說明）。
- 測試：`tests/ha-suites.sh` 的 `signin`、`llm-gw` 兩項拿掉，改成 `model-output`（32000 仍在、閘道不啟動、舊設定不影響）；`tests/runtime.sh` 改查 Odoo 閘道不啟動、容器沒有掛 secret；`tests/derivative-file-smokes.sh` 不再帶 Odoo MCP 測試網址；CI 的設定檢查改驗舊鍵被忽略且只列鍵名。

版本：`VERSION`、`config/ha-base.json`、`scripts/common.sh` 的基底固定值與 `config/core.lock.json` 在這份草稿裡跟著下面的 0.1.13-1（HA 0.1.13，由 #38 決定），等 HA 0.1.14 上 GHCR 後再用 `scripts/prepare-ha-upgrade.py --release 0.1.14` 產生（照 0.1.12-1／0.1.13-1 的做法）。

## 0.1.13-1

基底改為 HA 外掛 0.1.13 的 amd64 映像（`ghcr.io/woowtech/amd64-woowtechbot:0.1.13`，42 層；manifest、config、HA commit 與映像發布 run 記在 `config/ha-base.json`）。`VERSION`、`config/ha-base.json` 與各處固定值由 `scripts/prepare-ha-upgrade.py --release 0.1.13` 依 GHCR 匿名讀回的原始 manifest／config 一次產生，`config/core.lock.json` 與 HA 0.1.13 的鎖檔逐位元組相同（共用核心 port `42311632`：LINE 補丁 0039 第 6 版、LINE 安全修正補丁 0049，加上客人對話隔離補丁 0051）。核心仍是 OpenMausBot 0.1.219，資料格式不變，原本的設定都不用改。0.1.12-1 沒有單獨發布，它的內容（見下一段，裡面也包含 0.1.9 到 0.1.11 的變更）併在這一版；從 0.1.8-1 更新時一次帶進。

- **安全修正：客人的對話不再碰得到你自己的 Codex／Claude 設定**（HA 0.1.13，共用補丁 0051；有用 Codex 當引擎、又開了 Bot API 或 LINE 的請更新）：
  - **重要修正（機器人用 Codex 時）**：以前客人的對話（Bot API、LINE）會啟動你在 Codex 設定檔 `config.toml` 裡自己加的外接工具（MCP）；其中只讀資料的工具不用你核准就會執行，讀到的內容可能被回給客人。現在客人的對話一律不啟動這些外接工具，也不帶你的 Codex 鉤子（hooks）、notify 程式、個人技能和 Codex 記憶。機器人在 woowtechbot 裡自己設定的工具照常可用。沒有在 Codex 設定檔加過外接工具的不受這個問題影響。
  - 在 Podman 版，「你的 Codex 設定」指的是資料卷 `woowtechbot-data` 裡的 `/data/.codex`（在 woowtechbot 裡登入 Codex 時建立，或你自己放進資料卷的設定）；容器只掛這個資料卷，主機上你自己帳號的 `~/.codex` 本來就不會被讀到。
  - 使用 Claude 的機器人原本就不受影響；這版另外加上第二道鎖：客人的對話固定不讀你的 Claude 個人設定。
  - 你自己的對話完全不變，外接工具和技能照常可用。
  - 如果 Codex 回報有 woowtechbot 關不掉的外接工具，客人那一輪會直接拒絕，並在對話裡說明原因（寧可不答，也不把工具交給客人）。
  - 已知限制：Codex 直接用 `/data/.codex`（裡面沒有登入檔）時，你個人的 `AGENTS.md` 文字仍會進到客人那一輪；不要在裡面寫不能讓客人知道的內容。
- **LINE：容器剛啟動的頭一兩秒**：以前這段時間 LINE 送來的訊息會被當成「找不到」，而且剛好在這時按下連接，其他機器人已存的 LINE 連線會被蓋掉。現在連線資料在開始收訊息前就讀好；啟動完成前到達的訊息回「暫時無法處理」（LINE 後台有開「重新傳送」才會再送一次）。`scripts/install.sh` 更新或 `systemctl --user restart` 後的頭幾秒就是這段時間。
- 降回 0.1.8-1 時（用升級前的備份還原），上面的修正與 0.1.12-1 段的 LINE 修正都會消失。

## 0.1.12-1（沒有單獨發布，內容併入 0.1.13-1）

基底改為 HA 外掛 0.1.12 的 amd64 映像（`ghcr.io/woowtech/amd64-woowtechbot:0.1.12`，42 層；manifest、config、HA commit 與映像發布 run 記在 `config/ha-base.json`）。`VERSION`、`config/ha-base.json` 與各處固定值由 `scripts/prepare-ha-upgrade.py --release 0.1.12` 依 GHCR 匿名讀回的原始 manifest／config 一次產生，`config/core.lock.json` 與 HA 0.1.12 的鎖檔逐位元組相同（共用核心 port `9cac8831`：LINE 補丁 0039 第 6 版＋LINE 安全修正補丁 0049）。核心仍是 OpenMausBot 0.1.219，資料格式不變。0.1.10-1 與 0.1.11-1 都沒有單獨發布，它們的內容（見下面兩段）併在這一版；從 0.1.8-1 更新時一次帶進：

- 0.1.9 的「所有設定都是選填」：設定沒填、只填一半或格式不對時只停用那一項，其他照常啟動（見 0.1.10-1 段最後一項）。
- 0.1.10 的 **LINE 頻道**（共用補丁 0039）：機器人可以直接回答 LINE 官方帳號的客人（見 0.1.10-1 段）。
- 0.1.11 的 LINE 修正（補丁 0039 第 6 版）：回答途中封鎖或中斷不再計數與推播、推播額度照連線者時區計算、卡片調整、「透過 LINE 傳送」標示、Webhook 交還更謹慎（見 0.1.11-1 段）。
- **LINE 頻道的安全修正**（HA 0.1.12，共用補丁 0049；已連線的 LINE 帳號不用重新設定，有連接 LINE 的請更新）：
  - **重要修正**：0.1.10 與 0.1.11 裡，客人的訊息如果讓機器人想做需要你核准的事（寫檔、上網搜尋，或機器人想問你問題），那段對話會停在等你按的卡上，一直占著機器人「同時對話」的名額，幾則這樣的訊息就能讓其他客人全部收到「訊息較多」。現在 LINE 對話裡這類要求一律當場自動拒絕，機器人改用文字回答，同一段對話會接著聊下去。
  - 因此機器人**不會替 LINE 的客人上網搜尋，也不會讀寫檔案**；卡片與說明照實修改（原本寫「可能會搜尋網路」）。你自己在客人的對話裡輸入時，機器人的核准要求同樣會被拒絕。
  - 客人封鎖官方帳號再加回，不會重置「每分鐘 10 則」的限制，也不會同時跑兩個回答；訊息傳太快的客人，「訊息較多」的提醒每分鐘最多一則。
  - 寫入硬碟失敗時會自動重試：中斷連線後，頻道不會在重啟後自己回來；設定也不會在重啟後變回舊的。
  - Webhook 入口更嚴：簽章形狀不對或宣告過大的內容，還沒讀就拒絕；讀取超過 10 秒就斷開。
  - 「設定 → 活動」會記下誰改了每月推播上限、誰改了客人看到的提示文字（不記文字內容）。
  - 卡片小修正：「還回去」時 LINE 已指向別處而沒有更動會明說；不再把這台自己以前的 Webhook 網址當成可以「還回去」的對象（**用 0.1.10／0.1.11 從另一台 woowtechbot 改接過來的帳號，更新後不再出現「還回去」按鈕，要改回去請到 LINE 後台手動改 Webhook**）；儲存失敗的訊息在重新編輯或存成功後消失；更新前就存在的 LINE 訊息也標示「透過 LINE 傳送」；「還回去」與「改由這個機器人接」幾乎同時按下時依序處理。
  - 降回 0.1.8-1 時（用升級前的備份還原），LINE 頻道與上面的修正都會消失。
- `tests/smoke.sh` 與 CI 的 `base-image` 工作照舊檢查 LINE 入口、LINE 卡片與 `chat.viaLine` 標示（HA 0.1.12 ≥ 0.1.11，會實際執行）。

## 0.1.11-1（沒有單獨發布，內容併入 0.1.13-1）

基底改為 HA 外掛 0.1.11 的 amd64 映像（`ghcr.io/woowtech/amd64-woowtechbot:0.1.11`，42 層；manifest、config、HA commit 與映像發布 run 記在 `config/ha-base.json`）。`VERSION`、`config/ha-base.json` 與各處固定值由 `scripts/prepare-ha-upgrade.py --release 0.1.11` 依 GHCR 匿名讀回的原始 manifest／config 一次產生，`config/core.lock.json` 與 HA 0.1.11 的鎖檔逐位元組相同（共用核心 port `ce86da96`，LINE 補丁 0039 第 6 版）。核心仍是 OpenMausBot 0.1.219，資料格式不變。如果 0.1.10-1 沒有單獨發布，它的內容（0.1.9 的選填設定、0.1.10 的 LINE 頻道，見下一段）併在這一版。

- LINE 頻道的修正與調整（HA 0.1.11，共用補丁 0039 第 6 版；已連線的 LINE 帳號不用重新設定）：
  - **修正**：客人在機器人回答途中封鎖官方帳號，或頻道在回答途中被中斷時，不會再替他計數、送出推播或開始新的回答。
  - **推播額度算得更準**：每月與每日的計數改用連線者所在的時區（原本是 UTC；0.1.10-1 連線的帳號，下次按「重新檢查」時會記下你的時區）；一次推播算 1 則；多位客人同時需要推播時不會超過上限；客人封鎖後再加回，當天的計數不會歸零。
  - **卡片**：「連線」按鈕不再被擠成兩行，兩個欄位上方有標籤；帳號已經接到別的服務時，提醒移到帳號名稱正下方，並明寫「尚未設定到 LINE」；顯示上次檢查的時間，收到 LINE 送來的訊息也會更新狀態；卡片每 30 秒自動更新統計。
  - 客人從 LINE 傳來的訊息，在對話裡標示「透過 LINE 傳送」（更新前就存在的訊息仍顯示「透過 Bot API 傳送」）。
  - 卡片多兩句提醒：不想讓客人知道的事不要寫進機器人的指示或記憶；你在客人的對話裡輸入的內容不會傳到 LINE，但機器人讀得到。
  - Webhook 的處理更謹慎：同一個 LINE 帳號中斷後重新連線，不會把自己上一次的 Webhook 網址誤認成「別的服務」；「中斷並把 Webhook 還給…」還的是最後被取代的那個服務，按下去之前先讀 LINE 目前的設定，已經在 LINE 後台改到別處就不去動；收到客人訊息時的自動檢查只讀不寫。
  - 降回 0.1.10-1 時，LINE 連線設定讀得回來，但推播的時區與計數會回到 0.1.10 的算法。
- `tests/smoke.sh` 與 CI 的 `base-image` 工作在 HA 映像 ≥ 0.1.11 時，多檢查網頁帶有「透過 LINE 傳送」的訊息標示（`chat.viaLine`）。

## 0.1.10-1（沒有單獨發布，內容併入 0.1.13-1）

基底改為 HA 外掛 0.1.10 的 amd64 映像（`ghcr.io/woowtech/amd64-woowtechbot:0.1.10`，manifest `sha256:6ce1823b…`，config `sha256:92bddfdf…`，42 層，HA commit `30dccce2`，映像發布 run 52531648911）。安裝時依發布紀錄核對全部 42 層；`VERSION`、`config/ha-base.json` 與各處固定值由 `scripts/prepare-ha-upgrade.py --release 0.1.10` 依 GHCR 匿名讀回的原始 manifest／config 一次產生，`config/core.lock.json` 與 HA 0.1.10 的鎖檔逐位元組相同。核心仍是 OpenMausBot 0.1.219，資料格式不變。0.1.9-1 沒有單獨發布，它的內容併在這一版。

- 新增 **LINE 頻道**（HA 0.1.10，共用補丁 0039）：機器人可以直接回答 LINE 官方帳號的客人。在機器人「連線」頁的 LINE 卡片貼上 Channel ID 與 Channel secret 後連線。需要 `WTB_PUBLIC_URL` 是 LINE 連得到的 https 網址、`/hooks/` 能從網際網路連入，容器要能連到 `api.line.me`。帳號原本接到別的服務（例如 Odoo 的 LINE 模組）時不會被蓋掉，要按「改由這個機器人接」才改接；推播補送有每月（預設 200 則）與每位客人每天 20 則的上限。客人的訊息照 Bot API 的方式處理，讀不到檔案與其他對話、不能用應用程式或執行指令，但機器人的指示與記憶每位客人都問得到。冷備份匯出整個資料卷，裡面有加密的 Channel secret 和它的金鑰，所以備份等於含有 Channel secret；搬到另一台主機前先在舊的那台中斷連線。說明見 README「讓機器人回答 LINE 官方帳號的客人」。
- HA 0.1.9 的受保護 Odoo MCP 同步兩個邊界情況（沒開連線時清理舊項目逾時或被拒只記警告、不停止）隨 HA 映像帶進來。
- CI 的 `base-image` 工作在建好 Podman 映像後，離線檢查映像裡的伺服器程式帶有 LINE 的 webhook 入口、網頁帶有 LINE 卡片與繁體中文提示；`tests/smoke.sh` 在主機上經本機入口送一個不存在的 LINE 位址，確認回 404「Unknown LINE channel」、GET 回 405（不需要 LINE 帳號）。
- 所有設定都是選填（依 HA 0.1.9）。設定頁的「時區」「同時任務數」不再必填（留空用 Asia/Taipei、3），
  每一項說明都標「選填」並寫明留空的行為。容器進入點 `entry.cjs` 不再因設定擋下啟動：開關打開但欄位沒填、
  只填一半或格式不對（Android 推播、公司登入信代寄、Cloudflare Access、模型輸出上限閘道、服務網址、發布網站網址、
  首位管理員 email、Odoo MCP 網址）時，只有那一項不啟用，其他照常啟動；數值類設定格式不對時改用預設值。每一項寫一行
  日誌（功能名＋原因代碼，不含任何設定值或密鑰），並寫入 `/data/.woowtechbot-feature-status.json`
  （`woowtechbot-feature-status-v1`），Cockpit 的 woowtechbot 頁在「服務狀態」列出「XX 未啟用：…」。
  `entry.cjs --check` 因此只在映像本身拒絕預設值時才回 78。安裝參數 `WOOW_WTB_*` 留空時用預設值；第一次執行
  `install.sh` 直接用預設值安裝啟動（`--review-first` 保留舊的「先停下來看設定檔」）。`check-public.sh` 在沒設
  `WTB_PUBLIC_URL` 時說明只能用瀏覽器＋Cockpit 配對，不再當成錯誤。沒填首位管理員 email 時，第一個用 Cockpit 頁
  一次性配對碼登入的人就是管理員（配對碼一律帶管理員權限，行為不變，補上測試與說明）。

## 0.1.8-1

應用程式核心從 0.1.207 更新到上游 OpenMausBot 0.1.219，沿用同一套 woowtechbot 補丁（品牌、關於頁、繁體中文、整合修正、檔案產生與預覽、工作區暫存、訊息下載沙盒）。基底固定為 HA 外掛 0.1.8 的 amd64 映像，安裝時依發布紀錄核對全部 41 層；`VERSION`、`config/ha-base.json` 與各處固定值由 `scripts/prepare-ha-upgrade.py` 依發布紀錄一次產生，`config/core.lock.json` 與 HA 0.1.8 的鎖檔逐位元組相同。

上游 0.1.208 到 0.1.219 帶進來、與這個版本有關的變更：

- 安全：讀附件時拒絕符號連結；附件內容和外部研究工具的輸出標成不可信，降低提示注入風險；安全底線擋下 `curl … | sh`；MCP 與連接器轉址時不再帶上金鑰；升級 3 個有公開漏洞公告的依賴；修正金鑰遮蔽，朗讀內容也會遮蔽；發布頁 id 限定在所屬 bot。
- 穩定性：長指令與長回覆不再卡住伺服器；長對話打字時串流較順；對話很多時啟動較快；斷線重連後保留回覆。
- 模型：支援 Claude Opus 5.6、Sonnet 5.6 與 1M 上下文；模型下架時會提示；vLLM、OpenRouter、DeepSeek 內容過長時自動縮短。
- 團隊：團隊收件匣、團隊用量上限與花費頁（新的團隊版面，可在設定切回舊版）、部門筆記審核。
- 檔案：Word 預覽改用頁面版面；附件容量預設 4 GiB，可調整。
- Antigravity：多項修正。

這個 repo 的變更：

- `scripts/prepare-ha-upgrade.py` 與 `scripts/test-local-core.py`：共用核心改版時，先同步 `config/core.lock.json` 再提出固定值更新；原本舊的 `CORE_SHA256` 會讓兩支工具在讀取固定值時就停下。其他情況仍照舊要求核心鎖檔與固定值一致。
- CI 的 `base-image` 工作在建好 Podman 映像後，取所採用 HA 版本同一個 commit 的檔案產生與檔案交付 smoke（`scripts/file-generation-smoke.py`、`scripts/file-delivery-smoke.mjs`），以套件自己的啟動程式和範例設定，在無網路、用全新暫存資料卷的容器裡跑一遍（`tests/derivative-file-smokes.sh`）。只建置，不推送映像。
- 品牌：應用程式「關於」裡的 GitHub 與「版本發布」連結、說明選單的「新功能」「傳送意見回饋」改連本 repo（WOOWTECH/Woow_podman_woowtechbot 的首頁、Releases 與 Issues），不再連 HA 外掛；「關於」另有一個「OpenMausBot」連結連到上游，文件與授權仍連上游，「以 OpenMausBot 開放原始碼專案為基礎打造（Apache License 2.0）」的聲明保留。做法是啟動程式 `entry.cjs` 一律把 `OMB_PRODUCT_REPOSITORY` 設成本 repo（核心 0.1.219 起支援），`tests/smoke.sh` 會從 `/api/brand` 核對。帳號頁標題等其他字樣由 HA 映像的品牌層處理，這裡沿用。
- 品牌：「關於」第一行顯示本套件的版本與核心版本，例如「woowtechbot 0.1.8-1（核心 OpenMausBot 0.1.219）」。`image/Containerfile` 以 `ENV OMB_EDITION_VERSION="${WTB_VERSION}"`（即 `VERSION`）蓋過 HA 映像設的外掛版號；`scripts/verify-adopted-image.py` 在安裝時確認映像的 `OMB_EDITION_VERSION` 等於要安裝的版本，`tests/smoke.sh` 從 `/api/brand` 的 `editionVersion` 核對。
- Settings engine 2.0.8 (byte-identical to Woow_cockpit `app-settings/`, SHA-256 pinned by the tests): after a settings
  change's `try-restart` reports success, the units are watched for 15 seconds; a unit that stops, fails or is
  restarted again and again by systemd in that time (new settings that make the app exit right after it starts)
  now counts as a failed run and is rolled back (2.0.7 could not see it). A run that restarts units therefore takes
  about 15 seconds longer. The settings page no longer lists units this host does not have, or oneshot jobs a
  timer runs, as "waiting for a restart". Coming from 2.0.4, this also brings 2.0.5-2.0.7: custom env names are compared in their canonical form
  too (2.0.5), first-install fields stay protected when the install markers cannot be confirmed (2.0.6),
  `podman secret create` leaves out `--replace` for a missing secret (podman 4.9.3 refuses it), and a failed
  settings run puts the changed env keys back and applies them again (page: 已回退) (2.0.7). Requires a Cockpit that binds replays for engine 2.0.8
  (`BOUND_REPLAY_ENGINES`): update Cockpit first.
- 升級前照舊：停寫、另存冷備份，並以 0.1.7-1 實測還原一次。0.1.208 到 0.1.219 沒有新的資料格式轉換，但回到 0.1.7-1 仍需要升級前的那份備份。

## 0.1.7-1

- Pin HA 0.1.7 and verify all 41 amd64 base layers against the release receipt.
- Use application core 0.1.207 and the verified Linux amd64 Antigravity CLI 1.5.32.
- Before upgrading, stop writes and test a cold restore with the previous version.
  Rolling back a converted workspace requires that pre-upgrade backup.

## 0.1.7-rc.33-1 (candidate)

- Use the public amd64 HA rc.33 release pinned by manifest, config and layer chain. Verify the image before building the local wrapper.
- Retain the prior package and pre-upgrade backup together. See [the rollback procedure](docs/rc33-base.md).

### Phone pairing QR

- The phone pairing QR (the terminal's `scripts/pair.sh phone` and the package's own Cockpit page) encodes
  `<WTB_PUBLIC_URL>/pair#code=<one-time code>` like HA rc.28 and later, instead of the legacy
  `openmausbot://pair?` invite. The Cockpit page's 「開啟 App」 link keeps the legacy invite, and a code that
  cannot be drawn is still cancelled. A `WTB_PUBLIC_URL` that is not http(s) is refused before a code is made.
  `pair.cjs` is copied into the image, so this takes effect with the next image revision. See
  `docs/phone-qr-parity-20261202.md`.

### Cockpit settings page

- Settings engine 2.0.4 candidate: refuse settings, actions and retries when systemd state cannot be confirmed, before writing settings or starting a job; pinned by SHA-256.

- Settings engine 2.0.3 candidate (Woow_cockpit commit `07c1731e0087e78274d846d540e377fc8159e379`): bound replay checks the observed run ID under the settings lock; new run IDs include random entropy. Legacy unbound replay remains available to old clients.

- The Cockpit 「應用軟體」 page can show and change this package's settings (app settings protocol v2, the
  three-platform settings parity): `scripts/settings.py` runs the shared engine, vendored byte-identical at
  `scripts/lib/woow_app_settings.py` (Woow_cockpit `app-settings/` 2.0.1), as the bot's owner against
  `config/settings.json`. Names and wording follow the HA add-on and PaaS; see `docs/settings-page.md`.
- Settings engine 2.0.2 (byte-identical to Woow_cockpit `app-settings/`, SHA-256 pinned by the tests): numbers beyond 2^53 are refused instead of failing the settings page; a podman failure shows a secret as unknown (`secret-unknown`) instead of not set, and clearing it is refused; apply checks the whole request and every env file it rewrites before the first secret is written, and a later failure says exactly what was stored (`partial`), which 重新套用 then applies; 重新套用 asks the run's confirmations again (`{"confirm": true}`). The tests' fake podman answers a missing secret with podman's own "no such secret" message.
- Server name, timezone, concurrent turns and the output-token ceiling restart the bot. The settings the entry
  point checks against each other or that render the unit (public and published URL, model gateway, sign-in mail
  relay, Android push and the five credentials) re-run `scripts/install.sh --restart`, whose throwaway-container
  check refuses an inconsistent combination before the running container is replaced.
- `scripts/install.sh --restart`: restart the bot even when units and settings look unchanged (a credential
  replaced in its podman secret changes neither). `install.sh` records the checkout in
  `~/.config/woowtechbot/package-dir` (0600) for the Cockpit page; a plain `scripts/uninstall.sh` removes it.
- A podman secret labelled `io.woowtech.placeholder=true` (what the settings page leaves when it clears a
  credential: it never deletes one) counts as unset: no `Secret=` line, not mounted for the settings check,
  `scripts/secret.sh list` shows it as unset.
- The same rule now holds in the two places that still went by "the secret exists": the package's own Cockpit
  page (Tools > woowtechbot, `cockpit/mail-settings.py`) shows a placeholder sign-in mail token as not set, so a
  relay URL cannot be saved on top of random data, and a new token replaces the placeholder; and the encrypted
  cold backup (`scripts/backup.sh --age-recipient`, and the pre-restore copy of `scripts/restore.sh`) no longer
  carries placeholder secrets, so `--with-secrets` cannot bring one back as an ordinary credential. A secret that
  podman cannot be asked about stops the backup; it is never skipped. New `wtb_secret_state` in
  `scripts/render-args.sh`; `scripts/cockpit-page.sh status` reports whether the host's sign-in mail helper is the
  repo's copy (re-run `sudo scripts/cockpit-page.sh install` to update it). Backups made before this change may
  still carry placeholders: clear them again after a `--with-secrets` restore. See `docs/settings-page.md`.
- Nothing in the image changes, so VERSION and the image tag stay as they are.

## 0.1.7-rc.27-2

- Use woowtech brand blue #6183FC for the shared bubble helmet web and iPhone icons. Transparent backgrounds and the 25% bubble are preserved; PaaS and HA use the same bytes.
- Add the same transparent icon to the Cockpit page heading and favicon; install it with the page.
- Accept and upgrade the earlier transparent blue icons from HA rc.27, including their content-versioned URLs.

## 0.1.7-rc.27-1 (local candidate)

- Pin the HA rc.27 linux/amd64 GHCR manifest digest. HA rc.27 ships the transparent icons of rc.26-2 byte for byte
  (web manifest included), so `brand.cjs` only checks them (already in place, 7 addresses). Outside /app/dist the
  image equals rc.26. The rc.27 pages and script pieces become test fixtures; rc.25 and rc.26 bases end up with
  the same pages. See `docs/validation/podman-rc27-1-candidate-20261129.json`.
- Installed on the formal instance on 2026-11-29 19:08 +08 (one restart, 5.7 s; no visible change); see
  `docs/validation/podman-rc27-1-deployed-20261129.json`.

## 0.1.7-rc.26-2 (local candidate)

- The web app icons lose their white tile (owner, 2026-11-29: 「favicon圖例都要去用去背的」「像網站上面的」): the
  browser tab, About, settings and web manifest icons are the bubble helmet on a transparent background, as the
  avatars are drawn on the site, scaled to 90 % of the icon. The iPhone home screen icon keeps its white square,
  because iOS fills transparent pixels with black; it is the same file as before.
- `brand.cjs` knows two earlier icon sets and replaces either: the PaaS woowtech bot icons (HA rc.25 and older)
  and the white-tile helmet of HA rc.26 (kept in `tests/fixtures/brand/tile-icons`). On the pinned rc.26 base it
  copies the three transparent icons and moves 7 addresses; the iPhone icon and its address stay.
- Same HA rc.26 base digest. See `docs/validation/podman-rc26-2-transparent-icons-candidate-20261129.json`.
- Installed on the formal instance on 2026-11-29 18:32 +08 (one restart, 6.9 s); see
  `docs/validation/podman-rc26-2-deployed-20261129.json`.

## 0.1.7-rc.26-1 (local candidate)

- Pin the HA rc.26 linux/amd64 GHCR manifest digest. HA rc.26 changes only the web app front end: its four icons
  are the bubble helmet files below, byte for byte, with the same ?v= addresses, so `brand.cjs` only checks them
  (brand: bubble helmet icons already in place). Outside /app/dist the image is the same as rc.25.
- rc.25-2 (below) was a local candidate only and never ran on the formal instance.
- Installed on the formal instance on 2026-11-29 17:10 +08 (one restart, 7.5 s) with `WTB_LLM_GW_ENABLED=false`:
  the in-container model gateway left on since the 2026-11-26 test is off again, as on HA and PaaS. See
  `docs/validation/podman-rc26-1-deployed-20261129.json`.

## 0.1.7-rc.25-2 (local candidate, superseded by rc.26-1)

- The web app's icons are the bubble helmet of the bot avatars (patch 0019): blue #377FE6, circle outline,
  idle face, on a white tile. They show in the browser tab, About, settings, the web manifest (Android home
  screen, splash screen) and the iPhone home screen. The HA rc.25 base still serves the PaaS woowtech bot
  icons (blue tile, robot), so `brand.cjs` checks those four files, copies the bubble helmet icons of
  `image/rootfs/opt/woowtechbot-podman/brand` over them while the image is built, and moves every icon
  address in index.html, the web manifest and the About and settings scripts to `?v=<hash of the new file>`.
  It writes nothing when a base has other icons or asks for them differently, and only checks once a base
  ships the same files.
- `image/brand/make-icons.mjs` draws the icons with the avatar spec. The previous icons are kept in
  `tests/fixtures/brand/paas-icons` for the tests; the rc.14, rc.20 and rc.21 fixtures are replaced by rc.25.
- Same HA rc.25 base digest; no change to the entry, pairing or health layers.
- See `docs/validation/podman-rc25-2-helmet-icons-candidate-20261129.json` for the survey of every picture in the
  web app, the image diff against rc.25-1 and the browser acceptance.

## 0.1.7-rc.25-1 (local candidate)

- Pin the HA rc.25 linux/amd64 GHCR manifest digest. HA rc.25 carries the shared patches 0019 (bubble-helmet
  avatars, the owner's 2026-11-29 decisions) and 0020 (458 Traditional Chinese strings). No Podman code changes:
  the entry, pairing, health and brand layers are the same as rc.23-1.
- See `docs/validation/podman-rc25-bubble-helmet-candidate-20261129.json` for the image, the cold backup, the
  isolated data clone and the browser acceptance against the avatar spec.
- Installed on the formal instance on 2026-11-29 (one restart, 17 s); see
  `docs/validation/podman-rc25-1-deployed-20261129.json`.

## 0.1.7-rc.23-1 (local candidate)

- Pin the authenticated HA rc.23 linux/amd64 GHCR manifest digest and build the Podman entry layer
  directly on it. The Podman derived image is installed locally; registry publication is pending.
- Enable the per-installation Android push relay using a Podman secret. Preserve existing bots,
  sessions and the original phone's registration through a cold backup and image upgrade. The
  server and relay registration have been verified; phone FCM receipt awaits new Android ready.
- See `docs/validation/podman-rc23-digest-deployed-20261126.json` for the exact image, backup,
  isolated data-clone and formal runtime checks.

## 0.1.7-rc.22-2 (unreleased)

- Cold `scripts/backup.sh` stops the bot, exports the data volume and settings into a private,
  checksummed directory, then starts it again. `--age-recipient` encrypts the volume and settings
  and includes encrypted Podman secrets for recovery on another host. No secret plaintext is
  written to a backup file.
- `scripts/restore.sh` checks checksums, the archive paths and the HA image pin before stopping
  anything. It retains a pre-restore backup, imports the saved volume and settings, optionally
  restores age-encrypted secrets, runs the installer and smoke checks, and attempts to roll back
  on failure. `--verify-only` checks an archive without touching the service.
- Real Podman volume round trips with SQLite, symlinks and a synthetic encrypted secret; malformed
  archives and changed checksums are rejected. The live N100 completed a cold backup and full
  restore on the HA rc.22 image, with its existing bots and sessions intact.

## 0.1.7-rc.22-1 (2026-11-26)

- Use the HA rc.22 image pinned by OCI index, bringing PaaS avatar patch 0017 to Podman: ten common
  bodies, ten expressions and black/white face controls, with old festival IDs safely rendered as
  a generic robot. Both editors, saved state and uploaded avatars were checked in a real browser.
- Accept and preserve the HA image's per-file content hashes for icons and the web manifest.
- See `docs/validation/podman-rc22-avatar-20261126.json` for installed-instance acceptance.

## 0.1.7-rc.20-1 (2026-11-26)

- Add the `llm-gw` acceptance suite: the matching HA gateway tests plus the real Podman entry point,
  default-off behavior, configured limits, loopback binding, request forwarding, streaming,
  cancellation, errors, restart, log redaction and container exit on gateway failure. Uses only a
  synthetic upstream in isolated containers. README explains endpoint selection and the remaining
  real-model acceptance; the installed bot's gateway remains off.
- The base is now the HA add-on image 0.1.7-rc.20 (pinned by digest), up from rc.14. rc.19 took over the
  PaaS edition's rebrand: the woowtech bot icons, the name woowtechbot in page titles, the web manifest
  and the texts, and for a new install a chief of staff called woowtechbot instead of MausBot. rc.20 adds
  the PaaS patch 0016: a production build shows none of upstream's promotions (team plan, Grok Bot, MausBot
  Cloud, Product Hunt, Boat and ModelGo offers, GitHub star, the update question, remote announcement cards)
  and no Announcements page or menu entry. The upstream source (0.1.169), the add-on code and the options
  are the same as in rc.14. rc.15 to rc.17 (a built-in Hermes engine, since withdrawn) are not used.
- The icon files are no longer copied into the image: `brand.cjs` checks that the base has them (the
  build stops when it does not) and still gives the icon addresses `?v=<hash>`. `image/brand` keeps
  reference copies for the checks.
- README: how to rename a chief of staff that was already created (its name is stored in the data).
- Left as in PaaS: about a hundred texts that name MausBot on purpose (the phone app, MausBot Cloud,
  accounts, links to upstream), and the phone app's own icon and opening screen.

## 0.1.7-rc.14-5 (unreleased)

- The web app has the woowtech bot icons of the PaaS edition instead of the MausBot ones of the HA
  image: the browser tab, the About dialog, the settings, and the icon and opening screen of the app
  added to a phone's home screen. `image/brand` holds the four files, byte for byte the ones PaaS
  serves. `brand.cjs` checks them at build time, gives iPhone home screens the name woowtechbot and
  asks for the icons with `?v=<hash>`, so Cloudflare and browsers do not keep showing a cached MausBot
  icon. The build stops when a new base changes the lines it edits.
- README: the phone App (MausBot, from the app stores) keeps its own icon and opening screen, which
  cannot be changed here; how to put the web app on a phone's home screen instead, as PaaS advises.
- Tests: `tests/brand.test.cjs`. `tests/smoke.sh` and `scripts/check-public.sh` check that the icons
  arrive, the latter through Cloudflare.
- 0.1.7-rc.14-4 was a test build that was withdrawn; the number is not used again.

## 0.1.7-rc.14-3 (unreleased)

- Cockpit page (`cockpit/`, `sudo scripts/cockpit-page.sh install`): the HA add-on's administrator
  page in Cockpit's Tools, for the members of the administrator group with administrative access on.
  Browser and phone pairing (QR code, server address, code, countdown, copy, cancel), the bot's status
  (container, versions, addresses, AI connections, first administrator and email sign-in settings)
  and the signed-in devices, with sign-out. A root helper runs podman as the bot's account and
  `pair.cjs` inside the container, never restarts or changes the bot, gives each administrator codes
  of their own and logs every change (`journalctl -t woowtech-cockpit-woowtechbot`) without the code.
  Non-administrators get neither the page nor its files.
- `scripts/pair.sh devices` and `signout DEVICE`. `pair.cjs state` (the page's view, never a code) and
  `--by ACCOUNT` (an administrator's own codes).
- A new code that cannot be shown (the QR code cannot be drawn) is cancelled instead of left usable.
- The browser pairing text says to press 「連線」.
- Tests: `tests/test_cockpit_helper.py` (the helper with a fake podman, the real `pair.cjs` and a
  stand-in app), `tests/page.test.cjs` (static checks of the page), and `tests/cockpit-lab.sh` with
  `tests/cockpit-page.cjs`: the page in a real Cockpit 362 with sudo and rootless Podman, in a
  throwaway container, driven by Playwright.

## 0.1.7-rc.14-2 (unreleased)

- Optional Cloudflare Tunnel connectors of the bot's own (`quadlet/optional`): `woowtechbot-tunnel`
  (bot address, and the published site when both are routes of one tunnel) and
  `woowtechbot-apps-tunnel` (the published site on a tunnel of its own). Installed only while their
  token secret is set (`scripts/secret.sh set tunnel-token` / `apps-tunnel-token`) and removed when it
  is cleared. They join the bot's private network, publish nothing on the host, and the token never
  reaches the bot's container. A bad token is reported and leaves the bot running.
- `scripts/check-public.sh`: checks the public addresses from the outside (TLS, no Access login in
  front of the bot, the login boundary and no-store, no pairing codes from outside, the published
  site's isolation); `--pairing` also signs in once with a one-time code over the public address.
- `WTB_SERVER_NAME`: the label of this server in the apps, as `bot.serverName` on PaaS. Without it the
  label is the container's host name, `woowtechbot`, the same as a PaaS service's default.
- `install.sh --dry-run --set` no longer reports a setting as set. Its settings check now sees the `--set`
  values. README: put the sign-in relay token in first, then set the relay URL (the other way round is
  refused half-way); who may sign in with an emailed code.
- `tests/ha-suites.sh`: runs the HA add-on's own suites from a checkout of the matching release
  (tools, published apps in both modes before and after a restart, the email sign-in flow against a
  mail stand-in). `tests/public.sh`: check-public.sh against a TLS stand-in for the tunnel, and
  against a broken set-up that it must reject.

## 0.1.7-rc.14-1 (2026-11-24)

- First Podman edition: the HA add-on image `ghcr.io/woowtech/amd64-woowtechbot:0.1.7-rc.14`,
  pinned by digest, plus an entry point that does what the HA Supervisor does there: it builds
  `/data/options.json` from `~/.config/woowtechbot/woowtechbot.env` and the optional podman
  secrets, checks them against the add-on's `config.yaml` schema and with the add-on's own
  validators (exit 78 and the setting's name on a bad value), and then runs the add-on unchanged.
- Credentials never reach the data volume or the bots: the options live on a private tmpfs
  (`/data/options.json` is a link to it), the podman secrets are mounted root-only, and the add-on
  and the bots it runs get no `WTB_*` variables.
- `scripts/pair.sh` gives the host administrator the HA administrator page's pairing codes: browser
  code and link, phone QR (drawn in the terminal), server address and code, list and cancel. Codes
  last 10 minutes, work once, and a new code replaces this tool's unused code of that kind.
- Rootless Quadlet unit on a private network, only the entrance published (127.0.0.1:18799 by
  default) and the published-apps site when `WTB_PUBLISHED_URL` is set; never 8099 or 8799, never
  host networking. Limits 4 GiB (no swap), 2 CPUs, 4096 pids, 3 turns at once; 512 MiB `/dev/shm`.
- `scripts/install.sh` (idempotent; `--gh-auth` pulls the private base with the gh token without
  writing it to disk), `scripts/uninstall.sh` (`--purge` keeps a final backup), `scripts/secret.sh`.
- Live checks on a host: `tests/smoke.sh` (24 checks: unit, ports, tmpfs options, root-only
  secrets, the app's processes, limits, the owner API not reachable through the entrance, one-time
  pairing, the code in no log) and `tests/runtime.sh` (the HA add-on's runtime verification on the
  Podman path in a throwaway container: Odoo MCP read-only gateways from root-only secret files,
  unpaired and forged-ingress requests refused, engine versions).
