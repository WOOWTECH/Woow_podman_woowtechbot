# 附件快照與對話切換：隔離回歸測試素材

此測試素材以 HA rc.22 準備 source（上游基準 `b832de78c43c8d76e92d6f50fb1a8d33be364480`）為對象，掛載 StoreProvider、ChatView 和附件元件，以 happy-dom、假的 HTTP 與 EventSource 重現：舊快照尚未回來時切換對話，新的附件事件先到達，待舊快照回傳後仍顯示新對話的附件且不重複。

2026-12-04 在該隔離 source 上執行為 1 passed；Node v22.23.4 低於其 package 宣告的 >=24，該次結果不是正式支援版本驗證。本素材尚未在 rc.31 對應 source、真正瀏覽器或正式服務驗證，亦不代表 HA、PaaS 或 Podman 正式附件流程已通過。它不測實際網路斷線、重連或伺服器。

在適用的隔離應用程式 source，先確認版本及相依環境，將 `attachment-ui-vitest.config.ts` 放在 source 根目錄、`attachment-snapshot-navigation.regression.test.ts` 放在 `src/components/`，再依該 source 的相依與版本要求執行：

```sh
./node_modules/.bin/vitest run src/components/attachment-snapshot-navigation.regression.test.ts --config attachment-ui-vitest.config.ts --reporter=verbose
```

不同版本可能需要調整 fixture 和設定，應另外驗證 HTTP/SSE、真瀏覽器和實際附檔，不可把此測試當成端到端驗收。
