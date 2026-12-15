# woowtechbot for Podman

本分支是 `0.1.7-rc.31-1` 的既有主機升級版，使用已核對的 HA rc.31 匯入映像；安裝前必須具備固定 image config ID。[交付與還原方式](docs/rc31-import.md) 說明來源、驗證及限制。目前不宣稱 rc.31 已發布到 GHCR，以下歷史驗收不代表這一版已完成正式驗收。

woowtechbot 是 WOOWTECH 的團隊 AI 助理，基於 [OpenMausBot](https://github.com/milind-soni/OpenMausBot) 開源專案（Apache-2.0）。這個 repo 讓它以 rootless Podman（Quadlet、systemd --user）在自己的 Linux 主機上執行。功能以 woowtechbot 的 Home Assistant 外掛版與 WOOW PaaS 雲端服務版為準，三個版本要一致。

> **狀態：核心與兩個對外網址已在實機上驗證（2026-11-24，Intel N100、Ubuntu 24.04、Podman 4.9.3）；早期 Pixel Tablet 驗過手機 App 配對、聊天、附件上下傳、背景返回、短暫斷線及背景通知。Email 登入信曾在測試模式實收並登入（2026-11-25）；冷備份與還原、Codex 真模型長回覆、OpenAI 相容閘道真上游長回覆與大型工具參數，以及原有兩個 Claude bot 的真模型回覆已驗證（2026-11-26）。目前新版 POCO 的 Podman FCM 實收、正式非測試模式 Email 寄碼驗碼與 Cockpit 管理頁實際點擊仍待驗收。** HA 基底映像目前需要 GHCR 讀取權限；Podman 衍生映像尚未推送 registry。

2026-11-26 的 [HA／Podman 雙邊實測對照](docs/validation/podman-ha-parity-20261126.json) 記錄 Podman 30 輪真模型、公開附件與發布頁、配對碼與 QR 解碼，以及重啟和冷還原後的原 bot 回覆；也逐項標明仍需上游代寄服務、Cockpit 管理員瀏覽器或平板實體操作的驗收。

## 它怎麼運作

Podman 版直接執行 HA 外掛 rc.31 的映像（以 `scripts/common.sh` 的固定 image config ID 核對），外面只加一層 Podman 啟動程式。在 HA 上，Supervisor 會把外掛設定寫成 `/data/options.json` 並先檢查一遍；Podman 沒有 Supervisor，所以這一層做同樣的事：

1. 讀 `~/.config/woowtechbot/woowtechbot.env` 的 `WTB_*` 設定，以及選用的 podman secret；
2. 照 HA 外掛 `config.yaml` 的規則檢查，再用外掛自己的檢查程式檢查；有錯就停下，並指出是哪個設定（結束碼 78）；
3. 把設定寫到容器內的私有 tmpfs，`/data/options.json` 只是連結，所以帳密不會留在資料磁碟或它的備份裡；
4. 執行 HA 外掛原本的程式，程式不做任何修改。建置映像時檢查網頁用的是 PaaS 相同的 woowtech bot 圖示；HA rc.22 已帶內容雜湊網址，Podman 會保留它（見「圖示」）。

## 需求

- x86_64 主機（映像只有 amd64）、rootless Podman 4.9 以上（Ubuntu 24.04）、systemd user 與 linger。
- 映像約 6.6 GiB，資料建議至少留 20 GB；容器預設上限 4 GiB 記憶體、2 核。
- 本分支需先取得並核對 [HA rc.31 固定匯入映像](docs/rc31-import.md)；既有 GHCR 登入無法取代此步驟。

## 安裝

```bash
git clone https://github.com/WOOWTECH/Woow_podman_woowtechbot.git
cd Woow_podman_woowtechbot
scripts/install.sh            # 第一次只會建立設定檔 ~/.config/woowtechbot/woowtechbot.env
scripts/install.sh            # 核對匯入映像並看過設定後：建置、檢查設定、啟動
```

`install.sh` 可以重複執行，沒有變更就不會重啟。改了設定或密鑰後，再執行一次即可套用。

## 設定

設定檔每一行都是 `KEY=VALUE`。下表的 `WTB_*` 設定和 HA 外掛的選項同名同義：

| 設定 | HA 外掛選項 | 說明 |
|---|---|---|
| `WTB_PUBLIC_URL` | `public_url` | 手機與其他瀏覽器使用的網址，例如 `https://bot.example.com`。設為 HTTPS 才會啟用「發布網站」 |
| `WTB_PUBLISHED_URL` | `published_url` | 選填。發布網站專用的另一個 HTTPS 網址，要用不同的網域 |
| `WTB_SERVER_NAME` | （PaaS 的伺服器名稱） | 選填。App 裡顯示的名稱；同時用 PaaS 或 HA 版時，用它分辨是哪一台 |
| `WTB_FIRST_ADMIN_EMAIL` | `first_admin_email` | 選填。系統還沒有管理員時，用這個信箱建立第一位管理員，只套用一次 |
| `WTB_SIGNIN_RELAY_URL` | `signin_relay_url` | 選填。公司代寄登入信的網址；權杖放在密鑰 `signin-relay-token` |
| `WTB_SIGNIN_ACCESS_CLIENT_ID` | `signin_access_client_id` | 選填。代寄網址前若有 Cloudflare Access，填它的 client id；secret 放在密鑰裡 |
| `WTB_LLM_GW_MAX_TOKENS` | `llm_gw_max_tokens` | OpenAI 相容模型的輸出上限，預設 32000 |
| `WTB_LLM_GW_ENABLED`、`WTB_LLM_GW_UPSTREAM` | `llm_gw_enabled`、`llm_gw_upstream` | 選配的模型請求閘道（`http://127.0.0.1:8092/v1`） |
| `WTB_ANDROID_PUSH_ENABLED`、`WTB_ANDROID_PUSH_RELAY_URL` | `android_push_enabled`、`android_push_relay_url` | 離線 Android FCM 通知；預設關閉，啟用時需本安裝專屬的 `android-push-credential` Podman secret 與 HTTPS `/v1/android-push` relay |
| `WTB_TURNS_MAX_RUNNING` | （HA 為 auto） | 同時執行的對話數，預設 3；PaaS 是 5 |

`WOOW_WTB_*` 是安裝參數：開放的位址與埠（預設 `127.0.0.1:18799`，發布網站用 `18781`），以及記憶體、CPU、程序數的上限。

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

## Email 驗證碼登入

Cockpit 的 woowtechbot 管理頁提供「Email 登入設定」：可讀取、填寫首位管理員 email、公司登入信代寄網址及這台主機的專用權杖。已設定的權杖不會顯示，欄位留白會保留原值；儲存只更新設定並標記待套用，不會重啟服務或寄信。待目前工作完成後，在主機執行 `scripts/install.sh` 才會驗證設定並套用。首位管理員信箱只在首次沒有管理員時初始化，已存在的管理員與裝置不會因此改變。這是登入驗證碼設定，不是一般郵件或備份失敗通知。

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

首次建構 Podman 映像時，安裝程式會從 Google 下載與此版本應用程式相容的 Antigravity ACP 執行環境，核對固定大小與 SHA-256 後放入映像；建構本身仍不連網。下載約 337 MB，解壓後約 1.06 GB，建構暫存與映像都需要額外空間。下載或校驗失敗時，安裝會停止，不會套用不完整的映像。新建映像先以無網路、無帳號資料的暫存容器確認 ACP 初始化，再更新映像標籤；檢查不通過時保留原有標籤。

如果主機無法連到 Google，可以先從官方來源取得與本版相符的封存檔，再執行 `WTB_ANTIGRAVITY_ARCHIVE=/path/to/archive.zip scripts/install.sh`；安裝程式仍會核對完全相同的大小與 SHA-256。建構前會檢查暫存目錄及 Podman 映像儲存位置的可用空間；同一個檔案系統會合併估算。未來更新基底時，需同步核對應用程式內的版本固定值及預裝檔案，再重新驗收。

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
- 基底：映像最前面的 87 層必須與固定的基底映像（`scripts/common.sh` 的 `WTB_BASE_IMAGE`）完全相同，之後至少再多一層；
- Google 的兩個檔案：目錄裡只能有這兩個一般檔案，大小與 SHA-256 必須等於固定值（和 `image/Containerfile` 檢查的同一組），屬於 root，其他人不可寫、沒有 setuid；
- Podman 外殼檔案（`image/rootfs/opt/woowtechbot-podman`）：必須與這個 checkout 逐位元組相同，不能多也不能少。

全部相符後，才在無網路、唯讀的暫存容器裡做和建構相同的 ACP 初始化檢查（確認是 1.4.3）。這一關也通過，才寫驗證紀錄、更新版本標籤；其後照常檢查設定，並以映像 ID 重新產生服務單元。任何一步失敗，標籤、驗證紀錄與已安裝的服務單元都維持原狀；已拉下的映像留在本機，不要時用 `podman rmi` 移除。採用的就是目前已在執行的那一份時，單元檔不變，不會重啟。`--dry-run` 只列出會做的事，不拉取也不核對。`--adopt-image` 和 `--rebuild` 不能同時使用。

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

每日冷備份仍**禁止安裝**（`scripts/backup-schedule-install.sh install` 會拒絕；`status` 可查看計時器狀態），要等到執行中的映像帶有應用的「維護保持」介面、並由負責人決定開啟。`scripts/backup-scheduled.sh` 已照這個前提寫好：先確認服務在執行、映像與本目錄相符（比對映像 ID）、每個 bot 的任務都閒置且沒有在等隊友（`--check-only` 到此為止）；再於容器內以 127.0.0.1 向應用要求維護保持（`POST /api/workspace-backup/hold`，300 秒）。保持期間應用拒絕新工作並暫停排程，健康檢查照常回應。取得保持之後才執行 `backup.sh`（停止服務、備份、啟動），最後 `restore.sh --verify-only` 驗證。應用說忙（有工作進行中，或已有人持有）時結束碼 75（略過，不算失敗），但連續第三次就改以結束碼 1 結束，讓人知道已經好幾天沒有備份；映像沒有這個介面（HTTP 404，目前所有已發佈的映像都是）、回應不明或被拒絕時結束碼 1，**不停止服務**。草稿規劃每天台北時間 01:20 嘗試。失敗通知的程式與 systemd 單元已提供，但正式寄件設定、通知單元安裝和實際收信驗收尚未完成；異地備份也尚未接上排程。主機關機期間的排程不補跑，忙碌而略過的當天也不重試。流程、各種回應的處理與限制見 [維護保持與排程冷備份](docs/scheduled-backup-hold.md)。

排程備份的保留策略目前僅供預覽，尚未自動執行。設計上只在新備份驗證通過後，清理 `scheduled/` 中超過 7 天且不是最近 7 份的完整備份；清理前逐檔檢查 SHA-256。損壞、額外檔案、符號連結和非標準名稱不列入預覽；手動備份與還原前備份不受影響。`python3 scripts/backup-retention.py <備份目錄>/scheduled` 可預覽。**`--apply` 目前被程式阻擋**：隔離實驗確認選取後若有程序替換同名目錄，可能刪除未核驗的目錄；詳見 [清理競態核對](docs/validation/retention-concurrent-replacement-20261206.md)。修復與並行情境驗證完成前，只能預覽。

維護保持只存在應用記憶體，不寫磁碟：到期（300 秒）、釋放或應用重啟都會結束。作業失敗時會釋放保持並確認服務已啟動；`backup.sh` 在保持可能已到期時會拒絕停止服務（`WTB_HOLD_STOP_DEADLINE`），不會冒險切斷剛進來的工作。作業被 SIGKILL（例如記憶體不足被系統終止）時無法善後：保持最多撐 300 秒後自行解除，停掉的服務由 systemd 單元再啟動；手動執行腳本時則要自己 `systemctl --user start woowtechbot.service`。這個流程已用真實的 Podman 與 systemd 配上應用替身跑過（`tests/scheduled-backup.sh`），也對從原始碼執行的真實應用伺服器驗證過；含此介面的真實映像（未發布的測試建置）也在拋棄式主機上以 `install.sh` 安裝後完整跑過一次，包含還原與途中被終止。大容量的資料卷還沒有試過。計時器使用安裝時的程式庫路徑，請勿刪除該工作目錄；工作目錄版本與正在執行的映像不同時不會備份，並以結束碼 1 結束（會寄失敗通知），升級後應同步更新並確認排程狀態。

應用內的工作區備份原本就有維護鎖；維護保持介面讓外部作業在服務停止前持有同一把鎖。`podman run --rm --network=none -i --entrypoint node localhost/woowtechbot-podman:$(cat VERSION) --input-type=module < tests/maintenance-gate.mjs` 可在隔離容器測底層鎖的忙碌、拒絕新工作、釋放與失敗復原行為；這測的是底層鎖，不驗證維護保持介面或應用所有入口。

控制通道實驗可用 `podman run --rm --network=none --user 0 --mount type=bind,src="$PWD/tests/maintenance-private-socket.cjs",dst=/tmp/maintenance-private-socket.cjs,ro=true --entrypoint node localhost/woowtechbot-podman:$(cat VERSION) /tmp/maintenance-private-socket.cjs` 執行。它在拋棄式容器驗證私人 Unix socket 拒絕非管理程序、忙碌時拒絕鎖定，以及控制連線斷開後鎖仍保持。這是另一種做法的實驗（若不接受以 loopback 取得保持），尚未連接應用或排程；實際應用背景事件也需要排空，不能只依靠目前的鎖。

現有失敗通知程式使用一般 SMTP 寄信，不能使用只接受登入驗證碼的代寄端點。若要沿用 PaaS 使用的公司郵件系統，仍須先取得可供本主機使用的一般郵件介面與相應權限；現有程式尚未接上 PaaS 內部的寄信服務，詳見 [PaaS 郵件接入狀態](docs/backup-email-paas.md)。

取得可用的 SMTP 設定後，複製 `config/backup-notify.ini.example` 到 `~/.config/woowtechbot/backup-notify.ini`，設成 0600 並填入資料；`security` 只接受 `starttls` 或 `tls`。SMTP 密碼另存為 `~/.config/woowtechbot/backup-smtp-password`，檔案須屬於執行使用者且為 0600，不要放在設定檔或命令列。可在主機終端以 `systemd-ask-password` 交互輸入並用 `umask 077` 建檔。設定完成後用 `bash scripts/backup-email-test.sh` 寄出明確標示的測試信，並由收件人確認；測試成功只代表 SMTP 伺服器接受，不能單憑程式輸出認定已送達。正式排程未啟用前，不會自動發出備份失敗信。

一般備份不包含 Podman 密鑰，適合同一台主機還原，既有密鑰會保留。如果要帶到另一台主機、連公司代寄信和通道密鑰也一起還原，先用 `age-keygen -o 私鑰檔` 建立密鑰組，妥善保管私鑰，然後用 `age-keygen -y 私鑰檔` 取得公鑰：

```bash
scripts/backup.sh --age-recipient age1...              # 資料、設定、Podman 密鑰皆加密
scripts/restore.sh 備份目錄 --identity 私鑰檔 --verify-only
scripts/restore.sh 備份目錄 --identity 私鑰檔 --with-secrets
```

私鑰要另外保存；遺失後無法解開加密備份。密鑰內容透過管線加密，備份目錄不會出現密鑰明文。若不選 `--with-secrets`，還原時保留目前主機上的密鑰。搬到另一台主機時，先取得與備份相同的 HA 映像版本、執行 `scripts/install.sh --gh-auth` 安裝，再還原；外部 DNS 與 Cloudflare 路由需另外指向新主機。還原可接受同一個 HA 映像的不同 Podman 修訂版，不會自動跨 HA 映像版本還原。

已加密的完整備份可在確定目的地及私鑰保管方式後，使用 `bash scripts/backup-offsite.sh 備份目錄 --identity 私鑰檔 --remote 遠端名稱:目的地` 上傳。指令拒絕明文備份，會驗證私鑰、備份格式、資料與密鑰；複製到全新目錄後再次下載逐檔比對，最後才建立 `OFFSITE-COMPLETE` 標記。失敗可能留下沒有標記的未完成目錄，不自動刪除；還原時只選有標記的目錄，下載備份檔後排除該標記，再執行 `restore.sh --verify-only`。遠端只有加密資料及未加密的備份中繼資料（包括版本和密鑰名稱），不會上傳私鑰。此流程尚未接上排程，也尚未對正式異地儲存實測。

還原會先校驗，再停止 bot，另存一份 `pre-restore-<時間>/`，接著匯入資料、設定並重啟驗收。失敗會嘗試從這份舊資料自動回退；請保留它，直到確認服務與資料正常。`scripts/uninstall.sh --purge` 仍使用舊式的最後資料卷匯出，不包含 Podman 密鑰；要完整保存密鑰，請先做加密冷備份。

## 更新與移除

- 更新：拉新版本的 repo 後執行 `scripts/install.sh`。舊版的本機映像會保留，方便退回。
- 移除：執行 `scripts/uninstall.sh`，資料磁碟、密鑰與設定都會保留；加 `--purge` 才會刪除，刪除前會先做一份最後備份。

## 已知限制

- 沒有 HA 側邊欄，也沒有 HA 管理員驗證；改由主機帳號與 Cockpit 管理員群組決定誰是管理員（見「Cockpit 管理頁」）。
- 沒有 HA Supervisor 備份；改用本 repo 的冷備份與還原腳本（見上一節）。
- 外掛程式目前要求一定要有 `ingress_origin`，Podman 會自動用 bot 自己的網址代入。
- Chromium 的沙盒是關閉的，改靠容器隔離，和 HA、PaaS 相同。
- 目前正式站執行本機 Podman 衍生映像 `0.1.7-rc.27-1`（2026-11-29 19:08 起；HA rc.27 底層本身就帶著去背的泡泡頭盔圖示），固定 HA rc.27 私人 GHCR amd64 manifest digest，保留原資料與真手機註冊；模型閘道關閉（`WTB_LLM_GW_ENABLED=false`，和 HA、PaaS 預設相同）。Podman 衍生映像尚未推送 registry。詳見 [rc.27-1 部署證據](docs/validation/podman-rc27-1-deployed-20261129.json)與 [rc.27-1 候選驗收](docs/validation/podman-rc27-1-candidate-20261129.json)；前一版見 [rc.26-2 部署證據](docs/validation/podman-rc26-2-deployed-20261129.json)。手機的真機驗收結果與剩下的項目見 [剩餘真機驗收清單](docs/validation/podman-remaining-native-acceptance-20261126.json)。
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
- `tests/scheduled-backup.sh`：用真實的 Podman、systemd 與本 repo 的單元檔跑每日備份作業，只有應用是替身：忙碌、沒有維護保持介面、映像不符、正常的一晚、途中被終止、計時器與失敗通知信。會用到 bot 的正式名稱，只能在拋棄式帳號執行（要設 `WTB_TEST_THROWAWAY_ACCOUNT=1`；帳號裡已有 bot 就拒絕）。
- `tests/public.sh`：用本機的 TLS 替身試跑 `check-public.sh`，也確認它會擋下接錯的設定。
- `tests/runtime.sh`：用一個用完即丟、沒有網路的容器，跑 HA 外掛的執行期檢查（Odoo MCP 唯讀閘道、未配對與假冒 HA 入口的請求被拒、引擎版本），不影響已安裝的 bot。
- `tests/backup-restore.sh`：用拋棄式 Podman 資料卷測試明文／加密備份、SQLite、連結、合成密鑰、匯入與校驗拒絕；不碰正式資料卷。CI 另測危險 tar 路徑的拒絕。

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
