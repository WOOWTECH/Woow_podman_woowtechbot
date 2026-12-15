# Podman 正式站附件瀏覽器驗收：2026-12-02

- 正式站映像：`localhost/woowtechbot-podman:0.1.7-rc.27-3`，映像 ID `00bd83c1ae9275a24578554277dd5ff34f89d044327e7e45349aad264da0cb2c`。
- 使用隔離容器的 Linux Headless Chrome 158，經正式 HTTPS 入口，以一次性邀請建立短效 client 權限登入。測試後從該瀏覽器登出，登出 API 回 200，後續 session 請求回 403；未使用現有裝置的登入。
- 測試對象為專用測試 bot 的兩個既有測試對話，檔案均為非敏感測試內容。未傳送新的 bot 訊息。
- 透過對話附件按鈕下載各檔，以 SHA-256 比對下載檔與正式服務工作目錄原檔，再將行動尺寸下載檔與桌面下載檔逐位元比對。桌面、390×844 手機尺寸、820×1180 平板尺寸的 Chromium 視窗均通過；後兩者是視窗尺寸模擬，不是真機，也沒有模擬手機系統或瀏覽器引擎。

| 格式 | 測試下載檔 SHA-256 |
| --- | --- |
| PDF | `8b7df6db7d2f7cd7ed30267b4f7efcd913b613482808e4b96e4b2b20502e6de1` |
| DOCX | `b374b24b233bb7f6acc988f0e5cf7010d117b2a23dea4d4c90be65cc42030bab` |
| PPTX | `5e449480048860b3a11b1582d0221f0d50602d91941697db554e564d9e4c96a8` |
| MP4 | `de7717aad240b1bd329318683586f1f268744b0cb63a5b16136ac2e3facc5a60` |
| ZIP | `9ba137d2335db58e1fdc43bd0401e3f3c27b7dd12cd58277c5dd7a3e690087ea` |
| HTML | `ad76cde2dc1970de416cda55e62c4b26de80c28b13664087d7ab8cf824f12999` |
| SVG | `b1160461af82333c11e20e2e896593a4a8da66717db3d3a285bbb85b5cb66f8b` |

MP4 的網站內預覽播放完整 2 秒，媒體元素無錯誤。HTML 預覽 iframe 有空的 `sandbox` 屬性及 CSP，並顯示測試內容。經正式 HTTPS 入口以已登入 client 查詢 HTML／SVG 的訊息附件與直接附件兩種路徑，均回傳 `application/octet-stream`、附件下載、`nosniff`、`private, no-store`；未登入的實際測試附件請求回 403。

## 尚待驗收

尚未在實體手機或平板上下載、開啟、預覽或播放各格式；iOS／Android 上的原生 App、Safari／Chrome 與外部檔案檢視器行為不能由上述 Chromium 視窗模擬推定。待既有裝置 runner 可用時逐格式記錄下載、開啟、內容與播放結果。上述測試也不等於驗證不同權限使用者之間的所有附件存取情境。
