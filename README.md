# 店家素材自動收集器

自動把店家 Email 寄來的餐點圖片，分店家整理進 Google Drive。

同事不用再一封一封開信、一張一張另存新檔、一個一個資料夾建——排程每小時自己跑完。

---

## 需求起因

公司在幫店家做線上點餐頁面，製作前需要店家提供一整包素材，通常是這六類：

1. 所有餐點照片（務必備註每樣餐點名稱）
2. 封面照片（需要橫式長方形）
3. 公告給消費者的注意事項
4. 最新菜單圖檔（會依菜單製作初稿）
5. 客製化選項（要不要辣、塑膠袋選項等）
6. logo 圖（沒有照片的餐點會放 logo 不留白）

店家都是直接 Email 寄附件過來。同事原本的流程是：開信 → 一張張下載 → 到 Drive 開一個店家資料夾 → 把圖拖進去。店家一多就非常吃時間，而且容易漏信、重複下載、資料夾名稱打錯。

這支程式就是把這段人工流程整個自動化，裝在同事電腦上背景跑。

---

## 它會做什麼

1. 用 Gmail API 找出**還沒處理過、帶附件**的店家來信
2. 取**寄件者顯示名稱**當店家名稱（例：`喜財快餐便當店 <xicai@example.com>` → `喜財快餐便當店`）
3. 在 Drive 指定資料夾底下，找不到該店家資料夾就建一個
4. 把附件（圖片、菜單 PDF 等）全部上傳進去
5. 幫信件貼上 `素材已處理` 標籤，下次不會重複抓

附帶處理掉的雜訊：

| 狀況 | 處理方式 |
|------|----------|
| 簽名檔裡的內嵌小圖 | 自動略過（看 Content-ID / inline） |
| 20KB 以下的裝飾圖 | 自動略過（門檻可調） |
| 非素材檔（.docx、.xlsx…） | 只收白名單副檔名 |
| 同一店家寄好幾封 | 共用同一個資料夾 |
| 檔名重複 | 已存在就跳過；內容不同會變成 `xxx_2.jpg` |
| 店名含 `/ : * ? " < > \|` | 自動換成空白，避免 Drive 建不出資料夾 |
| 店家用個人 Gmail 寄（顯示人名） | 用 `store_name_overrides` 對照表指定正確店名 |

---

## 安裝（同事電腦，只做一次）

### 1. 裝 Python

到 [python.org](https://www.python.org/downloads/) 下載 3.10 以上版本，安裝時**務必勾選 `Add python.exe to PATH`**。

### 2. 放檔案並裝套件

把整個資料夾放到同事電腦（建議 `C:\store-asset-collector`），開 PowerShell：

```powershell
cd C:\store-asset-collector
pip install -r requirements.txt
```

### 3. 準備 Google 憑證

到 [Google Cloud Console](https://console.cloud.google.com/)：

1. 建立專案 → 「API 和服務」→「已啟用的 API」→ 啟用 **Gmail API** 與 **Google Drive API**
2. 「OAuth 同意畫面」→ 設定使用者類型（**見下方警告，這步做錯排程會每 7 天壞一次**）
3. 「憑證」→「建立憑證」→「OAuth 用戶端 ID」→ 應用程式類型選 **桌面應用程式**
4. 下載 JSON，改名成 `credentials.json`，放進本資料夾

> 這支程式需要 Gmail 的 `gmail.modify`（讀信＋貼標籤）與 Drive 的 `drive`（在既有資料夾底下建子資料夾、上傳檔案）權限。

#### ⚠️ 「測試」狀態的 App，授權只有 7 天

Google 的規則：OAuth 同意畫面如果停在**「測試」發布狀態**，拿到的 refresh token **7 天後就會失效**。排程會在一週後默默停掉，log 出現「尚未授權或授權已失效」，然後每週都要重新授權一次——這是最容易踩到的坑。

依信箱類型二選一：

| 信箱類型 | 做法 |
|----------|------|
| **公司 Google Workspace 帳號** | 使用者類型選 **「內部」**。不受 7 天限制，也不會跳未驗證警告，最乾淨 |
| **一般 @example.com 帳號** | 使用者類型選「外部」，然後**一定要按「發布應用程式」把狀態改成「正式版」**。未經 Google 驗證也可以正式發布（上限 100 位使用者，夠用），代價只是授權時會出現一次「Google 尚未驗證這個應用程式」的警告畫面 |

外部＋正式版時，`python main.py --auth` 的授權畫面會顯示紅色警告，這是正常的（因為這支程式沒送 Google 審核）。點 **「進階」→「繼續前往（不安全）」** 即可完成授權。

停在「測試」狀態不是不能用，只是每 7 天要重跑一次 `python main.py --auth`。除非你只想短期試用，否則建議直接發布正式版。

### 4. 設定 config.json

把 `config.example.json` 複製成 `config.json`，填入 Drive 上層資料夾 ID。

資料夾 ID 就是在瀏覽器打開該 Drive 資料夾時，網址最後那一段：

```
https://drive.google.com/drive/folders/YOUR_GOOGLE_ID
                                       └──────── 這段就是 ID ────────┘
```

### 5. 授權（會開瀏覽器）

```powershell
python main.py --auth
```

用**同事的 Google 帳號**登入並同意授權，成功後會產生 `token.json`。之後排程就能無人值守跑，不會再跳出視窗。

### 6. 先試跑，確認抓到的信是對的

```powershell
python main.py --dry-run
```

這個模式只會列出「打算把哪些檔案放進哪個店家資料夾」，不會真的下載或上傳。確認沒問題再往下。

### 7. 掛上排程

在本資料夾開 PowerShell：

```powershell
powershell -ExecutionPolicy Bypass -File setup_schedule.ps1
```

會建立名為「店家素材自動收集」的工作，**每小時**自動執行一次，用 `pythonw.exe` 背景跑，不會跳黑視窗。

---

## 設定檔說明

| 欄位 | 說明 |
|------|------|
| `gmail_query` | Gmail 搜尋語法，決定要撈哪些信。預設 `has:attachment newer_than:60d` |
| `sender_whitelist` | 店家信箱清單。**填了就只處理清單內的寄件者**，留空 `[]` 則不限制 |
| `processed_label` | 處理完貼上的標籤名，預設 `素材已處理` |
| `drive_parent_folder_id` | Drive 上層資料夾 ID，店家資料夾會建在它底下 |
| `allowed_extensions` | 只收這些副檔名的附件 |
| `min_attachment_bytes` | 小於這個大小的附件視為裝飾圖略過，預設 20480（20KB） |
| `skip_inline_images` | 是否略過信件內嵌圖（簽名檔），預設 `true` |
| `max_messages_per_run` | 單次最多處理幾封，預設 50 |
| `store_name_overrides` | 信箱 → 店名對照表，用在顯示名稱不是店名的情況 |

### 建議：用白名單比較保險

如果不想讓程式碰到店家以外的信，把店家信箱列進 `sender_whitelist`：

```json
"sender_whitelist": ["xicai@example.com", "wang.beef@example.com"]
```

或者請同事在 Gmail 建一個 `店家素材` 標籤（可設過濾器自動貼），然後把 `gmail_query` 改成：

```json
"gmail_query": "label:店家素材 has:attachment"
```

---

## 日常操作

| 情境 | 做法 |
|------|------|
| 想看跑得怎樣 | 看 `logs\YYYY-MM.log`，每次執行都有紀錄 |
| 想馬上收一次 | 雙擊 `run.bat`，或工作排程器裡按「執行」 |
| 某封信想重收 | 在 Gmail 把該信的 `素材已處理` 標籤移除，下次排程會再收一次 |
| 新增店家 | 不用改設定，寄件者名稱會自動變成新資料夾（除非有開白名單） |
| 暫停自動化 | 工作排程器 → 找到「店家素材自動收集」→ 停用 |

---

## 疑難排解

**排程沒跑 / logs 沒更新**
工作排程器裡看該工作的「上次執行結果」。常見是 Python 不在 PATH，重跑一次 `setup_schedule.ps1`。

**出現「尚未授權或授權已失效」**
先看**距離上次授權是不是剛好一週左右**——是的話幾乎可以確定是 OAuth 同意畫面還停在「測試」狀態（見上方警告），去 GCP 把它發布成正式版，或 Workspace 帳號改用「內部」，否則每週都會再壞一次。
其他可能：長期沒跑、帳號改過密碼、在 Google 帳號的「安全性 → 第三方應用程式存取權」把權限移除了。
排除原因後重跑 `python main.py --auth`。

**店家資料夾名稱怪怪的**
表示該店家寄件者顯示名稱設的是人名或信箱。把對應關係加進 `store_name_overrides` 即可，已經建錯的資料夾在 Drive 手動改名或合併。

**附件沒收到**
先跑 `python main.py --dry-run` 看程式有沒有看到那封信。沒看到 → 檢查 `gmail_query` 和白名單；看到但附件沒列出 → 可能是副檔名不在 `allowed_extensions`，或檔案小於 `min_attachment_bytes`。

---

## 檔案結構

```
store-asset-collector/
├── main.py                 主程式
├── config.example.json     設定檔範本（複製成 config.json 使用）
├── requirements.txt        Python 套件
├── run.bat                 手動執行用
├── setup_schedule.ps1      註冊 Windows 排程
├── test_logic.py           離線測試：店名解析、附件過濾
├── test_flow.py            離線測試：完整流程（假 API）
└── logs/                   執行紀錄（每月一個檔）
```

`credentials.json`、`token.json`、`config.json` 含有憑證與環境設定，已列入 `.gitignore`，不進版控。
