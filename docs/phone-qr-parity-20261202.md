# Podman QR 對齊候選，2026-12-02

基底為 upstream main `33d8df7bf1eb16877ef04afbe610db9ca0c06f98`，版本仍為 `0.1.7-rc.27-2`。沒有發布或升版。

原本 `pair.cjs` 的終端機 QR 與 Cockpit JSON `qrSvg` 直接編碼 `inviteUrl`，所以仍是 `openmausbot://pair?…`，與 HA rc.28 已採用的 scanner HTTP(S) `/pair#code=…` 不一致。

現在兩個 QR 都編碼從已配置 public origin 與同一個單次碼組成的 `qrUrl`。`inviteUrl` 原樣保留給 Cockpit 的「開啟 App」。不使用外部 QR 服務、不兌換配對碼，仍保留每位管理員的撤銷範圍及顯示失敗時撤銷。非 HTTP(S) 網址在產碼前拒絕。

`node --test tests/*.test.cjs`：51 項通過。新增測試以本機假 owner API 驗證終端機與 SVG generator 收到正確 scanner URL、fragment 編碼、舊連結保留、非 HTTP(S) 拒絕及無兌換呼叫；既有撤銷、期限、管理員範圍、入口、品牌及頁面測試也通過。測試只建立合成資料，不接觸正式服務、真邀請或裝置。

尚未用真正 SVG 解碼器、手機鏡頭或已安裝 Cockpit 驗收。真正的取消／成功配對及單次碼兌換，需由 owner 在正式授權範圍另驗。此候選不會帶入 HA 未合併的推播／音訊修補；Podman 的基底 digest 仍是 HA rc.27，必須待新 HA 映像正式核准發布後才另行更新 pin，不能虛構 digest。
