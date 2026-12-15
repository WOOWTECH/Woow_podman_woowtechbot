# 備份保留清理：選取後目錄替換風險

核對來源：Podman PR #19 草稿 `e8cf723dbef713a04dbec9af57a467717a057042`。正式 woowtechbot 每日備份計時器未安裝／啟用；本次未執行任何正式備份或清理。

`scripts/backup-retention.py` 的 `eligible()` 先核驗目錄內容與摘要並回傳路徑；`main()` 之後以該路徑呼叫 `shutil.rmtree()`。若具備該目錄修改權的另一程序在兩者之間把選定的目錄更換為另一個同名目錄，後者可被刪除而未經核驗。這是條件式競態，沒有證據顯示正式站曾發生，也尚未證明目前排程執行路徑會呼叫 retention（排程本身仍被阻擋）。

2026-12-06 使用 Python `tempfile.TemporaryDirectory` 和猴子替換 `eligible()` 的隔離合成實驗，模擬選取後的同名目錄替換，再執行原 `main --apply`：`replacement_deleted=True`、`original_preserved=True`。這驗證 main 與路徑重用的交界，並未測真實並行調度。沒有接觸使用者備份。

在設計並測試整個清理生命週期及鎖語意前，不要把單純重新算摘要視為原子保證；需要避免錯誤刪除、處理並行替換、symlink/rename、崩潰與失敗復原，並與排程持鎖方式一起驗證。不要因此解除既有的排程啟用阻擋。
