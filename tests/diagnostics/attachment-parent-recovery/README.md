# rc31 附件缺父事件：source-only 候選

**隔離初版已被獨立審查指出阻擋缺陷，不適合合併或部署；不會被 Podman build 執行或套入正式映像。** 必須先閱讀 [REVIEW.md](REVIEW.md)：初版對循環與訊息結構的檢查不完整，以下原實驗報告中的概括應以審查結果為準。`candidate.patch` 保留供重現；修訂試驗見 [REVISION.md](REVISION.md) 與 `revised-candidate.patch`，仍有明確未解限制，不適合部署。

## 來源與範圍

固定 source 為 commit `49c44f1e7ca509d6d540a5401501bbd6c4a920e2`，以先前核實的 archive 與既有相依在自己的隔離 source 上修改；沒有部署或改正式服務。先核閱本機交接、0033 testkit、2026-12-06 渲染測試與協作樹 `3a2857c`；已看見的紀錄沒有實作此候選。不代表其他線不存在尚未交付的方案。

先前可重現：合成漏父或晚到父事件時，後五個附件存在於 state 但不在可見父鏈；不證明現場事件真的遺漏、亂序或根因已確認。實際事件可能是合法旁支或分頁未載入的祖先，因此不能用到達時間、最新 child 或唯一 child 推斷活動分支。

## 設計

在 `store.tsx` 只對選中 bot 的消息、且 parent 不在已載入訊息時排程背景 GET `/api/threads/:threadId/messages?limit=200`。每個 thread 同時最多一個、整體最多四個、30 秒冷卻、總逾時 5 秒；讀取失敗不動當前畫面。請求期間 transcript 更新可最多再讀一次；thread/branch 或畫面導航改變即放棄。允許更新前再次 flush 事件，核對相同 thread、選取狀態、訊息陣列、leaf 及 transcript generation，reducer 另做一致性檢查。

`missing-parent-recovery.ts` 只接受來源頁中的伺服器 active leaf 確實沿完整父鏈延伸目前 leaf；拒絕跨分支、斷鏈、循環、重複或結構損壞的頁面，拒絕本地同 ID 的 parent 不同。缺少的頁面訊息依伺服器頁順序插入；既有訊息物件保留，不以到達順序猜測。這是待審查的保守候選，不宣稱已涵蓋所有分支或平台情境。

## 測試

- 修改前 `recovery-red.log`：新整合測試的已知旁支對照通過；其餘 5 項在預期 recovery 請求未發生時失敗。這是紅燈，不是成功驗收。
- 初版實作與有界重試後，`recovery-validation.log`：5 檔 **267 passed / 0 failed / 0 skipped**。包括 8 項新 UI/store 整合、3 項新 parent 驗證、既有 store、快照導航及附件快照切換測試；stderr 有 KaTeX quirks mode 及既有假周邊快照警告。
- 之後加上拒絕不完整 message 的防禦檢查；最終 `recovery-final.log` 重新執行受影響兩檔，**11 passed / 0 failed / 0 skipped**。前一輪的其餘既有測試未在這一行驗證收緊後重跑。
- 定向 oxlint（4 個改動 source/test 檔）**0 warnings / 0 errors**。前端 `tsc -p tsconfig.json --pretty false` 分別使用 1 GiB 與 2 GiB 斷網唯讀容器，兩次均 exit 137、沒有輸出診斷；**完整前端型別檢查未完成**，不能報為通過。
- 所有 Vitest 使用 Node 24.22.3、Vitest 4.1.11、happy-dom、假的 EventSource/HTTP；沒有真實瀏覽器、實際 HTTP/SSE、伺服器或 attach-file 操作。測試容器無網路、唯讀 source／root、1 CPU、1 GiB、128 pids、私有 tmpfs。

## 檔案與交接

四個改動：`source/src/state/store.tsx`、`source/src/state/missing-parent-recovery.ts`、`source/src/state/missing-parent-recovery.test.ts`、`source/src/components/attachment-live-recovery.regression.test.ts`。相對固定 archive 的可審查 `attachment-parent-recovery-candidate.patch` 為 21,673 bytes，SHA-256 `6e542377582d60c37f3eb3dd6df1125de964e24f9c91cb967e6939a9da5af4cc`；在候選 source 上 `git apply --reverse --check` 通過（只檢查，未反向套用）。先前獨立渲染觀察測試保留。

限制：只處理當前選中 bot，不覆蓋群組、背景對話、fork panel 或完整分頁祖先；伺服器 200 筆頁無法證明鏈接時不改畫面。若讀取失敗、持續高頻變動超過兩次讀取、或冷卻內再次缺父，候選可能仍需後續重連／手動重新載入。背景請求在隱藏頁面由既有 API 機制延後，仍受此次 5 秒中止。HTTP 服務端對 page 與 SSE 的時序、未完成的分支 POST、實際反向代理及裝置行為尚需獨立驗證；不應單憑此候選部署。

測試前磁碟可用 `21,341,470,720` bytes，MemAvailable `8,089,348` KiB；最後分別 `21,322,952,704` bytes、`8,196,456` KiB，SwapFree `276` KiB。均低於完整映像 30 GiB／12 GiB gate，未建映像或清理其他工作目錄，也未推送。
