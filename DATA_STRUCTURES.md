# 專案資料結構

本文整理各功能使用的持久化 JSON 格式，以及程式執行期間使用的主要記憶體結構。以下以 `<guild_id>`、`<user_id>` 等佔位符代表 Discord ID，不代表實際資料。

## 持久化資料

### `data/antispam.json`

最外層以伺服器 ID 字串為 key。防刷頻設定的預設值來自 `cogs/antispam.py`：

```json
{
  "<guild_id>": {
    "enabled": false,
    "mute_role_id": null,
    "repeat": 5,
    "emoji": 5,
    "delete_spam": false,
    "ignored": [],
    "points": {
      "<user_id>": 1
    },
    "mutes": {
      "<user_id>": 1760000000.0
    }
  }
}
```

| 欄位 | 型別 | 用途 |
| --- | --- | --- |
| `enabled` | boolean | 是否啟用防刷頻 |
| `mute_role_id` | integer 或 null | 防刷頻時套用的身分組 ID |
| `repeat` | integer | 重複訊息觸發門檻 |
| `emoji` | integer | 不同表情符號觸發門檻 |
| `delete_spam` | boolean | 是否刪除觸發的刷頻訊息 |
| `ignored` | integer array | 忽略檢查的頻道 ID |
| `points` | object，值為 integer | 使用者累積點數；key 為使用者 ID 字串 |
| `mutes` | object，值為 number | 使用者禁言到期的 Unix timestamp；key 為使用者 ID 字串 |

伺服器設定可能只包含部分欄位；載入設定時會補上缺少的預設值。

### `data/wordfilter.json`

最外層以伺服器 ID 字串為 key：

```json
{
  "<guild_id>": {
    "enabled": false,
    "warning": "⚠️ {mention} 你的訊息包含禁止的字詞，已被刪除。",
    "words": ["字詞"],
    "warnings": {
      "字詞": "這個字詞專用的警告內容"
    }
  }
}
```

| 欄位 | 型別 | 用途 |
| --- | --- | --- |
| `enabled` | boolean | 是否啟用違禁字檢查 |
| `warning` | string | 預設警告模板 |
| `words` | string array | 要比對的字詞 |
| `warnings` | object，值為 string | 字詞對應的個別警告模板 |

警告模板可使用 `{mention}`、`{user}`、`{word}` 等代號；沒有個別模板時使用 `warning`。

### `data/welcome.json`

最外層以伺服器 ID 字串為 key，底下可分別設定加入與離開通知。兩種設定各自包含以下欄位：

```json
{
  "<guild_id>": {
    "welcome": {
      "enabled": false,
      "channel_id": null,
      "message": "歡迎 {mention} 加入 {server}！你是第 {count} 位成員 🎉",
      "image_url": null
    },
    "leave": {
      "enabled": false,
      "channel_id": null,
      "message": "{user} 離開了 {server}，目前剩下 {count} 位成員。",
      "image_url": null
    }
  }
}
```

| 欄位 | 型別 | 用途 |
| --- | --- | --- |
| `enabled` | boolean | 是否啟用該事件通知 |
| `channel_id` | integer 或 null | 通知目的地文字頻道 ID |
| `message` | string | 通知模板，可使用 `{mention}`、`{user}`、`{server}`、`{count}` |
| `image_url` | string 或 null | 可選的通知圖片網址 |

實際檔案可以只出現已設定的種類或欄位；程式取得設定時會補預設值。舊版直接放在伺服器設定下的歡迎欄位，會在讀取設定時搬到 `welcome` 子物件。

### `data/voice_rooms.json`

檔案根目錄包含兩個集合：

```json
{
  "triggers": {
    "<trigger_voice_channel_id>": {
      "category_id": 123456789012345678,
      "format": "{user} 的房間 #{count}"
    }
  },
  "temp_channels": [123456789012345679]
}
```

| 欄位 | 型別 | 用途 |
| --- | --- | --- |
| `triggers` | object | 觸發語音頻道 ID 對應到房間設定 |
| `triggers[*].category_id` | integer | 新語音房要放置的類別 ID |
| `triggers[*].format` | string | 房間名稱格式，可使用 `{user}`、`{count}` |
| `temp_channels` | integer array | Bot 建立的臨時語音頻道 ID |

### `data/todos.json`

最外層以使用者 ID 字串為 key，值為該使用者的待辦陣列：

```json
{
  "<user_id>": [
    {
      "id": "8位十六進位字串",
      "title": "待辦事項",
      "due_at": "2026-12-15T12:30:00+08:00",
      "completed": false,
      "notified": false
    }
  ]
}
```

| 欄位 | 型別 | 用途 |
| --- | --- | --- |
| `id` | string | 待辦識別碼 |
| `title` | string | 待辦內容 |
| `due_at` | ISO 8601 datetime string | 到期時間，建立時使用台灣時區 |
| `completed` | boolean | 是否已完成 |
| `notified` | boolean | 到期提醒是否已成功傳送 |
| `last_attempt` | ISO 8601 datetime string，可選 | 上次傳送失敗的時間，用於延後重試 |

## 執行期間的記憶體結構

以下狀態不會作為 JSON 持久保存，Bot 重啟後會重新建立：

| 功能 | 結構 | 內容 |
| --- | --- | --- |
| 音樂佇列 | `dict[guild_id, list[track]]` | 每首 track 包含 `title`、`link`、`webpage_url`；每個伺服器各自一份 |
| 目前播放歌曲 | `dict[guild_id, track \| None]` | 正在播放的歌曲，欄位為 `title`、`link`、`webpage_url` |
| 音樂播放狀態 | 多個以伺服器 ID 為 key 的 dict | 記住通知文字頻道與播放 token |
| 防刷頻警告 | `dict[(guild_id, user_id), int]` | 當前執行期間累積、尚未達禁言門檻的警告數 |
| 重複訊息偵測 | `dict[(guild_id, user_id), state]` | 訊息內容、計數、單調時鐘時間及相關訊息物件 |
| 表情符號偵測 | `dict[(guild_id, user_id), deque]` | 時間窗內的時間、表情集合與訊息物件 |
| 天氣查詢對照 | 常數 dict | 城市別名、國家代碼與天氣代碼對照，不含使用者查詢歷史 |

音樂音訊本體會下載至系統暫存目錄，交由 FFmpeg 播放後清理；它不是播放佇列中的欄位，也不存入 `data/`。

## ID 與序列化慣例

- JSON 物件的 key 一律是字串，因此伺服器／使用者 ID 作為 key 時以字串表示。
- JSON 物件內的 Discord ID 欄位與陣列元素（例如 `channel_id`、`ignored`、`temp_channels`）以整數保存。
- 對應到使用者 ID 的 `points`、`mutes` 等映射，其 key 是字串。
- JSON 檔案使用 UTF-8，寫入時保留中文並縮排。
- `data/` 是本專案唯一的持久化應用資料目錄；音樂暫存音訊不在其中。
