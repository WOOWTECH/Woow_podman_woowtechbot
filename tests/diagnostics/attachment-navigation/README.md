# 附件快照與對話切換：隔離回歸測試素材

此測試素材以 HA rc.22 準備 source（上游基準 `b832de78c43c8d76e92d6f50fb1a8d33be364480`）為對象，掛載 StoreProvider、ChatView 和附件元件，以 happy-dom、假的 HTTP 與 EventSource 重現：舊快照尚未回來時切換對話，新的附件事件先到達，待舊快照回傳後仍顯示新對話的附件且不重複。

2026-12-04 最初在 rc.22 隔離 source 上以 Node v22.23.4 與 v24.22.3 分別執行，各為 1 passed。

其後從 cluster1 唯讀取得固定 Git commit `49c44f1e7ca509d6d540a5401501bbd6c4a920e2` 的 source archive，遠端與本機均為 262,389,760 bytes，SHA-256 `5792c53c5d11425d0b38eabca515d5b5030ebddfd0989c57b57ba762dc2b264d`。archive 內及解開後的 `store.tsx`、`snapshot-navigation.ts`、`ChatView.tsx`、`AttachmentGallery.tsx` 雜湊與已核實的該 commit 及 HA rc.31 最終組裝逐一相符；這不代表全部原始碼或編譯產物都已逐檔核對。`package.json` 和 lockfile 與既有隔離測試副本相同，使用本機既有相依，未安裝或下載套件。

使用此固定提交 source、Podman rc.31-1 映像的 Node v24.22.3 及不連網的隔離容器，原 fixture 和設定未修改，測試為 **1 passed**。這仍是 happy-dom 搭配假 HTTP 與假 EventSource，不是真正瀏覽器、網路重連、伺服器或正式站端到端驗收；不代表 HA、PaaS 或 Podman 正式附件流程已通過，也不能確認現場根因。

HA 後續另以既有授權管道交付兩組封裝，2026-12-04 均核對下載大小、整檔 SHA-256、內嵌清單與外部清單一致，並逐檔核對 SHA-256 和 Git blob：

- 共用固定 source ZIP：177,099,259 bytes，SHA-256 `9317d22d25bc7294414ffdbf62771529efea7bbe7e43fa9f970f73d8bb0bf69b`；8,731 檔，raw 255,485,538 bytes，revision `49c44f1e7ca509d6d540a5401501bbd6c4a920e2`。其外部 manifest 為 2,258,418 bytes，SHA-256 `d8c32fcc34cdc9b6b6d684635b2267634fb2bc9a1f7d606939a65c2eb678fc11`。
- HA 選定封裝輸入 ZIP：939,571 bytes，SHA-256 `01549339279d924236469d91f7f2bf1b09a191280f498b08e7fbe5e72258d953`；189 檔，raw 2,588,338 bytes，revision `3f977bd7f4fc4bb7e79ab60d533e9c1481c13e85`。其外部 manifest 為 49,230 bytes，SHA-256 `28a1b2df579573a5eccf9803e4d9ad2eb6f1a1d3af812ee72fb29ba49a0cb0a6`。這是選定的封裝輸入，並非完整 toolchain、HA 映像或已建置產物。

上述逐檔核對確認交付 ZIP 與其 manifest 一致；既有測試是以同一固定 commit 另行取得的 Git archive 執行，並已比對四個相關前端檔案，並非從交付 ZIP 重新建置映像。

在適用的隔離應用程式 source，先確認版本及相依環境，將 `attachment-ui-vitest.config.ts` 放在 source 根目錄、`attachment-snapshot-navigation.regression.test.ts` 放在 `src/components/`，再依該 source 的相依與版本要求執行：

```sh
./node_modules/.bin/vitest run src/components/attachment-snapshot-navigation.regression.test.ts --config attachment-ui-vitest.config.ts --reporter=verbose
```

不同版本可能需要調整 fixture 和設定，應另外驗證 HTTP/SSE、真瀏覽器和實際附檔，不可把此測試當成端到端驗收。

2026-12-06 對固定 rc.31 `49c44f1e` 加入 `attachment-live-render-gap.regression.test.ts`：以真實 StoreProvider／ChatView、happy-dom、假 HTTP 和假 EventSource 對照，順序到達的六筆附件全可見；人為將中間父事件延後，六筆附件都進入 state，父事件到達後後續五筆仍未顯示。兩項觀察斷言 2 passed、0 skipped，並不表示隱藏附件符合需求。這只揭示合成事件順序下的行為，不能證明正式站曾有事件遺漏或亂序，也不能推定根因。未測真實 SSE、瀏覽器、伺服器或重新載入；尚未取得 HA/PaaS 四情境完整實作，無法確定是否重疊。測試同樣放進隔離 source 的 `src/components/` 執行。
