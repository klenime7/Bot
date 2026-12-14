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

## 待辦提醒格式

在 `/daily remind` 的提醒時間欄位可輸入：

```text
2026
2026-12
2026-12-08
2026-12-08 18
2026-12-08 18:30
2026-12-08 18:30:00
```

缺少的日期部分會補為 `1`，時間部分會補為 `00`，例如 `2026-12` 會轉換為 `2026-12-01 00:00:00`。

提醒會透過私訊傳送；請確認該使用者允許機器人傳送私人訊息。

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
