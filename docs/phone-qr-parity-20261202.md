# Podman 手機 QR 對齊 HA（2026-12-02 候選，2026-12-15 併入 main 後更新）

## 現況

- 基底：main `146fd74`（Cockpit 設定頁，PR #29）。`VERSION` 仍是 `0.1.7-rc.31-2`；這個 PR 不升版、不發布、不建置映像。
- `pair.cjs` 在映像裡（`image/rootfs/opt/woowtechbot-podman/`），所以這個修正要等下一次映像修訂（重新建構）才會進到主機；單獨合併只改 repo。
- HA 從 rc.28 起，手機 QR 改為已設定公開網址的 `/pair#code=…`；Podman 的基底映像是 HA rc.31，比 rc.28 新。

## 問題與修正

原本 `pair.cjs` 的終端機 QR 與給 Cockpit 頁的 JSON `qrSvg` 直接編碼 `inviteUrl`，所以是 `openmausbot://pair?…`，與 HA 的 `<公開網址>/pair#code=<配對碼>` 不一致。

現在兩個 QR 都編碼同一個 `qrUrl`：`WTB_PUBLIC_URL` 的 origin、`/pair#code=`、以及 `encodeURIComponent` 編過的同一個單次碼，與 HA `pairing-portal.cjs` 的 `externalUrl` 組法相同。`inviteUrl` 原樣保留給 Cockpit 頁的「開啟 App」按鈕。不使用外部 QR 服務、不兌換配對碼，仍保留每位管理員各自的撤銷範圍，以及「顯示失敗就取消」。不是 HTTP(S) 的公開網址在產生配對碼之前就拒絕。

## QR 出現在哪裡（main，2026-12-15）

| 位置 | 內容來源 | 對齊 |
|---|---|---|
| `scripts/pair.sh phone`（終端機 QR） | `pair.cjs` 的 `render()` 以 `qrUrl` 畫 | 是 |
| 套件自帶的 Cockpit 管理頁（工具 → woowtechbot）手機配對 | `pair.cjs phone --json` 的 `qrSvg`，由 helper 轉給頁面，頁面只當圖片顯示 | 是 |
| Cockpit「應用軟體」設定頁（PR #29） | 沒有配對，也沒有 QR | 不適用 |

兩個 QR 都由 `pair.cjs` 產生，所以只有一個地方要改，也不會再出現兩邊格式不同的情況。

## 限制

- App 的掃描器只接受 HTTPS 的 `/pair#code=…`（依 HA 的驗收紀錄，那是對 App 原始碼的核對，沒有相機測試）。`WTB_PUBLIC_URL` 若是 `http://`，Podman 和 HA 一樣仍會畫出 QR，但掃描器不會接受；請改用手動輸入畫面上的伺服器網址與配對碼。
- `WTB_PUBLIC_URL` 只能是 origin（沒有路徑、查詢、片段與帳密），啟動程式和 HA 都這樣檢查；QR 內不會有路徑前綴。

## 驗證

本機（Node 22、Python 3.12，沒有安裝 npm 套件、沒有 podman）：

- `node --test tests/*.test.cjs`：全部通過。`tests/pair.test.cjs` 以本機假 owner API 驗證：終端機 QR 與 JSON `qrSvg` 收到的值就是 `https://<公開網址>/pair#code=<碼>`、碼放在 fragment 並編碼、`inviteUrl` 仍是 `openmausbot://pair?…`、`ftp:`／`file:`／`javascript:` 在產碼前被拒絕且沒有任何 owner API 呼叫、無法顯示的碼會被取消、沒有兌換呼叫。
- `python3 tests/test_cockpit_helper.py`：全部通過。Cockpit helper 以真的 `pair.cjs` 和假 app 產生手機配對，頁面拿到的 QR 內容（測試替身 `tests/fixtures/addon/qr.cjs` 會把要編碼的值記在 `data-value`）等於 `url` 欄位的 `<公開網址>/pair#code=<碼>`，而且不等於 `inviteUrl`。把 `pair.cjs` 改回編碼 `inviteUrl` 時這個測試會失敗。
- 測試只建立合成資料，不接觸正式服務、真邀請或裝置。

沒有驗證：

- 沒有用真的 QR 解碼器、手機鏡頭或原生 App 掃描；repo 內的 QR 函式庫只是測試替身，真的 `qr.cjs` 在映像裡。
- 沒有在已安裝的 Cockpit 或真映像上跑（`tests/cockpit-page.cjs` 需要 Cockpit 與瀏覽器，這裡沒有執行）。
- 沒有做真正的取消、成功配對與單次碼兌換；這些需由 owner 在正式授權範圍另驗。
