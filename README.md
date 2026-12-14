# 期末救星 Discord Bot

期末救星是一個以 Python 與 discord.py 製作的 Discord 多功能機器人，提供語音房管理、音樂播放、防刷頻、違禁字、歡迎訊息、天氣查詢與個人待辦提醒。

## 功能

| 功能 | 說明 | 指令 |
| --- | --- | --- |
| 個人待辦 | 新增、查看、完成或刪除待辦，並於指定時間透過私訊提醒 | `/daily remind`、`/daily list`、`/daily done`、`/daily delete` |
| 天氣查詢 | 查詢指定國家與城市的即時氣溫、濕度、風速及降雨機率 | `/weather` |
| 音樂播放 | 支援語音頻道播放、暫停、下一首、播放清單與斷線 | `/connect`、`/play`、`/pause`、`/next`、`/add`、`/musiclist`、`/delmusic`、`/disconnect` |
| 動態語音房 | 設定觸發語音房；成員進入後會自動建立個人語音房並於清空後刪除 | `/createchatroom`、`/removechatroom` |
| 防刷頻 | 偵測重複訊息與大量表情符號，支援忽略頻道、解除禁言與設定警告身分組 | `/antispam`、`/antispam_ignore`、`/antispam_unignore`、`/antispam_unmute` |
| 違禁字 | 設定違禁字、警告內容及開關，並支援新增、編輯、移除與列表檢視 | `/wordfilter`、`/wordfilter_add`、`/wordfilter_remove`、`/wordfilter_edit`、`/wordfilter_list` |
| 歡迎與離開訊息 | 設定成員加入或離開伺服器時的通知頻道、文字與圖片預覽 | `/welcome`、`/leave`、`/welcome_preview`、`/leave_preview` |
| 伺服器工具 | 顯示伺服器資訊、查看成員身分組，或批量清除訊息 | `/serverinformation`、`/rolecheck`、`/purge` |

## 新增待辦提醒

使用 `/daily remind` 後，先在跳出的視窗輸入提醒事項並提交，再透過下拉式選單設定日期與時間：

1. 選擇年、月、日。
2. 按「選擇時、分」，再選擇小時與分鐘。分鐘選項分頁顯示，可使用上一頁／下一頁瀏覽。
3. 確認摘要中的提醒事項和時間後，按「建立提醒」。

設定面板每分鐘會自動更新；提醒時間採台灣時間，且必須晚於目前時間。提醒會透過私訊傳送，請確認允許機器人傳送私人訊息。

## 安裝與執行

### 環境需求

- Python 3.12（專案設定為 3.12）
- Discord 應用程式與機器人 Token
- 網路連線
- 音樂播放環境需支援 ffmpeg 與 Opus

### 安裝依賴

```powershell
uv sync
```

### 依賴套件樹

以下為 `uv tree` 的輸出：

```text
Resolved 29 packages in 1ms
au-code v0.1.0
├── davey v0.1.7
├── discord-py[voice] v2.7.1
│   ├── aiohttp v3.14.5
│   │   ├── aiohappyeyeballs v2.7.1
│   │   ├── aiosignal v1.4.0
│   │   │   ├── frozenlist v1.8.0
│   │   │   └── typing-extensions v4.16.0
│   │   ├── attrs v26.1.0
│   │   ├── frozenlist v1.8.0
│   │   ├── multidict v7.2.1
│   │   ├── propcache v0.5.4
│   │   ├── typing-extensions v4.16.0
│   │   └── yarl v1.25.1
│   │       ├── idna v3.20
│   │       ├── multidict v7.2.1
│   │       └── propcache v0.5.4
│   ├── davey v0.1.7 (extra: voice)
│   └── pynacl v1.5.0 (extra: voice)
│       └── cffi v2.1.1
│           └── pycparser v3.12
├── python-dotenv v1.2.4
└── yt-dlp[default] v2026.12.6
    ├── brotli v1.2.1 (extra: default)
    ├── certifi v2026.11.20 (extra: default)
    ├── mutagen v1.48.1 (extra: default)
    ├── pycryptodomex v3.24.2 (extra: default)
    ├── requests v2.34.2 (extra: default)
    │   ├── certifi v2026.11.20
    │   ├── charset-normalizer v3.5.3
    │   ├── idna v3.20
    │   └── urllib3 v2.8.0
    ├── urllib3 v2.8.0 (extra: default)
    ├── websockets v17.4 (extra: default)
    └── yt-dlp-ejs v0.9.0 (extra: default)
```

### 設定環境變數

在專案根目錄建立 `.env`：

```env
DISCORD_TOKEN=你的_Discord_Bot_Token
```

請勿將 `.env` 或 Bot Token 提交到 Git。

### 啟動機器人

```powershell
uv run python main.py
```

啟動後應會在終端顯示同步完成的斜線指令數量，以及登入的伺服器數量。

## Discord Developer Portal 設定

在 Bot 頁面啟用：

- **Server Members Intent**
- **Message Content Intent**

建議授予機器人以下權限：

- 查看頻道與傳送訊息
- 讀取訊息歷史
- 管理訊息
- 管理頻道與身分組（動態語音房、歡迎設定、違禁字與防刷頻）
- 禁言成員
- 加入語音頻道並說話

產生邀請連結時，請至少包含 `bot` 與 `applications.commands` 範圍。

## 資料儲存

執行資料會儲存在 `data/`：

```text
data/
├── antispam.json
├── todos.json
├── voice_rooms.json
├── welcome.json
└── wordfilter.json
```

不同伺服器或使用者的設定會依其 Discord ID 儲存。部署時應保留並備份這些 JSON 檔案。

## 資料處理流程

參閱[專案資料處理流程](./DATA_FLOW.md)與[專案資料結構](./DATA_STRUCTURES.md)，分別了解資料如何流動，以及持久化 JSON 和執行期間記憶體結構。

## 專案結構

```text
AU-Code/
├── cogs/
│   ├── antispam.py
│   ├── createchatroom.py
│   ├── daily_remind.py
│   ├── music.py
│   ├── weather.py
│   ├── welcome.py
│   └── wordfilter.py
├── data/
├── src/au_code/
├── main.py
├── pyproject.toml
└── README.md
```

## 邀請機器人

https://discord.com/oauth2/authorize?client_id=1574677703762649098
