# 本機合成串流完整性與確認測試

本工具只在 `127.0.0.1` 建立臨時 TCP listener，將程式產生的固定合成資料經由 OS pipe 傳送至 TCP 接收端；不開啟使用者資料、不訪問遠端，也不建立資料檔。只需 Python 3 標準函式庫。

## 執行

```sh
cd tests/diagnostics/stream-integrity
PYTHONDONTWRITEBYTECODE=1 python3 stream_test.py
# 如需在本目錄更新紀錄（可選）：
PYTHONDONTWRITEBYTECODE=1 python3 stream_test.py > results.jsonl
```

預設每個情境 2 MiB，`--size-mib` 可選 1 至 16 MiB。資料分塊 16 KiB，逐塊產生、傳送和計算 SHA-256，不將完整負載保存在記憶體。程式另外使用小型 pipe／socket 緩衝和兩個執行緒；socket 傳送緩衝設為 32 KiB（實際大小由作業系統決定）。每個 socket 阻塞操作逾時 10 秒，並非整個測試的總時限。程式逐案例輸出 JSON，全部成功回傳 0，否則回傳非零；建議不要用未啟用 `pipefail` 的管線來判斷退出碼。

## 確認協定與判斷

1. 發送端宣告長度和 SHA-256，經 pipe 和 TCP 串流資料。接收端逐塊讀到宣告長度並核對 SHA-256，成功才送固定長度 `PREPARED:<hash>`。
2. 發送端完整讀取並驗證 PREPARED，才送 `COMMIT:<hash>`。接收端完整驗證後，將**記憶體中的模擬狀態**標成 committed，回覆 `COMMITTED:<hash>`。
3. 發送端完整讀取、逐位元組驗證最終回覆後才輸出 `success`。接收端拒絕則為 `rejected`；PREPARED 未收到或未送 COMMIT 為 `not_confirmed`；COMMIT 已送但最終回覆缺失、不完整或錯誤為 `unknown`。

`unknown` 不表示接收端失敗：接收端可能已提交而回覆遺失。此工具不自動重試；真實系統需要持久化操作識別碼、冪等性及獨立狀態查詢／協調後才能決定下一步。這是簡化的兩階段確認模型，不是具持久化及復原能力的分散式兩階段提交實作，也不提供驗證身分或加密。

## 情境與預期

| 情境 | 預期發送端 | 預期接收端 | 說明 |
|---|---|---|---|
| normal | success | committed | 長度、雜湊及最終確認完整 |
| slow_reader | success | committed | 接收端每次讀取後暫停 1 ms，檢查延遲讀取不造成誤判；未量測或保證觸發特定背壓 |
| truncated_pipe | rejected | rejected | 宣告 2 MiB，只送 1 MiB，接收端遇 EOF 拒絕 |
| wrong_sha256 | rejected | rejected | 資料完整，但宣告雜湊故意錯誤 |
| prepared_receipt_lost | not_confirmed | prepared | 接收端不送 PREPARED；發送端不提交 |
| commit_lost | not_confirmed | prepared | 模擬發送端未送 COMMIT；接收端未提交 |
| final_receipt_lost | unknown | committed | 接收端提交後不送最終回覆 |
| final_receipt_partial | unknown | committed | 接收端只送部分最終回覆後關閉 |
| client_did_not_read_final | unknown | committed | 接收端送完整回覆，客戶端刻意只讀前 10 bytes 後停止；不宣稱成功 |

2026-12-04 在 Podman 主機以預設 2 MiB 設定執行，9/9 個情境通過。正常案例預期與接收端 SHA-256 均為 `91d3beb88a9b2f778a6c44a1c53b63d3c79931845a9aef84b3fb414610bd1938`。時間為每次執行的觀測值，不是效能基準。

## 範圍限制

本工具沒有呼叫 `kubectl exec`、Kubernetes、容器 runtime 或遠端主機；本機 TCP 半關閉與故障注入也不能代表 Kubernetes 實際傳輸、代理、網路、程序退出或檔案系統行為。它只驗證這個示範協定在列出的合成條件下如何判斷；不能證明任何正式修補已正確，也不能代替實際環境的受控端到端測試。接收端不落盤、不執行 fsync；未測試真正的持久化、崩潰復原、斷線重連、冪等去重、同時多個客戶端或認證授權。
