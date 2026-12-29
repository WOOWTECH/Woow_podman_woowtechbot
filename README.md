# woowtechbot for Podman

套件 `0.1.11-1` 使用 [HA 0.1.11 的固定映像](config/ha-base.json) 和 [0.1.219 共用核心](config/core.lock.json)（含 LINE 頻道補丁 0039）。安裝時核對發布紀錄、架構、映像識別碼與全部 42 層的雜湊及順序。實機紀錄保留當時測試的版號。

woowtechbot 是 WOOWTECH 的團隊 AI 助理，基於 [OpenMausBot](https://github.com/milind-soni/OpenMausBot) 開源專案（Apache-2.0）。這個 repo 讓它以 rootless Podman（Quadlet、systemd --user）在自己的 Linux 主機上執行。功能以 woowtechbot 的 Home Assistant 外掛版與 WOOW PaaS 雲端服務版為準，三個版本要一致。

> **狀態：正式主機自 2026-12-06 起執行 `0.1.7-rc.31-2`（[部署紀錄](docs/validation/podman-rc31-2-deployed-20261206.json)），核心與兩個對外網址已在實機上驗證。** 較早版本驗過的項目：Pixel Tablet 的手機 App 配對、聊天、附件上下傳與背景通知（2026-11-24）；測試模式 Email 登入（2026-11-25）；冷備份與還原、真模型長回覆、POCO 手機的完成推播送達與點擊返回對話、正式模式的登入信寄達但沒有在時效內驗碼（2026-11-26）；正式資料匯入臨時資料卷並離線啟動（2026-11-30）。還沒驗的項目見[2026-11-30 的現況與剩餘驗收](docs/validation/podman-current-status-20261130.md)。

2026-11-26 的 [HA／Podman 雙邊實測對照](docs/validation/podman-ha-parity-20261126.json) 記錄 Podman 30 輪真模型、公開附件與發布頁、配對碼與 QR 解碼，以及重啟和冷還原後的原 bot 回覆；也逐項標明仍需上游代寄服務、Cockpit 管理員瀏覽器或平板實體操作的驗收。

## 它怎麼運作

Podman 版直接執行 HA 外掛 0.1.11 的映像（以 `scripts/common.sh` 的固定 image config ID 核對），外面只加一層 Podman 啟動程式。在 HA 上，Supervisor 會把外掛設定寫成 `/data/options.json` 並先檢查一遍；Podman 沒有 Supervisor，所以這一層做同樣的事：

1. 讀 `~/.config/woowtechbot/woowtechbot.env` 的 `WTB_*` 設定，以及選用的 podman secret；
2. 照 HA 外掛 `config.yaml` 的規則檢查，再用外掛自己的檢查程式檢查；沒填齊或格式不對的功能不啟用（日誌寫一行功能名與原因代碼），其他照常啟動；
3. 把設定寫到容器內的私有 tmpfs，`/data/options.json` 只是連結，所以帳密不會留在資料磁碟或它的備份裡；
4. 執行 HA 外掛原本的程式，程式不做任何修改。建置映像時檢查網頁用的是 PaaS 相同的 woowtech bot 圖示；HA rc.22 已帶內容雜湊網址，Podman 會保留它（見「圖示」）。

## 需求

- x86_64 主機（映像只有 amd64）、rootless Podman 4.9 以上（Ubuntu 24.04）、systemd user 與 linger。
- 映像約 6.6 GiB，資料建議至少留 20 GB；容器預設上限 4 GiB 記憶體、2 核。
- [升級前的備份與復原](docs/core-upgrade.md)說明資料格式限制。首次啟動 0.1.219 之前，請先停寫、另存冷備份，並在隔離環境以原版實測還原。

## 安裝

```bash
git clone https://github.com/WOOWTECH/Woow_podman_woowtechbot.git
cd Woow_podman_woowtechbot
scripts/install.sh            # 建立設定檔（全部用預設值）、建置、檢查設定、啟動
scripts/pair.sh browser       # 取得瀏覽器一次性配對碼，登入後就能使用
```

所有設定都是選填（0.1.9 起）：什麼都不填也能安裝、啟動，用瀏覽器配對登入使用。想先看過設定檔再安裝，第一次執行時加 `--review-first`（只建立設定檔就停下）。舊的 `--accept-defaults` 仍可使用，效果與預設相同。

`install.sh` 可以重複執行，沒有變更就不會重啟。改了設定或密鑰後，再執行一次即可套用。

## 設定

設定檔每一行都是 `KEY=VALUE`。下表的 `WTB_*` 設定和 HA 外掛的選項同名同義，全部都是選填，留空就用預設值。

開關打開但對應欄位沒填、只填一半或格式不對時（例如 Android 推播、公司登入信代寄、模型輸出上限閘道、Cloudflare Access），服務照常啟動，只有那一項不啟用：日誌寫一行「功能名＋原因代碼」，Cockpit 的 woowtechbot 頁「服務狀態」列出「XX 未啟用：缺少／格式不對 …」。日誌與頁面都不會出現設定值或密鑰。原因同時寫在資料卷的 `/data/.woowtechbot-feature-status.json`（格式 `woowtechbot-feature-status-v1`，只有功能名、`enabled` 與原因代碼）。數值類設定（同時任務數、輸出上限、時區、伺服器名稱）格式不對時改用預設值，同樣列出。

| 設定 | HA 外掛選項 | 說明 |
|---|---|---|
| `WTB_PUBLIC_URL` | `public_url` | 選填。手機與其他瀏覽器使用的網址，例如 `https://bot.example.com`。設為 HTTPS 才會啟用「發布網站」。沒填時瀏覽器照常可用（在主機上或經 Cockpit 頁配對），手機配對要等填了這個網址 |
| `WTB_PUBLISHED_URL` | `published_url` | 選填。發布網站專用的另一個 HTTPS 網址，要用不同的網域 |
| `WTB_SERVER_NAME` | （PaaS 的伺服器名稱） | 選填。App 裡顯示的名稱；同時用 PaaS 或 HA 版時，用它分辨是哪一台 |
| `WTB_FIRST_ADMIN_EMAIL` | `first_admin_email` | 選填。系統還沒有管理員時，用這個信箱建立第一位管理員，只套用一次。沒填時，第一個從 Cockpit 頁（或 `scripts/pair.sh browser`）用一次性配對碼登入的人就是管理員：這些配對碼一律帶管理員權限 |
| `WTB_SIGNIN_RELAY_URL` | `signin_relay_url` | 選填。公司代寄登入信的網址；權杖放在密鑰 `signin-relay-token` |
| `WTB_SIGNIN_ACCESS_CLIENT_ID` | `signin_access_client_id` | 選填。代寄網址前若有 Cloudflare Access，填它的 client id；secret 放在密鑰裡 |
| `WTB_LLM_GW_MAX_TOKENS` | `llm_gw_max_tokens` | 選填。OpenAI 相容模型的輸出上限，預設 32000 |
| `WTB_LLM_GW_ENABLED`、`WTB_LLM_GW_UPSTREAM` | `llm_gw_enabled`、`llm_gw_upstream` | 選填。模型請求閘道（`http://127.0.0.1:8092/v1`）；開啟但沒填網址時閘道不啟用 |
| `WTB_ANDROID_PUSH_ENABLED`、`WTB_ANDROID_PUSH_RELAY_URL` | `android_push_enabled`、`android_push_relay_url` | 選填。離線 Android FCM 通知；預設關閉，要用時需本安裝專屬的 `android-push-credential` Podman secret 與 HTTPS `/v1/android-push` relay，沒填齊時推播不啟用 |
| `WTB_TURNS_MAX_RUNNING` | （HA 為 auto） | 選填。同時執行的對話數，預設 3；PaaS 是 5 |
| `TZ` | （HA 跟隨 HA 的時區） | 選填。時區，預設 `Asia/Taipei` |

`WOOW_WTB_*` 是安裝參數：開放的位址與埠（預設 `127.0.0.1:18799`，發布網站用 `18781`），以及記憶體、CPU、程序數的上限（預設 `4g`、`2`、`4096`）。留空或拿掉該行時用預設值。

## 密鑰

帳密一律存成 podman secret，不寫進設定檔。容器內只有 root 讀得到；bot 以 `maus` 身分執行，讀不到。

```bash
scripts/secret.sh list
scripts/secret.sh set signin-relay-token        # 公司代寄登入信的權杖（wtbha1.…）
scripts/secret.sh set signin-access-client-secret
scripts/secret.sh set apporo-odoo-mcp-url        # 選填：Odoo MCP 唯讀
scripts/secret.sh set woow-prod-odoo-mcp-url
scripts/secret.sh set android-push-credential  # 僅使用這個 Podman 安裝專屬的 relay credential
scripts/secret.sh set tunnel-token               # 選填：bot 自己的對外通道（見「對外網址」）
scripts/install.sh                               # 套用
```

## 配對

```bash
scripts/pair.sh browser   # 瀏覽器一次性配對碼與連結
scripts/pair.sh phone     # 手機 App：終端機顯示 QR，另附伺服器網址與配對碼（需要 WTB_PUBLIC_URL）
scripts/pair.sh list
scripts/pair.sh cancel browser|phone|all
scripts/pair.sh devices   # 登入中的裝置
scripts/pair.sh signout 裝置代號
```

規則和 HA 管理員配對頁相同：配對碼 10 分鐘內有效、只能用一次，取得管理員權限；同一類重新產生時，舊的那組會作廢；取消不會讓已登入的裝置登出。配對碼只顯示在你的終端機，不會寫進日誌。

手機 QR（終端機與套件自帶的 Cockpit 管理頁）使用 `WTB_PUBLIC_URL` 的 origin 與 `/pair#code=…`，和 HA rc.28 之後的 scanner 格式一致；App 的掃描器只接受 HTTPS，網址是 `http://` 時請改手動填入伺服器網址與配對碼。Cockpit 的「開啟 App」仍保留舊的 `openmausbot://pair?…` 連結。配對碼放在 fragment，不會成為網址查詢參數。此修正的本機測試與未完成驗收見 [QR 對齊紀錄](docs/phone-qr-parity-20261202.md)。

在瀏覽器打開配對連結後，配對碼會自動帶入，按「連線」就會登入。頁面上「在伺服器上執行 npx openmausbot pair」是上游的說明文字；在 Podman 上請改用 `scripts/pair.sh browser`。

**誰算管理員**：能在這台主機用這個帳號執行 podman 的人，以及 Cockpit 管理員群組裡、開啟了管理員存取權限的人（見下一節），就能產生配對碼，等於 HA 上的管理員。

## Cockpit 管理頁

主機有 Cockpit（362 以上）時，可以把 HA 側邊欄的那一頁裝進 Cockpit，左側「工具」底下會多一個「woowtechbot」：

- 按鈕產生瀏覽器配對碼和連結，或手機 App 的 QR Code、伺服器網址與配對碼，有倒數、複製和取消。
- bot 的狀態：容器、版本、啟動時間、兩個網址、AI 模型有沒有登入、首次初始化信箱和 Email 登入服務有沒有設定。
- 登入中的裝置，可以登出其中一台。

```bash
sudo scripts/cockpit-page.sh install     # bot 的帳號預設是這份 repo 的擁有者，或用 --owner 指定
scripts/cockpit-page.sh status
sudo scripts/cockpit-page.sh uninstall
```

只有管理員群組（預設 `sudo`，沒有就用 `wheel`，或用 `--group` 指定）的成員在選單裡看得到這一頁，而且要開啟 Cockpit 頂端的「管理員存取權限」才能使用，就像 HA 這一頁只給 HA 管理員。頁面透過一支 root 小程式工作：它用 bot 的帳號執行 podman，配對交給容器裡的 `pair.cjs`，不會重啟或更改 bot。每位管理員的配對碼分開，重新產生只會替換自己的。產生、取消和登出都會記在系統日誌（`journalctl -t woowtech-cockpit-woowtechbot`），只記誰做了什麼，不記配對碼。

頁面需要 0.1.7-rc.14-3 以上的映像；映像比較舊時，頁面會提示先執行 `scripts/install.sh`。

## 對外網址

容器只在主機的 `127.0.0.1:18799` 開入口；有設定發布網址時，另開 `127.0.0.1:18781`。8099（HA Ingress）和 8799（應用程式的擁有者 API）永遠不會對外開放，也不可以改用主機網路模式。

對外網址由 Cloudflare Tunnel 轉進來，兩種接法擇一：

| 接法 | 路由的服務位址 | 適合 |
|---|---|---|
| 主機上已經有通道，而且還有空的路由 | bot：`http://localhost:18799`；發布網站：`http://localhost:18781` | 已安裝 [Woow_cloudflare_tunnel_webgui](https://github.com/WOOWTECH/Woow_cloudflare_tunnel_webgui) 的主機 |
| bot 自己的連線程式（選配） | bot：`http://woowtechbot:8080`；發布網站：`http://woowtechbot:8081` | 沒有通道，或現有通道的路由已用滿 |

用 bot 自己的連線程式時，把通道金鑰放進密鑰再安裝一次即可。金鑰只給連線程式，bot 讀不到：

```bash
scripts/secret.sh set tunnel-token        # 貼上通道金鑰（輸入時不顯示）
scripts/secret.sh set apps-tunnel-token   # 只有發布網站用另一條通道時才需要
scripts/install.sh
```

網址開通後：

1. 在設定檔填入 `WTB_PUBLIC_URL`（和選填的 `WTB_PUBLISHED_URL`），執行 `scripts/install.sh`。
2. 執行 `scripts/check-public.sh`，再執行 `scripts/check-public.sh --pairing`，從外面驗收網址、登入邊界、發布網站的隔離，以及一次完整的配對與登出。

注意：

- 這兩個網址要設成公開路由，不要在前面加 Cloudflare Access 的登入頁，否則手機 App 連不上。bot 自己會要求配對或登入。
- 發布網址要用另一個網域名稱，不能是 bot 網址的上層或下層網域。
- 沒有發布網址也可以用：發布的網站會放在 bot 網址的 `/published/` 底下，但在較嚴格的沙盒裡，JavaScript module、讀取 JSON 與 localStorage 不能用。

## 讓機器人回答 LINE 官方帳號的客人

0.1.10-1 起（HA 0.1.10 的 LINE 頻道，共用補丁 0039），每個機器人可以連接一個 LINE 官方帳號，客人在 LINE 傳來的文字由這個機器人回答。Podman 版用的是同一個 HA 映像，功能與 HA 外掛相同；這裡只多了主機這一側要注意的事。

1. `WTB_PUBLIC_URL` 要是一個 LINE 連得到的 **https** 網址（見上一節的 Cloudflare Tunnel），而且 `/hooks/` 路徑要能從網際網路連入。bot 網址本來就不能放 Cloudflare Access 的登入頁；如果你在 Cloudflare 對路徑另外加了規則，記得讓 `/hooks/` 通過。沒填網址時 LINE 卡片會顯示「這台伺服器沒有公開的 https 網址」，其他功能不受影響。
2. 容器要能連到 `api.line.me`（預設的 `woowtechbot.network` 可以連外，不用改）。
3. 在 [LINE Official Account Manager](https://manager.line.biz/) 開啟帳號 →「設定」→「Messaging API」，複製 **Channel ID** 與 **Channel secret**；在 woowtechbot 點機器人頭像 → 齒輪 →「連線」，在 **LINE** 卡片貼上兩個值，按「連線」。
4. 按卡片上的「開啟 LINE 的回應設定」，把「Webhook」打開、「自動回應訊息」關閉，再回卡片按「重新檢查」。

要知道的事：

- 客人的訊息和 Bot API 的呼叫一樣處理：機器人根據自己的指示和記憶回答，可能會搜尋網路，但讀不到你的檔案與其他對話，也不能使用你的應用程式、瀏覽器或執行指令。**機器人的指示與記憶裡寫的東西，每位客人都問得到。**
- 只回一對一的文字訊息；群組不回。每位客人每分鐘最多 10 則。這一版沒有轉真人客服。
- 回答超過約一分鐘時，預設請客人再傳一次；可在卡片改成用推播補送（計入 LINE 帳號每月訊息則數）。推播上限：每個帳號每月 200 則（可在卡片上改）、每位客人每天 20 則；0.1.11-1 起月和日照連線者的時區計算，一次推播算 1 則。
- 一個 LINE 帳號只有一個 Webhook 網址。帳號原本已接到別的服務（例如 Odoo 的 LINE 模組）時，連線不會動它：卡片會顯示目前送到哪個主機，按「改由這個機器人接」才會改接；中斷連線時可以把 Webhook 還回去。
- 你在客人的對話裡輸入的內容不會傳到 LINE，但機器人讀得到，之後可能會告訴那位客人。
- **冷備份含有 LINE 的 Channel secret。** Channel secret 加密存在資料卷裡，但金鑰也在同一個資料卷；`scripts/backup.sh` 匯出整個資料卷，所以即使不加 `--with-secrets`，備份也等於含有 Channel secret（Telegram 權杖也一樣），請照「冷備份與還原」一節把備份當成密鑰保管。還原到同一台後連線仍在；還原或搬到另一台主機前，先在舊的那台中斷連線，不要讓兩台同時接同一個 LINE 帳號。

## Email 驗證碼登入

Cockpit 的 woowtechbot 管理頁提供「Email 登入設定」：可讀取、填寫首位管理員 email、公司登入信代寄網址及這台主機的專用權杖。已設定的權杖不會顯示，欄位留白會保留原值（Cockpit「應用軟體」設定頁清除權杖時留下的佔位 secret 不算已設定，這一頁會當成尚未設定，要重新填入權杖）；儲存只更新設定並標記待套用，不會重啟服務或寄信。待目前工作完成後，在主機執行 `scripts/install.sh` 才會驗證設定並套用。首位管理員信箱只在首次沒有管理員時初始化，已存在的管理員與裝置不會因此改變。這是登入驗證碼設定，不是一般郵件或備份失敗通知。

信件由公司的代寄服務寄出，主機上不放 SMTP 密碼。每一台主機要有自己的代寄憑證，不沿用 HA 的。憑證由公司平台的系統管理員核發，需要提供：

- 站點名稱與負責人；
- 登入網址，也就是 `WTB_PUBLIC_URL`；
- 1 到 20 個測試收件信箱。新憑證一開始是測試模式，只會寄給這些信箱。

拿到代寄網址與權杖後：

```bash
scripts/secret.sh set signin-relay-token   # 先放權杖（輸入時不顯示）
scripts/install.sh --set WTB_SIGNIN_RELAY_URL=https://<公司代寄網址>/api/woowtechbot/signin-mail
```

誰可以用 Email 登入：

- `WTB_FIRST_ADMIN_EMAIL`：還沒有任何管理員信箱時，把這個信箱設成第一位管理員，只套用一次。
- 之後在 App 的設定裡管理，或在主機上執行下面的指令，立刻生效，不用重啟。加 `--chat-only` 的信箱只能聊天與核准，不能改設定。

```bash
podman exec --user maus -e HOME=/data woowtechbot openmausbot access list
podman exec --user maus -e HOME=/data woowtechbot openmausbot access add 信箱 --chat-only
podman exec --user maus -e HOME=/data woowtechbot openmausbot access remove 信箱
```

不在名單上的信箱要不到驗證碼。

驗收：收件匣收到 8 碼驗證碼並成功登入一次；同一碼再用會被拒（401）。通過後才由管理員關掉測試模式。憑證最長 365 天，到期前要換發。

## Google Gemini（Antigravity）

首次建構 Podman 映像時，安裝程式會從 Google 下載與此版本應用程式相容的 Antigravity ACP 執行環境，核對封存檔大小與 SHA-512、解壓後的 SHA-256 後放入映像；建構本身仍不連網。下載約 126 MB，解壓後約 355 MB，建構暫存與映像都需要額外空間。下載或校驗失敗時，安裝會停止，不會套用不完整的映像。新建映像先以無網路、無帳號資料的暫存容器確認 ACP 初始化，再更新映像標籤；檢查不通過時保留原有標籤。

如果主機無法連到 Google，可以先從官方來源取得與本版相符的封存檔，再執行 `WTB_ANTIGRAVITY_ARCHIVE=/path/to/archive.tar.gz scripts/install.sh`；安裝程式仍會核對完全相同的大小、SHA-512 與解壓後的 SHA-256。建構前會檢查暫存目錄及 Podman 映像儲存位置的可用空間；同一個檔案系統會合併估算。未來更新基底時，需同步核對應用程式內的版本固定值及預裝檔案，再重新驗收。

安裝程式會在主機私有狀態目錄依映像 ID 保存驗證紀錄，重跑時先核對紀錄再讀取設定用的 secrets。若同名映像是從其他地方匯入，沒有這台主機的紀錄，需以 `scripts/install.sh --rebuild` 重新建構及驗證，或以 `--adopt-image` 核對現成映像（見「採用現成映像」）；舊版回復仍須保留對應的映像與 checkout。此紀錄防止誤用未驗證映像，不能防止同一主機使用者自行修改本機程式及容器儲存。

驗證通過後，安裝程式會改用該映像的 ID（不是版本標籤）重新產生並安裝服務單元，所以服務之後每次重啟或開機，啟動的都是驗證過的那一份；日後即使有人把版本標籤改指到別的映像，已安裝的服務也不受影響。代價是 `podman ps` 的映像欄會顯示 `sha256:…` 而不是版本名；版本標籤與驗證紀錄都還在。回復舊版時，舊版 checkout 會重新安裝它自己的單元，所以舊映像要保留。

安裝後到「設定 → AI → Google Gemini（Antigravity）」登入自己的 Google 帳號，再選擇該帳號提供的模型。執行環境預裝不等於帳號已登入或模型已通過驗收；各帳號仍各自授權。若原資料目錄已有應用程式管理的對應 runtime，應用程式會先使用既有版本與帳號資料。

## 採用現成映像（內部使用）

不想在每台主機各自下載 Google 檔案、各自建構時，可以採用別處已建好並驗證過的映像，例如公司私有登錄裡的安裝包。這台主機不必匯入 HA 基底映像，因為現成映像已帶著基底的所有層：

```bash
scripts/install.sh --adopt-image ghcr.io/<組織>/woowtechbot-podman@sha256:<摘要> --gh-auth
```

參照可以是映像 ID、`podman load` 之後的 `localhost/…` 名稱，或登錄上的完整參照；不接受沒有登錄主機的短名稱，也不接受 `docker://`、`oci-archive:` 這類傳輸前綴。私有登錄要加 `--gh-auth`（或事先 `podman login ghcr.io`），登入用的金鑰只放在暫存記憶體檔案，不會出現在指令列或寫上硬碟。請盡量用「名稱@sha256:摘要」：標籤可以被登錄的擁有者改指到別的映像，摘要不行，摘要從發佈紀錄取得；用標籤時安裝程式會提醒。拉取前會檢查可用空間：已有基底映像至少 4 GiB，沒有則至少 12 GiB，以免寫滿硬碟拖垮正在執行的 bot。

採用不會相信這個映像。在這台主機上，安裝程式先在不執行映像內任何程式的情況下核對：

- 標籤與設定：應用程式名稱、版本（必須等於這個 checkout 的 `VERSION`）、基底映像、平台 linux/amd64，啟動命令與 `PATH` 必須和 `image/Containerfile` 一致；
- 基底：映像最前面的 42 層必須與固定的基底映像（`scripts/common.sh` 的 `WTB_BASE_IMAGE`）完全相同，之後至少再多一層；
- Google CLI 與版本紀錄：目錄裡只能有這兩個一般檔案，大小與 SHA-256 必須等於固定值（和 `image/Containerfile` 檢查的同一組），屬於 root，其他人不可寫、沒有 setuid；
- Podman 外殼檔案（`image/rootfs/opt/woowtechbot-podman`）：必須與這個 checkout 逐位元組相同，不能多也不能少。

全部相符後，才在無網路、唯讀的暫存容器裡做和建構相同的 ACP 初始化檢查（確認是 1.5.32）。這一關也通過，才寫驗證紀錄、更新版本標籤；其後照常檢查設定，並以映像 ID 重新產生服務單元。任何一步失敗，標籤、驗證紀錄與已安裝的服務單元都維持原狀；已拉下的映像留在本機，不要時用 `podman rmi` 移除。採用的就是目前已在執行的那一份時，單元檔不變，不會重啟。`--dry-run` 只列出會做的事，不拉取也不核對。`--adopt-image` 和 `--rebuild` 不能同時使用。

這些核對證明 Google 的檔案、Podman 外殼和基底層是對的，但不是整個映像每個位元組的證明；要確定與建置主機驗證過的那一份完全相同，請用摘要。維護者改了固定值（Google 版本、基底）之後，`tests/test_verify_adopted_image.py` 會提醒同步 `scripts/verify-adopted-image.py`；`tests/adopt-image-fixtures.sh` 可以拿一個本機映像與它的竄改版實測一遍。

請只放在公司內部的私有登錄：映像含 Google 的專有檔案，對外散布前須先取得 Google 同意。

## 選用的模型請求閘道（llm-gw）

這是容器內的模型請求轉送程式，預設關閉。模型請求沒有指定輸出長度時，它會補上上限，避免上游服務採用過小的預設值而截斷回覆或工具參數。已指定的上限會照原樣轉送；`WTB_LLM_GW_MAX_TOKENS` 也會傳給應用程式的 OpenAI 相容模型驅動，預設是 32000。

需要使用閘道時，在設定檔填入以下三項，再執行 `scripts/install.sh` 套用（會重啟 bot）：

```ini
WTB_LLM_GW_ENABLED=true
WTB_LLM_GW_UPSTREAM=https://models.example.com
WTB_LLM_GW_MAX_TOKENS=32000
```

接著到 bot 的模型供應商設定，把 OpenAI 相容端點設為 `http://127.0.0.1:8092/v1`，API key 仍填在模型供應商設定裡。啟用閘道不會自動更改現有模型連線。上限要符合所選模型的限制。

- 上游網址不可包含帳密、查詢參數或 `#` 片段。若上游已填 `https://models.example.com/v1`，模型端點就填 `http://127.0.0.1:8092`，避免出現兩次 `/v1`。
- 8092 只聽容器內的 loopback，不對主機或公開網址開放。這裡的 `127.0.0.1` 指 bot 容器；若模型服務跑在主機上，必須另外安排容器能到達的位址。
- 停用前，先把模型供應商端點改回可連線的上游，再設 `WTB_LLM_GW_ENABLED=false` 並重新套用。

`tests/ha-suites.sh <HA 外掛的 checkout> llm-gw` 以同版本 HA 測試及隔離容器內的模擬上游，驗證預設停用、設定傳入、輸出上限、授權與路徑轉送、串流、中斷取消、錯誤回傳、重啟及閘道故障時容器退出。測試不連外、不使用正式模型金鑰。實機另以真上游驗證了 50 段長回覆（5,227 輸出 tokens）、自動補入 32,000 輸出上限、串流大型工具參數（18,821 字元）、重啟後健康狀態與 bot 回覆。指定的 Nemotron 免費模型在工具參數中只產生 1,024 字元，直連上游也一樣；大型參數因此以同一供應商的 `openai/gpt-6-sol` 模型驗證。詳見 `docs/validation/podman-real-provider-20261126.json`。

## 檔案製作與交付

映像包含 LibreOffice、FFmpeg 和 Python 文件工具，可製作 PDF、Word、PowerPoint、MP4、HTML、ZIP、Excel、CSV 與圖片。`file-delivery` 指引會在相關需求時提醒機器人檢查檔案內容，並以 `attach_file` 附到對話。映像建置時會檢查核心套件是否仍存在；不同的 VM 或遠端電腦需另行確認其工具。

附件介面支援 PDF、Office、MP4、PNG、ZIP、HTML 和 SVG。HTML 與 SVG 保留原始內容和副檔名，以附件下載，避免在服務的網站網域直接執行。單一檔案上限為 100 MiB，圖片上限為 10 MiB，每次回覆最多附 10 個檔案。製作完成不等於附件已送出，仍須確認附檔成功。

升級自舊版的主機可能保留過時的 `file-delivery` 使用者指引，錯誤建議將 HTML、SVG 裝入 ZIP。確認目前伺服器已支援原檔後，可執行 `scripts/repair-file-delivery.sh`：它只修復已知未修改的舊版指引，先保留備份；找不到、已更新或使用者自行修改的指引不會被覆寫。不需重啟服務。這個工具不會安裝附檔功能或改變模型額度。

## 圖示

網頁版的圖示是泡泡頭盔，和 bot 頭像同一套畫法（HA 修補 0019，iOS、Android App 也是這套）：藍色 #377FE6、圓形外框、閒置表情、白五官，去背，就像網站上的頭像。iPhone 主畫面的圖示維持白色方底，因為 iOS 會把透明的地方填成黑色。用在瀏覽器分頁、「關於」視窗、設定頁，以及加到手機主畫面後的圖示和打開畫面。產品名稱是 woowtechbot，新安裝的幕僚長也叫 woowtechbot（HA 外掛映像從 0.1.7-rc.19 起採用 PaaS 的整套品牌修改）。

這 4 個圖示檔由 `image/brand/make-icons.mjs` 產生，檔案清單和雜湊見 `image/brand/README.md`。HA 外掛映像從 0.1.7-rc.27 起直接帶著同樣的 4 個檔（逐位元相同；HA 外掛商店的 icon.png、logo.png 也用同一張圖重畫成去背），網頁和 web manifest 裡的圖示網址也已經是 `?v=<新檔的雜湊>`。所以建置映像時 `brand.cjs` 只做檢查：

1. 4 個圖示必須正是 `image/rootfs/opt/woowtechbot-podman/brand` 裡的檔案；
2. 每個圖示網址都要帶新檔的雜湊（Cloudflare 和瀏覽器會把圖示存 4 小時，換了網址就馬上拿新圖）；
3. iPhone 主畫面名稱和 web manifest 名稱都是 woowtechbot。

不符合就停下，不會帶著沒看過的圖示上線。如果底層退回較舊的版本（rc.26 是白色圓角底，rc.25 以前是 PaaS 的藍底機器人），`brand.cjs` 會在建置時換成去背圖示並改好所有圖示網址；兩種舊圖示留在 `tests/fixtures/brand/paas-icons` 和 `tests/fixtures/brand/tile-icons` 給測試用。

已經建好的幕僚長，名字存在資料裡，換版本不會改：在 App 裡改名，或用 owner API（容器內 `PATCH /api/bots/<id>`，內容 `{"name":"woowtechbot"}`）。

手機上的 MausBot App 是上游在應用程式商店發佈的，圖示和打開畫面是 App 自帶的，這裡改不了。想在手機上也看到泡泡頭盔圖示，可以改用網頁版，和 PaaS 的建議相同：

1. 手機用 Chrome 打開 bot 的網址，例如 `https://woowtechbot-openclaw.woowtech.io`。
2. 登入：管理員用 Cockpit 管理頁產生的瀏覽器配對碼；或用允許的信箱收驗證碼（見「Email 驗證碼登入」）。
3. 按右上角 ⋮，選「加到主畫面」。iPhone 用 Safari 的分享按鈕，選「加入主畫面」。
4. 之後從主畫面的 woowtechbot 圖示打開。

網頁版沒有手機通知，也不能讓 bot 操作手機，這兩件事要用 App。以前就加到主畫面的，圖示可能要過一陣子才會更新；想馬上換，就從主畫面移除再加一次。

## 冷備份與還原

```bash
scripts/backup.sh                                  # 短暫停止 bot；備份資料與設定，再啟動
scripts/restore.sh 備份目錄 --verify-only            # 驗證校驗值與資料檔，不停止 bot
scripts/restore.sh 備份目錄                          # 還原前輸入 woowtechbot 確認
```

備份會放在 `~/.local/share/woow-backups/woowtechbot/backup-<時間>/`，包含資料磁碟匯出、設定檔、版本資訊和 SHA-256 校驗值。資料磁碟有 bot、對話、附件、模型登入與裝置登入狀態，所以目錄設為 0700、檔案設為 0600，搬到別處時也要保持私密。備份時會停止 bot，避免 SQLite 等檔案在寫入中被複製；若原本是執行中，完成後會啟動並檢查健康。備份不自動刪除。

一般備份不包含 Podman 密鑰，適合同一台主機還原，既有密鑰會保留。如果要帶到另一台主機、連公司代寄信和通道密鑰也一起還原，先用 `age-keygen -o 私鑰檔` 建立密鑰組，妥善保管私鑰，然後用 `age-keygen -y 私鑰檔` 取得公鑰：

```bash
scripts/backup.sh --age-recipient age1...              # 資料、設定、Podman 密鑰皆加密
scripts/restore.sh 備份目錄 --identity 私鑰檔 --verify-only
scripts/restore.sh 備份目錄 --identity 私鑰檔 --with-secrets
```

私鑰要另外保存；遺失後無法解開加密備份。密鑰內容透過管線加密，備份目錄不會出現密鑰明文。加密備份只帶有值的 Podman 密鑰：Cockpit 設定頁清除帳密時留下的佔位 secret（標籤 `io.woowtech.placeholder=true`）等於未設定，不會進備份，也不會在還原後變成內容隨機的一般密鑰；podman 回答不出某個密鑰是否有值時，備份會停下來，不會略過它。這項修正之前做的加密備份可能帶有佔位 secret，用 `--with-secrets` 還原後請在設定頁再清除一次，或用 `scripts/secret.sh clear 名稱` 刪掉它。若不選 `--with-secrets`，還原時保留目前主機上的密鑰。搬到另一台主機時，先取得與備份相同的 HA 映像版本、執行 `scripts/install.sh --gh-auth` 安裝，再還原；外部 DNS 與 Cloudflare 路由需另外指向新主機。還原可接受同一個 HA 映像的不同 Podman 修訂版，不會自動跨 HA 映像版本還原。

還原會先校驗，再停止 bot，另存一份 `pre-restore-<時間>/`，接著匯入資料、設定並重啟驗收。失敗會嘗試從這份舊資料自動回退；請保留它，直到確認服務與資料正常。`scripts/uninstall.sh --purge` 仍使用舊式的最後資料卷匯出，不包含 Podman 密鑰；要完整保存密鑰，請先做加密冷備份。

## 更新與移除

- 更新：拉新版本的 repo 後執行 `scripts/install.sh`。舊版的本機映像會保留，方便退回。
- 從 0.1.10-1 或 0.1.8-1 更新到 0.1.11-1：核心仍是 0.1.219，資料不會轉換，原本的設定都不用改；已連線的 LINE 帳號不用重新設定，更新後在 LINE 卡片按一次「重新檢查」，推播的每月／每日計數就會改用你所在的時區。從 0.1.8-1 直接更新時，0.1.11-1 也帶進 0.1.9 的「所有設定都是選填」與 0.1.10 的 LINE 頻道。步驟同下一項：先 `scripts/backup.sh` 做冷備份並 `--verify-only` 確認，再切到新版 checkout 執行 `scripts/install.sh`；新版本機映像標籤是 `localhost/woowtechbot-podman:0.1.11-1`，舊版映像會保留。退回時切回舊版 checkout 執行 `scripts/install.sh`，再用升級前那份備份還原；0.1.11-1 之後產生的備份不能還原到舊版（HA 映像版本不同）。
- 從 0.1.8-1 更新到 0.1.10-1：核心仍是 0.1.219，資料不會轉換，原本的設定都不用改；0.1.10-1 帶進 0.1.9 的「所有設定都是選填」與 0.1.10 的 LINE 頻道（0.1.9-1 沒有單獨發布）。一樣先 `scripts/backup.sh` 做冷備份並用 `scripts/restore.sh 備份目錄 --verify-only` 確認，再切到新版 checkout 執行 `scripts/install.sh`；新版本機映像標籤是 `localhost/woowtechbot-podman:0.1.10-1`，0.1.8-1 的映像會保留。要退回時切回 0.1.8-1 的 checkout 執行 `scripts/install.sh`，再用升級前那份備份還原；0.1.10-1 之後產生的備份不能還原到 0.1.8-1（HA 映像版本不同）。
- 從 0.1.7-1 更新到 0.1.8-1（應用程式核心 0.1.219）：先 `scripts/backup.sh` 做冷備份，用 `scripts/restore.sh 備份目錄 --verify-only` 確認可讀，再切到新版 checkout 執行 `scripts/install.sh`。新版本機映像標籤是 `localhost/woowtechbot-podman:0.1.8-1`，0.1.7-1 的映像會保留。要退回時切回 0.1.7-1 的 checkout 執行 `scripts/install.sh`，再用升級前那份備份 `scripts/restore.sh`；還原只接受同一個 HA 映像版本的備份，所以 0.1.8-1 之後產生的備份不能還原到 0.1.7-1。
- 移除：執行 `scripts/uninstall.sh`，資料磁碟、密鑰與設定都會保留；加 `--purge` 才會刪除，刪除前會先做一份最後備份。

## 已知限制

- 沒有 HA 側邊欄，也沒有 HA 管理員驗證；改由主機帳號與 Cockpit 管理員群組決定誰是管理員（見「Cockpit 管理頁」）。
- 沒有 HA Supervisor 備份；改用本 repo 的冷備份與還原腳本（見上一節）。
- 外掛程式目前要求一定要有 `ingress_origin`，Podman 會自動用 bot 自己的網址代入。
- Chromium 的沙盒是關閉的，改靠容器隔離，和 HA、PaaS 相同。
- 目前正式站執行本機 Podman 衍生映像 `0.1.7-rc.31-2`（2026-12-06 20:14 起），底層是已核對的 HA rc.31 匯入映像，保留原資料與真手機註冊；模型閘道預設關閉（`WTB_LLM_GW_ENABLED=false`，和 HA、PaaS 預設相同）。Podman 衍生映像尚未推送 registry。詳見 [rc.31-2 部署紀錄](docs/validation/podman-rc31-2-deployed-20261206.json)；較早的版本見 [rc.27-1 部署證據](docs/validation/podman-rc27-1-deployed-20261129.json)與 [rc.26-2 部署證據](docs/validation/podman-rc26-2-deployed-20261129.json)。手機的真機驗收結果與剩下的項目見 [剩餘真機驗收清單](docs/validation/podman-remaining-native-acceptance-20261126.json)。
- 手機 App 的圖示和打開畫面是 MausBot 的，那是 App 自帶的，這裡改不了；見「圖示」。
- 上游 MausBot 的廣告（團隊方案、ModelGo、Boat 優惠等）和「公告」頁已拿掉，這是 PaaS 的修補 0016，HA 映像從 0.1.7-rc.20 起帶著。畫面上還有約一百處「MausBot」字樣，講的是手機 App、MausBot Cloud 和帳號等上游的東西，和 PaaS 一樣刻意保留。
- HA rc.22 帶入 PaaS 修補 0017：頭像的十種通用輪廓、十種表情和黑白五官可切換；兩種編輯器不再列節慶款式，也不會自動裝扮。舊節慶 body ID 僅在畫面顯示通用機器人，原資料與上傳頭像保留。
- HA rc.25 帶入 HA 與 PaaS 共用的修補 0019 和 0020。0019 把網站頭像全面換成泡泡頭盔：10 種外框、12 色、10 種表情和黑白五官，畫法和 iOS、Android App 相同，超出 64×64 框的部分會裁掉。第 12 色的資料值仍是 `chrome`，畫成珍珠白 #E6E8EC，泡泡邊和臉外小符號用銀色 #A8ADB4，名稱在所有語言都改成「珍珠白」（英文 Pearl white）。新機器人、按「重設」、沒存外框或外框認不得時一律是圓形；沒存表情時一律是「閒置」。五官色若選「依身體預設」，相對亮度大於 0.4 用黑色 #111111，否則用白色，所以橘、青兩色從黑五官變白五官。0020 補上 458 句繁體中文介面字串（owner 2026-11-29 確認用詞）。詳見 [rc.25 候選驗收](docs/validation/podman-rc25-bubble-helmet-candidate-20261129.json)。
- HA rc.26 只改網站前端：4 個網頁圖示換成泡泡頭盔（藍色、圓形、閒置，白色圓角底），和 Podman 產生的檔案逐位元相同；網站後端、技能和外掛檔都和 rc.25 一樣。HA 側邊欄圖示只能填 Material Design Icons 的名稱，所以維持 mdi:robot-happy。
- HA rc.27 也只改網站前端：3 個網頁圖示改成去背（iPhone 主畫面圖示維持白底），和 Podman 產生的檔案逐位元相同；網站後端、技能和外掛檔都和 rc.26 一樣。
- 官方 App 2.0.0 從檔案選擇器選 CSV 會被拒，可以改成 .txt 或壓成 ZIP（上游 #7084）。配對連結沒有確認畫面。
- 發布的網站請用 `.js` 當 JavaScript module 的副檔名：`.mjs` 會被當成一般下載檔送出，瀏覽器不會執行（HA、PaaS 相同）。
- Codex 的工具範圍一定要保留 `native:*`。
- 模型帳號的用量由各帳號自己負責。

## 測試

- `node --test tests/*.test.cjs`、`tests/dryrun.local.sh`：不需要映像，CI 每次都跑。
- `tests/smoke.sh`：安裝後在主機上跑，檢查服務、開放的埠、設定與密鑰的權限、資源上限、網頁圖示、配對碼只能用一次、配對碼不進日誌。會產生並用掉一組配對碼，最後清乾淨。
- `tests/ha-suites.sh <HA 外掛的 checkout>`：拿同一版 HA 外掛自己的測試來跑 Podman 映像（工具、發布網站兩種模式、Email 登入、llm-gw），不另外抄一份。可在後面指定 `toolchain`、`published`、`signin` 或 `llm-gw`，只跑其中一項。
- `tests/derivative-file-smokes.sh <Podman 映像> <HA 外掛的 checkout>`：拿所採用 HA 版本同一個 commit 的檔案產生與交付 smoke，以套件自己的啟動程式和範例設定，在無網路、用全新暫存資料卷的容器裡測 Podman 映像（模型是 smoke 自帶的腳本替身）。CI 的 base-image 工作建好映像後會跑。
- `tests/public.sh`：用本機的 TLS 替身試跑 `check-public.sh`，也確認它會擋下接錯的設定。
- `tests/runtime.sh`：用一個用完即丟、沒有網路的容器，跑 HA 外掛的執行期檢查（Odoo MCP 唯讀閘道、未配對與假冒 HA 入口的請求被拒、引擎版本），不影響已安裝的 bot。
- `tests/backup-restore.sh`：用拋棄式 Podman 資料卷測試明文／加密備份、SQLite、連結、合成密鑰與佔位密鑰（加密備份只帶真的那個）、匯入與校驗拒絕；不碰正式資料卷。CI 用真的 rootless podman 與 age 跑它，並用一個獨立的 secret 儲存區跑 Cockpit 管理頁的登入信設定；另測危險 tar 路徑的拒絕。
- `python3 tests/test_placeholder_secrets.py`：用假的 podman 與 age（不需要容器和 age）測試佔位 secret 不進加密備份、真的密鑰一個都不少且內容不變、podman 回報失敗時備份停下來、還原後不會出現佔位 secret，以及 `scripts/cockpit-page.sh status` 對登入信元件的比對；CI 的 app-settings 工作會跑。Cockpit 管理頁登入信設定的同類測試在 `tests/test_cockpit_mail.py`。

## 與其他版本對照

| | HA 外掛 | PaaS | Podman（本 repo） |
|---|---|---|---|
| 執行位置 | Home Assistant 主機 | WOOW PaaS 工作區 | 自己的 Linux 主機 |
| 管理入口 | HA 側邊欄 | PaaS 服務設定頁 | 主機指令、Cockpit 管理頁 |
| 對外網址 | CF Web GUI＋Security Access | 平台自動建立 | 主機上的 Cloudflare Tunnel＋Security Access |
| 資源 | 共用主機，不設上限 | 4 CPU／8 GiB，5 個對話 | 預設 2 核／4 GiB，3 個對話 |
| 備份 | HA 冷備份 | 刪除後保留 7 天 | 冷備份與還原；可用 age 加密並包含 Podman 密鑰 |
| 網頁圖示與名稱 | woowtech bot（rc.19 起） | woowtech bot | woowtech bot（來自 HA 映像） |

## 授權

本 repo 的封裝程式以 Apache License 2.0 授權，見 [LICENSE](LICENSE) 與 [NOTICE](NOTICE)。容器映像內附各元件自己的授權，以及上游 OpenMausBot 的 NOTICE。本專案不代表 OpenMausBot 作者背書。
