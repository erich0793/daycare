# 親子館活動追蹤

自動彙整六個區域（板橋、海山、新莊、臺北東區、中正、大安森林公園）的**公共親子館**與**自費親子場館**活動，每天更新三次，在同一頁看到：

- 未來兩週每天有多少場可報名的活動（頂部的日曆貼紙列，點日期即可只看當天）
- 依地點、日期、報名狀態、**孩子年齡（依活動當天計算）**、免費與否、距離、關鍵字篩選的活動排程
- **報名提醒**：各館下一次開放報名的日期與時間（例如臺北市各館 12:30、新北市每月 15 日 12:00）
- 近期休館日、各館地址電話、開放時間、費用、報名規則、臺北市各館月行事曆連結

網站是純靜態頁面（`docs/`），資料由 GitHub Actions 定時執行爬蟲產生（`docs/data/*.json`），不需要任何伺服器或付費服務。

## 涵蓋範圍

| 分頁 | 搜尋半徑 | 涵蓋的公共親子館 |
|---|---|---|
| 板橋 | 1.8 公里 | 板橋信義、板橋大觀、土城廣福、板橋社後、土城樂利 |
| 海山 | 2 公里 | 土城樂利、土城廣福、土城和平、土城興城、板橋信義 |
| 新莊 | 2 公里 | 新莊思賢、新莊昌隆、新莊昌平、三重重新、新莊中港、五股興珍 |
| 東區 | 3 公里 | 大安、中正、信義親子館 |
| 中正 | 3 公里 | 萬華、中正親子館，永和網溪、永和中興親子館 |
| 大安森林公園 | 3 公里 | 中正、大安、信義親子館，永和網溪、永和中興親子館 |

各分頁的中心點為約 1 公里格點的**區域代表點**（大安森林公園為公園中心），不代表任何特定地址。

自費場館（手動維護於 `config/sites.json`）：信誼小太陽親子館、PaPark 爬爬客（土城日月光）、追風奇幻島（板橋遠百）、享樂園 ENJOY in JOY（新莊宏匯）、遊戲愛樂園 YUKIDS（信義 A8）。

## 資料來源

| 來源 | 內容 | 擷取方式 |
|---|---|---|
| [台北育兒網](https://welfare.gov.taipei/Kids/ParentChild/ParentChildActivity) | 臺北市 13 間親子館需報名的活動、剩餘名額、月行事曆圖檔 | 網站本身使用的活動列表與詳情頁 |
| [新北育兒資訊網](https://lovebaby.sw.ntpc.gov.tw/) | 新北市親子館（含座標）、活動、入館時段、休館日 | 網站前端使用的公開 JSON API |
| [信誼好好生活廣場](https://store.kimy.com.tw/Familysquare/course/list) | 信誼小太陽親子館課程與場次、剩餘名額 | 課程列表與課程頁 |
| [文化部藝文活動開放資料](https://cloud.culture.tw/) | 親子類展演（篩選各地點 3 公里內） | 開放資料 JSON |

爬蟲只使用 Python 標準函式庫，對同一主機的請求間隔至少 0.6 秒，每次完整更新約 70 個請求。

## 架構

```
GitHub Actions（每天 06:47、12:47、20:47 台北時間）
  └─ python3 -m scraper
       ├─ scraper/taipei.py     臺北市親子館
       ├─ scraper/newtaipei.py  新北市親子館
       ├─ scraper/hsinyi.py     信誼小太陽親子館
       ├─ scraper/culture.py    文化部親子展演
       └─ scraper/build.py      合併、去重、排序 → docs/data/events.json、venues.json
  └─ 提交 docs/data（保留歷史，也讓排程不會因 60 天無活動被停用）
  └─ 部署 docs/ 到 GitHub Pages
```

任何一個來源暫時失敗時，會保留該來源上次成功的資料並在網頁上標示「上次資料」，不會讓網站變空；四個來源全部失敗時工作流程會失敗，GitHub 會寄信通知。

## 啟用步驟（只需做一次）

1. 把這個分支合併到 `main`（排程只會在預設分支上執行）。
2. 到 GitHub repository 的 **Settings → Pages**，在 **Build and deployment → Source** 選 **GitHub Actions**。
3. 到 **Actions → 更新活動資料並部署網站 → Run workflow** 手動執行一次。完成後網址會顯示在該次執行的 deploy 步驟，通常是 `https://<帳號>.github.io/daycare/`。

之後每天會自動更新與部署，不需再操作。

## 本機執行

```bash
python3 -m scraper                 # 擷取全部來源並寫入 docs/data
python3 -m scraper --sources ntpc  # 只更新某些來源：taipei,ntpc,hsinyi,culture
python3 -m scraper --dry-run       # 只抓取與統計，不寫檔
python3 -m http.server -d docs 8000  # 在 http://localhost:8000 預覽網站
python3 -m unittest discover -s tests -t .  # 離線測試（使用 tests/fixtures 的真實頁面片段）
```

## 修改地點或場館

全部設定都在 `config/sites.json`：

- `locations`：網頁上的地點分頁（名稱、概略座標、`radiusKm` 搜尋半徑）。新增一個地點後，下次更新就會自動找出半徑內的新北市親子館、臺北市親子館與文化部展演。座標建議只取到小數點後兩位（約 1 公里），避免透露確切位置。
- `taipei.venues`：臺北市 13 間親子館的 `pfid`、地址、電話、座標（估計值）與每月報名日 `regDays`。
- `paidVenues`：自費場館的資訊，`locations` 決定顯示在哪些地點底下，`checked` 為最後查核日期。
- `horizonDays`／`spaceHorizonDays`：活動與新北入館時段要收錄多少天。

## 注意事項

- 本專案為個人整理工具，與各官方單位無關；活動、名額與報名時間以官方公告為準。
- 名額只在每次更新時擷取，開放報名當下變動很快。
- 臺北市親子館列表只含需線上報名的活動；免報名的館內活動請看各館月行事曆。
- 臺北市親子館與自費場館的座標為估計值，距離為直線距離。
- 這個 repository 是公開的，設定檔與網站上的地點都只使用區域名稱與概略座標。若要改成私人 repository，GitHub Pages 需要付費方案。
- 網頁上填寫的孩子生日只存在瀏覽器的 localStorage，不會上傳。
