# 附件缺父候選：獨立審查阻擋項後的修訂

## 證據與來源

固定基準為 `49c44f1e7ca509d6d540a5401501bbd6c4a920e2`。先只讀協作樹，看到已有其他線登記原候選，未修改其工作樹。本修訂、測試、紀錄和 patch 均在本線既有 `attachment-rc31-source-fixture-20261204`。先加測試再修改實作；`review-blockers-red.log` 在舊候選上結果 **7 failed / 11 passed**：leaf 祖先循環、旁支循環、壞巢狀附件、超過 200 筆、失敗後重試、過時快照後重試及 thread SSE generation 改變後重試，各自失敗。

## 修訂

- 對已載入訊息與頁面合併圖的所有已知父鏈做環檢查，涵蓋目前 leaf、其祖先及旁支；頁面上限 200 筆。`visibleMessages` 與 `switchBranch` 另設 visited，避免已有循環時無限走訪。
- 頁面只可補入活動父鏈缺少的節點，其他旁支頁面訊息不加入。缺失節點目前只接受 `id`、`parentId`、`role`、`kind`、`text`、`at` 的完整純文字紀錄；檢查欄位與 primitive 型別，不默默刪去其他欄位。帶附件、工具或任何額外欄位的缺失節點一律拒絕，不把未驗證的巢狀資料交給渲染器。
- 每次 recovery 最多三次讀取，間隔 0、250、750 毫秒，整段 5 秒 abort；保留每 thread 一個、總數最多四個、30 秒冷卻。讀取失敗、回覆過時或同 thread SSE generation 更新後重新讀取；每次只在未有使用者導航的條件下重新取得目前 leaf/generation。使用者選分支時也增加導航 revision，因此即使 SSE 跟著抵達仍不以舊請求覆寫選擇。訊息、leaf、generation 在請求期間改變則舊結果丟棄；reducer 再核對一次。
- thread SSE 已先把 active leaf 指向最新訊息時，允許相同 leaf 的權威頁面只填補該 leaf 的缺失祖先；前述完整圖檢查及純文字契約仍適用。

## 驗證與檔案

`review-blockers-validation.log`：包含新舊候選 UI/store 測試、純函式、既有 store 與快照／導航共 5 檔 **279 passed / 0 failed / 0 skipped**；包含三次上限、失敗後使用者切換分支停止重試、SSE 已設 leaf 後補祖先，以及已存在循環的顯示函式有限終止。stderr 含 KaTeX quirks mode 和既有假周邊快照的警告。五個改動檔定向 oxlint **0 warnings / 0 errors**。Node 24.22.3、Vitest 4.1.11、happy-dom、假 HTTP/EventSource；所有執行斷網、source/root 唯讀、1 CPU、1 GiB、128 pids、私有 tmpfs。本輪沒有做完整 typecheck 或重型 build。

修訂 patch `attachment-parent-recovery-reviewed-candidate.patch`，30,471 bytes，SHA-256 `0c14d1a70499ad1f191f174f7c24fed3175aee7bee73b2ca04e6654dae8a8239`。以固定 archive 取出兩個原產品檔，在獨立小型目錄執行 `git apply --check` 通過；候選 source 的 `git apply --reverse --check` 亦通過。patch 含：`src/state/store.tsx`、`src/state/snapshot-navigation.ts`、`src/state/missing-parent-recovery.ts`、`src/state/missing-parent-recovery.test.ts`、`src/components/attachment-live-recovery.regression.test.ts`。原 `REPORT-parent-recovery-candidate.md` 與舊 patch 保留供歷史比對，並不代表本修訂。

## 尚未解除的限制

**不是 ready 或可部署結論。** 三次讀取及五秒預算耗盡後不再自動 retry，即使稍後 parent 到達且 parent 本身沒有缺父也不會自動重啟；需後續受控喚醒機制或重新連線／載入。純文字白名單會拒絕真實世界中帶工具、附件、額外 metadata 的缺失父節點，因此未能保證實際附件事件序列一定自動修復。頁數限制在 `api()` 的 `res.json()` 完成後才驗證，目前沒有傳輸位元組上限，不能抵抗過大 JSON 回應的解析資源消耗；不宣稱已處理該風險。僅處理選中 bot，不涵蓋群組、fork panel、背景對話及無法由頁面證明的鏈。沒有真實瀏覽器、服務端、實際 SSE／HTTP、attach-file、正式環境或裝置驗證，未確認現場根因。先前完整型別檢查在 1/2 GiB 均 exit 137，本輪依要求未重試。

執行前磁碟 `21,319,958,528` bytes 可用、MemAvailable `8,139,400` KiB；執行後 `21,056,118,784` bytes、`8,059,240` KiB，SwapFree `52` KiB。未達完整映像 30 GiB／12 GiB gate，未建映像、清理、推送、部署或連線正式服務。
