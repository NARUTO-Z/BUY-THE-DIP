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

兩個獨立來源的雙日 OHLC 逐項一致才標記「交叉驗證」。單一可用來源標記「候選」。完整 ATH 基準還要求起始日期與標的可驗證的歷史起點一致、交易日覆蓋完整、價格口徑一致、兩個來源的歷史收盤相符。早於現有日曆覆蓋的指數歷史會標記為參考。TWSE 的台股高點是指定觀測區間的參考值。只有基準已驗證、行情未過期且達標時，才顯示正式達標。候選、參考或過期行情仍可用手動假設方式進行試算。

## 台股觀測高點

更新器可用 `--market tw --backfill-tw` 重建較長的 TWSE 觀測區間。TAIEX 從 2024 年起逐月查詢每日正式收盤，0050 從 2025-06-18 恢復交易日起查詢每日交易原價。兩者都保留已驗證的最新雙日 OHLC。近期月份出錯時保留前次快照，舊月份出錯時繼續回補其他月份，並在快照及畫面註明區間可能缺日。後續更新沿用同口徑既有觀測高點，避免舊月份暫時失效導致高點被短期間資料洗掉。若官方更正既有高點，需重取其原觀測區間才會調降。重建命令如下。

```sh
python scripts/update_market.py --market tw --backfill-tw
```

TAIEX 的較早歷史仍未稽核完整，TWSE Fact Book 年度摘要也無法取代完整日收盤序列。0050 跨分割的上市以來最高收盤需要更早的正式日線及公司行動證據，現有月資料端點亦有歷史下限。兩個標的均顯示「已觀測最高收盤（參考）」與觀測起點，正式 ATH 與正式達標仍須完整驗證。若偵測到疑似新的分割，更新會保留舊快照待人工核對。[TWSE Fact Book](https://www.twse.com.tw/en/about/company/factbooks.html)

## 零月費來源調查

本次未確認任何零月費方案同時涵蓋目標標的、提供完整正常時段日線、允許 GitHub Actions 自動擷取，並授權在 GitHub Pages 與公開 Git 歷史刊登原始行情。公開網站觀覽、免費 API 額度及圖表嵌入各有不同使用條件。以下以供應商文件為準，未取得的帳戶方案與歷史深度不視為已實測。

| 來源 | 覆蓋、歷史及更新穩定性 | 公開展示與發布 |
| --- | --- | --- |
| Google Finance | 可逐檔查看本案的四指數、三 ETF 及 VIX。網頁供人工查詢，沒有為本案確認可用的正式行情 API 或完整日線交付。 | 條款要求事先同意以複製或重發。v3 提供外部查詢連結。[資料與條款](https://www.google.com/intl/en/googlefinance/disclaimer/) |
| Yahoo Finance | 廣泛支援指數及 ETF 歷史查詢。網頁與非正式 Chart 介面無本案可依賴的 API 合約，價格跨分割的口徑仍須核驗。 | 自動收集需事先明確許可，第三方行情另有使用限制。[服務條款](https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html) · [Yahoo 行情來源](https://help.yahoo.com/kb/SLN2310.html) |
| Stock Analysis | 可人工查閱股票、ETF 與部分指數歷史，官方明示沒有程式化行情 API。 | 網頁供人工查看，目前無涵蓋本案發布需求的公開資料授權方案。[API 說明](https://stockanalysis.com/help/faq/api-access/) |
| Alpha Vantage | 正式 API 可查美股及 ETF 日線。免費日線 compact 只有近 100 筆，full 是進階方案。四指數和 VIX 的完整 OHLC 覆蓋未證實。 | 標準授權為個人非商業使用，公開重發需另取得書面權利。[API 文件](https://www.alphavantage.co/documentation/) · [條款](https://www.alphavantage.co/terms_of_service/) |
| Twelve Data | 正式 API 支援美股 ETF、指數與 EOD。個人 Basic 為零月費，標示每分鐘 8、每日 800 credits。精確指數符號、交易所日線、企業行動、歷史深度及限額取決於方案和授權。 | 個人免費方案面向個人或內部。網站外部顯示及快照分發需對應商務方案、重發附加授權或書面協議。[個人方案](https://twelvedata.com/pricing) · [EOD 條款](https://support.twelvedata.com/en/articles/12682324-end-of-day-eod-pricing-market-data) |
| Finnhub | 提供正式股票、ETF 與指數 API；歷史 candle、完整 EOD 覆蓋以及額度需依授權方案確認。 | 對外重發權列於需詢價的企業方案，免費額度未提供本案發布權。[文件](https://finnhub.io/docs/api) · [企業授權方案](https://api.finnhub.io/pricing-startups-and-enterprise) |
| Cboe 官方與 FRED | Cboe 歷史 CSV 可供核對 VIX，核對時排除非一般交易日。FRED VIX 或股價指數序列多為收盤值，無法供應八項雙日 OHLC。 | Cboe 官方歷史檔依網站條款須有重發權；FRED 轉載保留原資料權利。[Cboe 歷史](https://www.cboe.com/tradable-products/vix/vix-historical-data) · [Cboe 條款](https://www.cboe.com/terms/) · [FRED VIX](https://fred.stlouisfed.org/series/VIXCLS/) |
| Massive | 正式價格與指數 API 對 ETF 與指數有互補性。需依方案確認四指數、VIX 與上市以來完整日線。 | 個人方案不含重發，對外展示及 Git 快照需適用的商務授權。[發布權說明](https://massive.com/knowledge-base/article/how-can-i-redistribute-massives-market-data) |
| TradingView 嵌入元件 | 免費元件可在供應商允許的市場顯示行情，歷史與延遲視行情權利而定。 | 嵌入僅供顯示，元件無可供快照、ATH 或交叉核對的資料匯出介面。[元件資料說明](https://en.tradingview.com/widget-docs/faq/data/) |

授權可按標的組合。例如，Cboe 可單獨負責 VIX，ETF 可從具交易所發布權的 EOD 供應商取得，指數則核對指數所有人授權的覆蓋與可重發範圍。採用供應商自有的 EOD API 或託管下載端點可省去自行架設 CSV；在選定及確認授權前，保留現有可選的 HTTPS CSV 接口與缺值狀態。公開快照會進入 Git 歷史，供應商需明確允許此種保存與再分發。付費方案與授權尚未購買。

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
