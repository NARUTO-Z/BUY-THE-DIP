# BUY THE DIP Web v3.0

新版由 GitHub Actions 產生收盤快照，GitHub Pages 提供靜態頁面。正式網址為 <https://naruto-z.github.io/BUY-THE-DIP/v3/>。瀏覽器開啟頁面時會讀取快照，每五分鐘重新讀取。模擬器輸入保存在瀏覽器的 localStorage，同步流程只處理公開行情 JSON。

## Pages 與自動更新

此儲存庫的 Pages 原先由 `main` 根目錄發布。審查並合併後，可在 **Settings → Pages → Build and deployment** 選擇 **GitHub Actions**。在 **Settings → Secrets and variables → Actions → Variables** 加入 `V3_PAGES_ACTIONS=true`，再由 **Actions → Market snapshot and Pages → Run workflow** 選擇 `main` 與 `all`。部署成品同時包含原本的根目錄 `index.html` 與 `v3/`。

| 更新 | 台北時間 | GitHub Actions UTC cron |
| --- | --- | --- |
| 美股與 VIX | 週二至週六 07:00 | `0 23 * * 1-5` |
| 台股 | 週一至週五 14:00 | `0 6 * * 1-5` |

排程只從預設分支執行，可能因 GitHub 排程負載延遲。更新工作以 `GITHUB_TOKEN` 保存快照，再於同一執行中透過 Pages 成品部署。GitHub Pages 的分支發布機制不會因該權杖的提交自動重建。若 `main` 的規則禁止 Actions 寫入，快照提交會失敗，Actions 會顯示 Git 錯誤。任何單一來源失敗時，工作會保存可用快照並標記失敗標的，最後以失敗狀態提示維護者。[GitHub Pages 發布設定](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site)

## 行情來源與口徑

| 標的 | 來源 | 公開快照與驗證 |
| --- | --- | --- |
| TAIEX | 臺灣證券交易所「發行量加權股價指數歷史資料」 | 官方交易時段 OHLC，政府資料開放授權條款第 1 版。 |
| 0050 | 臺灣證券交易所「盤後資訊 > 個股日成交資訊」 | 官方交易原價。參考區間自 2025 年分割恢復交易日之後開始。任何疑似分割的大幅價格不連續會暫停更新，待核對官方公告及基準。 |
| VIX | Cboe VIX 歷史資料 CSV | 預設缺值。持有公開展示及重發許可後，才設定 Actions 變數 `CBOE_VIX_PUBLICATION_AUTHORIZED=true`。 |
| SPX、NDX、SOX、DJIA、VOO、QQQM、SOXQ | 具有公開發布許可的獨立供應商 | 透過 Actions Secret 設定。未設定時顯示缺值。 |

台股快照由本專案依臺灣證券交易所資料整理，資料著作來源為臺灣證券交易所。[加權指數資料集](https://data.gov.tw/en/datasets/11755) · [個股日成交資料集](https://data.gov.tw/dataset/11549) · [政府資料開放授權條款](https://data.gov.tw/license) · [0050 分割公告](https://wwwc.twse.com.tw/zh/ETFortune/announcement?company=A00005&date=20250509&fund=0050&seq=1&type=other) · [Cboe VIX 歷史資料](https://www.cboe.com/tradable-products/vix/vix-historical-data) · [Cboe 網站條款](https://www.cboe.com/terms/)

交易日使用 XTAI 與 XNYS 一般交易時段日曆，依交易所時區與收盤時間判斷，涵蓋通常的假日和提早收盤。VIX 歷史檔只採用與美股正常交易日相符的收盤資料，並等到 Cboe 指數正常發布時段結束後才接受當日資料。對於日曆尚未納入的臨時停市或個別停牌，缺少預期交易日會保留最後有效快照並標示問題。盤前、盤後、夜盤及未完結日線不參與計算。

## 美股來源設定

以 `US_MARKET_FEEDS` Actions Secret 保存 JSON，每個標的為一或兩個供應商設定。網址可依合法授權使用有簽章的 HTTPS CSV 端點。公開快照只保存 `provider` 作為資料署名、驗證過的行情與時間資訊。

```json
{
  "VOO": [
    { "provider": "Provider A", "url": "https://provider-a.example/voo.csv", "first_session": "2010-09-09" },
    { "provider": "Provider B", "url": "https://provider-b.example/voo.csv", "first_session": "2010-09-09" }
  ]
}
```

CSV 欄位為 `symbol,date,session,basis,open,high,low,close`。使用 ISO 日期及無千分位的十進位價格。一般交易時段填 `regular`，其他時段可另列，更新器只接受 `regular`。指數 `basis` 填 `price_index`。ETF 填 `split_adjusted`，以最新單位價格為準，只調整分割，不含股息再投資。提供來源的官方收盤價資訊，並確認兩份資料各自授權且供應商、上游資料與網域獨立。不同網址、不同子網域或不同經銷商轉售同一資料都不足以作交叉驗證。

兩個獨立來源的雙日 OHLC 逐項一致才標記「交叉驗證」。單一可用來源標記「候選」。完整 ATH 基準還要求起始日期與標的可驗證的歷史起點一致、交易日覆蓋完整、價格口徑一致、兩個來源的歷史收盤相符。早於現有日曆覆蓋的指數歷史會標記為參考。TWSE 的近期歷史基準同樣標記為參考。只有基準已驗證、行情未過期且達標時，才顯示正式達標。候選、參考或過期行情仍可用手動假設方式進行試算。

## 本機測試

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests
python scripts/validate_market.py v3/market_snapshot.json
node --test tests/market.test.mjs
npm ci --prefix tests
npm exec --prefix tests -- playwright install chromium
node --test tests/browser.test.mjs
```

校驗器會輸出快照實有的核心數值數量。只有 9 檔雙日 OHLC 和 2 筆 VIX 收盤全部存在時，才會通過 `python scripts/validate_market.py v3/market_snapshot.json --complete`。瀏覽器測試由暫用本機伺服器回傳合成行情，測試資料不會寫入公開快照。可用 `python -m http.server 8000` 本機開啟 `http://localhost:8000/v3/`，個人試算資料與正式網站分開儲存。
