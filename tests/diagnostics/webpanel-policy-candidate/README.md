# 0033 WebPanel source-only 獨立核對

此目錄是待審查的**來源候選與回歸測試素材**，不會被 Podman 映像建置或執行流程自動載入，也不表示正式服務已更新。`0033.patch` 是產品候選；`regression-test.patch` 是另行新增的測試，兩者在下列固定前置來源上可乾淨套用，並能逐位元重現本次測試的兩個檔案。`review-vitest.config.ts` 為隔離測試設定，應複製到隔離來源根目錄。維持不連網，以已有的相依和 Node 24 執行 `vitest run src/components/WebPanelPage.test.ts --config review-vitest.config.ts`；不要在正式站或資料目錄操作。

- Candidate：`0033.patch` 995 bytes，SHA-256 `a10124c657c8ba89d44d468aa7a30a6848c2d33d30187f60b4bf16f121494be4`；原始 manifest 858 bytes，SHA-256 `2f5ce67ae097388bea421d1525009a7daf638d8473c18feab1afe0c507f2fbca`。遠端 HA 封裝 commit `e2146c48676afc279ec98c70c1e8ffd9fa6b7dec` 同路徑 patch 的 bytes／SHA 相同。
- 精確共同前置是 `dc3db7a7ba6d1d99b19f7cb1dff7df0f184f9f79`，它是共同修正 commit `a16b965a6d5efa8a50776be8eedc7c516c0f78d3` 的直接父版，也以已固定 rc.31 `49c44f1e7ca509d6d540a5401501bbd6c4a920e2` 為祖先。二者在 `src/server/electron/shared` 的差異是新增測試 fixture，產品程式未變。`git diff dc3db7a7 a16b965a -- src/components/WebPanelPage.tsx` 的 SHA-256 即上述 0033 patch SHA。
- 在嚴格 SSH host key 驗證下唯讀取得固定父版 archive，遠端及本機均為 262,594,560 bytes／SHA-256 `e578cc5ca8d2f4ccaa0671f9df2f27d81b6ee525e6a9cdad20c972465026e381`；tar 的 commit ID 為 `dc3db7a7ba6d1d99b19f7cb1dff7df0f184f9f79`，僅含一般檔案及目錄，以 Python data filter 解開。沒有使用目前 HEAD。
- `git apply --check` 通過；僅在 `source/` 副本執行 `git apply`。套用前 `WebPanelPage.tsx` SHA-256 `62a1b595849f566eca5d782337e826c5a1ffd4e213bcf9a7f4fb89d224cb1101`；套用後 `3ef0e2d169697a0d076a538496c50c1255fc9ffc168a0a84cf03d3a1728faf7c`，與 HA source reconstruction 收據及共同參考 `23f99f473bfb04750aea68a7391e941f088cd9d9` 的檔案一致。`src/lib/published-apps.ts` 的 `SITE_FRAME_ALLOW` 及 SHA-256 `f80f9f2db7c50a0d6a39798560d9ca04921c0ea62c248da91190db8c4e12324f` 保持不變。

## 相依與資源

`package.json` SHA-256 `5770278b9d0afce1d9dd91a18632df4ed9b0d73aba2f5bff41e59eba93eed507`、`pnpm-lock.yaml` SHA-256 `f1f50921f85b2bd76a4381f96ae1d0c3d5fe404a379a3912083f873fb1a71be1` 與先前本機 Node24 測試相同；複製既有 `node_modules`，未安裝或下載套件。來源 copy 約 2.3 GiB 既有依賴加 archive。10:21 台北時間可用磁碟 19,829,297,152 bytes（18.467 GiB）、MemAvailable 8,418,452 KiB；執行後 10:27 可用磁碟 16,831,180,800 bytes（15.675 GiB）、MemAvailable 8,180,904 KiB、SwapFree 60 KiB。空間和記憶體均會變動。這些數字未達 HA 所記錄的完整映像 30 GiB／12 GiB gate；本次沒有建完整映像，也沒有繞過該 gate。測試容器限制 1 GiB、1 CPU、128 pids、90 秒、無網路、唯讀 root、隔離 /tmp 與唯一 source bind mount。

## 本次實跑

只新增一項測試到 `source/src/components/WebPanelPage.test.ts`，斷言普通 URL iframe 的 allow 完整六項拒絕設定，及既有 sandbox/referrer 設定。

- 套用前只執行新增案例：預期紅燈，1 failed、11 skipped；因 `allow` 為 null。見 `red.log`。
- 套用後執行整個原測試檔：12 passed（原有 11 項與本次新增 1 項），0 failed；Node 24.22.3／Vitest 4.1.11。見 `green.log`。
- happy-dom 輸出 iframe loading disabled 的 DOMException；測試回 0，但不執行 iframe 頁面或瀏覽器權限機制，不能視為真實拒絕定位或 302/307 redirect 驗證。

HA 後續交付的共同測試套件 `4cfc7cb3919f90cd17d6780017129fb93ff4b29b`（基準 `49c44f1e`）ZIP 為 63,516 bytes、SHA-256 `9053bb5d84e123009d908a4f50cb1013207773a25ee24b2627d5053f2c473562`；manifest 為 5,869 bytes、SHA-256 `15db317bc9b8a9db7f5e5bdc8d2f1acf527d3b3f281614840c6e5f776c48a687`。已核對 16 個 overlay 檔案以及固定基準的 12 個既有依賴檔案大小與 SHA-256；這不是執行這些 overlay 瀏覽器測試的證明。

使用 Node 24.22.3、無網路與來源唯讀容器，另外在固定 rc.31 `49c44f1e` 執行原有 `WebPanelPage.test.ts` 11 項及 `preview.security.test.ts` 13 項，全部通過、0 skipped；在 `dc3db7a7`＋0033 的隔離候選再次執行 `preview.security.test.ts`，13 項通過、0 skipped。這些仍是 happy-dom，沒有測瀏覽器的 iframe 權限。容器應設定 `NODE_ENV=test`；繼承映像的 production 設定時會在收集測試前失敗，並沒有執行任何測試。

既有 Podman rc.31 source 未修改；測試 runner 使用本機現有 rc.31 image 作為 Node 可執行環境，`--network=none --read-only --pull=never`，不是建映像、升級或正式服務操作。

## 原線結果與剩餘風險

HA `e2146c4` 收據記錄其原線前端 build、12 checkpoint Chromium workflow 等驗證；共同來源文件另記錄 Chromium 143 的 302/307 redirect matrix。這些是原線報告，本次未重跑或宣稱由本線完成。

0033 把 camera、microphone、geolocation、display-capture、clipboard-read、autoplay 全部套上 `none`，影響不只定位，可能改變原本 URL panel 功能，需產品確認預期。`allow-scripts allow-same-origin` sandbox 沒改；`allow` 是權限限制，不是通用 same-origin/DOM 隔離；初始 URL 驗證本身不能代表 redirect 後的所有安全性。原線合成 redirect 覆蓋的真實 `serveStatic` 路徑返回防嵌入 headers，不能據此宣稱所有正式路徑或其他瀏覽器均安全。Podman/PaaS 真正環境、iOS/native、實際 GPS/權限仍未在本線驗證，也沒有 image、deployment 或 production 結論。不可將此候選單獨當成已核准 rc.32 release。
