# 附件快照與對話切換：隔離回歸測試素材

此測試素材以 HA rc.22 準備 source（上游基準 `b832de78c43c8d76e92d6f50fb1a8d33be364480`）為對象，掛載 StoreProvider、ChatView 和附件元件，以 happy-dom、假的 HTTP 與 EventSource 重現：舊快照尚未回來時切換對話，新的附件事件先到達，待舊快照回傳後仍顯示新對話的附件且不重複。

2026-12-04 最初在 rc.22 隔離 source 上以 Node v22.23.4 與 v24.22.3 分別執行，各為 1 passed。

其後從 cluster1 唯讀取得固定 Git commit `49c44f1e7ca509d6d540a5401501bbd6c4a920e2` 的 source archive，遠端與本機均為 262,389,760 bytes，SHA-256 `5792c53c5d11425d0b38eabca515d5b5030ebddfd0989c57b57ba762dc2b264d`。archive 內及解開後的 `store.tsx`、`snapshot-navigation.ts`、`ChatView.tsx`、`AttachmentGallery.tsx` 雜湊與已核實的該 commit 及 HA rc.31 最終組裝逐一相符；這不代表全部原始碼或編譯產物都已逐檔核對。`package.json` 和 lockfile 與既有隔離測試副本相同，使用本機既有相依，未安裝或下載套件。

使用此固定提交 source、Podman rc.31-1 映像的 Node v24.22.3 及不連網的隔離容器，原 fixture 和設定未修改，測試為 **1 passed**。這仍是 happy-dom 搭配假 HTTP 與假 EventSource，不是真正瀏覽器、網路重連、伺服器或正式站端到端驗收；不代表 HA、PaaS 或 Podman 正式附件流程已通過，也不能確認現場根因。

在適用的隔離應用程式 source，先確認版本及相依環境，將 `attachment-ui-vitest.config.ts` 放在 source 根目錄、`attachment-snapshot-navigation.regression.test.ts` 放在 `src/components/`，再依該 source 的相依與版本要求執行：

```sh
./node_modules/.bin/vitest run src/components/attachment-snapshot-navigation.regression.test.ts --config attachment-ui-vitest.config.ts --reporter=verbose
```

不同版本可能需要調整 fixture 和設定，應另外驗證 HTTP/SSE、真瀏覽器和實際附檔，不可把此測試當成端到端驗收。
