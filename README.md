# 親子館活動追蹤

自動彙整六個區域（板橋、土城、新莊、臺北東區、中正、大安森林公園）的**公共親子館**與**自費親子場館**活動，每天更新三次，在同一頁看到：

- 未來兩週每天有多少場可報名的活動（頂部的日曆貼紙列，點日期即可只看當天）
- 依地點、日期、報名狀態、**孩子年齡（依活動當天計算）**、免費與否、距離、關鍵字篩選的活動排程
- **報名提醒**：各館下一次開放報名的日期與時間（例如臺北市各館 12:30、新北市每月 15 日 12:00）
- 近期休館日、各館地址電話、開放時間、費用、報名規則、臺北市各館月行事曆連結
- **雙北展覽**、**雙北藝術館**兩個分頁：臺北市、新北市與親子相關的展覽與藝術展（展期、場館、館內展區、票價、介紹），可切換縣市、也顯示一般展覽或用關鍵字搜尋

網站是純靜態頁面（`docs/`），資料由 GitHub Actions 定時執行爬蟲產生（`docs/data/*.json`），不需要任何伺服器或付費服務。

## 涵蓋範圍

| 分頁 | 搜尋半徑 | 涵蓋的公共親子館 |
|---|---|---|
| 板橋 | 1.8 公里 | 板橋信義、板橋大觀、土城廣福、板橋社後、土城樂利 |
| 土城 | 2 公里 | 土城樂利、土城廣福、土城和平、土城興城、板橋信義 |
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
| [文化部藝文活動開放資料](https://cloud.culture.tw/) | 親子類展演（篩選各地點 3 公里內）；展覽類與其他類中的雙北展覽 | 開放資料 JSON |
| [臺北市立美術館](https://www.tfam.museum/)、[新北市美術館](https://ntcart.museum/)、[朱銘美術館](https://www.juming.org.tw/) | 當期與預告展覽、展區（兒童藝術教育中心、探索基地、兒童藝術中心） | 官網展覽列表使用的 JSON 或列表頁 |
| [華山1914文創園區](https://www.huashan1914.com/exhibition)、[松山文創園區](https://www.songshanculturalpark.org/exhibition) | 展覽列表、展區、介紹、開放時間 | 展覽列表與展覽頁 |
| [國立中正紀念堂](https://www.cksmh.gov.tw/)、[國立臺灣科學教育館](https://www.ntsec.gov.tw/) | 展覽與特展列表 | 列表頁 |

爬蟲只使用 Python 標準函式庫，對同一主機的請求間隔至少 0.6 秒，每次完整更新約 100 個請求。

### 展覽分頁的收錄方式

- 只收錄臺北市、新北市尚未結束、且 180 天內開展的展覽；只在網路上展出的展覽、與親子無關的快閃店與主題餐廳不列入。
- 依展館分到「雙北展覽」（博物館、文創園區、紀念館、科教館等）或「雙北藝術館」（美術館與藝文空間）。
- **親子相關**為程式自動判斷，網頁上會寫出依據：館方兒童展區（例如北美館兒童藝術教育中心、新北市美術館探索基地）、科教館特展、展名中的「親子」「兒童」「繪本」等字詞、以兒童為主要觀眾的作品或角色（例如幾米、TOMICA），或介紹文字中的親子字詞（票價說明中的「兒童票」不算）。「大人的…」等成人取向的展名一律不算。
- 文化部資料與展館官網重複的展覽以官網為準；文化部把同一檔展覽依檔期拆成多筆時會合併。

## 架構

```
GitHub Actions（每天 06:47、12:47、20:47 台北時間）
  └─ python3 -m scraper
       ├─ scraper/taipei.py     臺北市親子館
       ├─ scraper/newtaipei.py  新北市親子館
       ├─ scraper/hsinyi.py     信誼小太陽親子館
       ├─ scraper/culture.py    文化部親子展演
       ├─ scraper/exhibitions.py 雙北展覽：文化部開放資料與 7 個展館官網、親子判斷、去除重複
       └─ scraper/build.py      合併、去重、排序 → docs/data/events.json、venues.json、exhibitions.json
  └─ 提交 docs/data（保留歷史，也讓排程不會因 60 天無活動被停用）
  └─ 部署 docs/ 到 GitHub Pages
```

任何一個來源（包括每一個展館）暫時失敗時，會保留該來源上次成功的資料並在網頁上標示「上次資料」，不會讓網站變空；所有來源全部失敗時工作流程會失敗，GitHub 會寄信通知。

## 啟用步驟（只需做一次）

1. 把這個分支合併到 `main`（排程只會在預設分支上執行）。
2. 到 GitHub repository 的 **Settings → Pages**，在 **Build and deployment → Source** 選 **GitHub Actions**。
3. 到 **Actions → 更新活動資料並部署網站 → Run workflow** 手動執行一次。完成後網址會顯示在該次執行的 deploy 步驟，通常是 `https://<帳號>.github.io/daycare/`。

之後每天會自動更新與部署，不需再操作。

## 本機執行

```bash
python3 -m scraper                 # 擷取全部來源並寫入 docs/data
python3 -m scraper --sources ntpc  # 只更新某些來源：taipei,ntpc,hsinyi,culture
python3 -m scraper --sources exhibitions  # 只更新展覽（也可指定 ex-culture、ex-tfam、ex-ntcam、ex-juming、ex-huashan、ex-songshan、ex-cksmh、ex-ntsec）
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
- `exhibitions`：展覽分頁。`venues` 是直接讀取官網的展館（`tab` 決定分頁、`kidAreas` 為館內兒童展區、`allKid` 表示全館展覽皆以親子為對象、`aliases` 用來辨認文化部資料中的同一場館）；`culture.categories` 為要讀取的文化部類別；`horizonDays` 為收錄多久之內開展的展覽。

## 注意事項

- 本專案為個人整理工具，與各官方單位無關；活動、名額與報名時間以官方公告為準。
- 名額只在每次更新時擷取，開放報名當下變動很快。
- 臺北市親子館列表只含需線上報名的活動；免報名的館內活動請看各館月行事曆。
- 臺北市親子館與自費場館的座標為估計值，距離為直線距離。
- 展覽的「親子相關」為自動判斷，僅供參考；展期、票價與開放時間以各館官網為準。
- 這個 repository 是公開的，設定檔與網站上的地點都只使用區域名稱與概略座標。若要改成私人 repository，GitHub Pages 需要付費方案。
- 網頁上填寫的孩子生日只存在瀏覽器的 localStorage，不會上傳。
