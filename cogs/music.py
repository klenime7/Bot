"""
音樂播放功能

指令：
    /connect    加入指定語音房
    /play       播放音樂（不填連結時：暫停中會繼續播放，否則播放清單第 0 首）
    /pause      暫停播放音樂
    /next       播放下一首音樂
    /add        加入音樂到播放清單中
    /musiclist  顯示目前的播放清單（編號從 0 開始：0, 1, 2, ...）
    /delmusic   從播放清單刪除指定編號的音樂（使用 0, 1, 2, ...）
    /disconnect 離開語音房
"""

import asyncio
import logging
import tempfile
import time
import urllib.parse
import uuid
from pathlib import Path

import discord
import yt_dlp
from discord import app_commands
from discord.ext import commands

logger = logging.getLogger(__name__)

# 暫存音訊資料夾（位於系統暫存目錄下）
TEMP_DIR = Path(tempfile.gettempdir()) / "discord_music_cache"

YDL_BASE_OPTIONS = {
    "noplaylist": True,
    "quiet": True,
    "noprogress": True,
    "js_runtimes": {"node": {}},
}

# FFmpeg 只讀本機暫存檔，完全不連網，不需要 -reconnect 或 HTTP headers
FFMPEG_OPTIONS = {
    "options": "-vn",
}


def _safe_unlink(filepath: Path) -> bool:
    """安全刪除暫存檔；在 Windows 上若檔案剛被 FFmpeg 釋放會有短暫鎖定，重試幾次即可"""
    for attempt in range(5):
        try:
            filepath.unlink(missing_ok=True)
            return True
        except PermissionError:
            if attempt < 4:
                time.sleep(0.1)
        except OSError as exc:
            logger.warning("Failed to delete temp audio %s: %s", filepath, exc)
            return False
    logger.warning("Temp audio still locked after retries: %s", filepath)
    return False


class TempFileAudio(discord.FFmpegPCMAudio):
    """播放本機暫存音訊檔，等 FFmpeg 結束後自動刪除暫存檔"""

    def __init__(self, filepath: Path | str, **kwargs) -> None:
        self.filepath = Path(filepath)
        self._deleted = False
        super().__init__(str(self.filepath), **kwargs)

    def cleanup(self) -> None:
        # 先讓父類別終止 FFmpeg 行程並等待釋放檔案控制代碼，再刪除暫存檔
        super().cleanup()
        if not self._deleted:
            if _safe_unlink(self.filepath):
                self._deleted = True


def _reject_live(info: dict, *, incomplete: bool = False) -> str | None:
    if info.get("is_live"):
        return "不支援播放進行中的直播"
    return None


def _pick_valid_entry(info: dict | None) -> dict | None:
    """從 yt-dlp 搜尋結果中挑出第一筆有效的影片（排除空結果與 /browse/ 藝人頁）"""
    if not info:
        return None
    entries = info.get("entries")
    if entries is None:
        return info

    for entry in entries:
        if not entry:
            continue
        entry_url = entry.get("url") or ""
        entry_id = str(entry.get("id") or "")
        if "/browse/" in entry_url:
            continue
        if "watch?v=" in entry_url or len(entry_id) == 11:
            return entry
    return None


def resolve_track(query: str) -> dict[str, str]:
    """解析網址或關鍵字，只取歌名與網頁連結（不下載檔案，給 /add 與搜尋共用）"""
    query = query.strip()
    if not query:
        raise ValueError("請輸入音樂網址或歌名")

    if query.startswith(("http://", "https://")):
        opts = {
            **YDL_BASE_OPTIONS,
            "extract_flat": "in_playlist",
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(query, download=False)

        entry = _pick_valid_entry(info)
        if not entry:
            raise ValueError("找不到符合的影片")
        if entry.get("is_live"):
            raise ValueError("不支援播放進行中的直播")

        entry_id = str(entry.get("id") or "")
        webpage_url = (
            entry.get("webpage_url")
            or (f"https://www.youtube.com/watch?v={entry_id}" if len(entry_id) == 11 else None)
            or entry.get("url")
            or query
        )
        return {
            "title": entry.get("title") or "未知曲目",
            "webpage_url": webpage_url,
        }

    # 關鍵字搜尋：YouTube 一般搜尋有時對部分關鍵字（例如「偷偷愛」）會回傳空清單，
    # 找不到時自動改用 YouTube Music 搜尋（#songs / #videos）作為備援
    encoded = urllib.parse.quote(query)
    candidates = (
        f"ytsearch1:{query}",
        f"https://music.youtube.com/search?q={encoded}#songs",
        f"https://music.youtube.com/search?q={encoded}#videos",
    )
    search_opts = {
        **YDL_BASE_OPTIONS,
        "extract_flat": "in_playlist",
        "playlistend": 5,
    }
    with yt_dlp.YoutubeDL(search_opts) as ydl:
        for target in candidates:
            try:
                info = ydl.extract_info(target, download=False)
            except Exception as exc:
                logger.debug("Search candidate %s failed: %s", target, exc)
                continue

            entry = _pick_valid_entry(info)
            if entry:
                entry_id = str(entry.get("id") or "")
                webpage_url = (
                    f"https://www.youtube.com/watch?v={entry_id}"
                    if len(entry_id) == 11
                    else entry.get("webpage_url") or entry.get("url")
                )
                if webpage_url:
                    return {
                        "title": entry.get("title") or "未知曲目",
                        "webpage_url": webpage_url,
                    }

    raise ValueError(f"找不到符合「{query}」的音樂")


def download_audio(query: str) -> dict:
    """由 yt-dlp 將純音訊下載到系統暫存資料夾，回傳本機檔案路徑與歌曲資訊"""
    query = query.strip()
    if not query:
        raise ValueError("請輸入音樂網址或歌名")

    target_url = query
    if not query.startswith(("http://", "https://")):
        resolved = resolve_track(query)
        target_url = resolved["webpage_url"]

    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    unique_prefix = uuid.uuid4().hex
    dl_opts = {
        **YDL_BASE_OPTIONS,
        "format": "bestaudio/best",
        "outtmpl": str(TEMP_DIR / f"{unique_prefix}_%(id)s.%(ext)s"),
        "overwrites": True,
        "match_filter": _reject_live,
    }

    with yt_dlp.YoutubeDL(dl_opts) as ydl:
        info = ydl.extract_info(target_url, download=True)
        if not info:
            raise ValueError("無法取得音樂資訊")

        if "entries" in info:
            entries = [e for e in (info.get("entries") or []) if e]
            if not entries:
                raise ValueError("找不到符合的影片")
            info = entries[0]

        if info.get("is_live"):
            raise ValueError("不支援播放進行中的直播")

        requested = info.get("requested_downloads") or []
        if requested and requested[0].get("filepath"):
            filepath = Path(requested[0]["filepath"])
        else:
            filepath = Path(ydl.prepare_filename(info))

    if not filepath.exists():
        raise ValueError("音訊下載失敗，找不到暫存檔案")

    return {
        "filepath": filepath,
        "title": info.get("title") or "未知曲目",
        "webpage_url": info.get("webpage_url") or target_url,
    }


def _cleanup_stale_temp_files() -> None:
    """啟動時清掉上次異常中斷可能殘留的暫存音訊檔"""
    if not TEMP_DIR.exists():
        return
    for item in TEMP_DIR.iterdir():
        if item.is_file():
            try:
                item.unlink(missing_ok=True)
            except OSError:
                pass


class Music(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        _cleanup_stale_temp_files()
        # 每個伺服器各自的播放清單（Python list，索引就是 0, 1, 2, ...）
        self.queues: dict[int, list[dict[str, str]]] = {}
        # 每個伺服器目前正在播放的歌曲
        self.current: dict[int, dict[str, str] | None] = {}
        # 記住文字頻道，自動播下一首時可在這裡發通知
        self.text_channels: dict[int, discord.abc.Messageable] = {}
        # 每次主動切歌或離開時遞增，避免舊歌的 after 回呼誤觸自動播下一首
        self._play_tokens: dict[int, int] = {}

    def get_queue(self, guild_id: int) -> list[dict[str, str]]:
        return self.queues.setdefault(guild_id, [])

    def _bump_token(self, guild_id: int) -> int:
        token = self._play_tokens.get(guild_id, 0) + 1
        self._play_tokens[guild_id] = token
        return token

    def _check_channel_permissions(
        self,
        guild: discord.Guild,
        channel: discord.VoiceChannel,
        *,
        need_connect: bool = True,
    ) -> str | None:
        bot_member = guild.me
        if bot_member is None:
            return "無法取得 Bot 的伺服器成員資料。"

        permissions = channel.permissions_for(bot_member)
        missing = []
        if need_connect and not permissions.connect:
            missing.append("連線")
        if not permissions.speak:
            missing.append("發言")
        if missing:
            return f"Bot 在 {channel.mention} 缺少「{'」和「'.join(missing)}」權限。"
        return None

    def _resolve_voice_target(
        self, interaction: discord.Interaction
    ) -> tuple[discord.VoiceChannel | None, str | None]:
        """決定要播放的語音頻道並檢查權限；Bot 已連線則沿用原頻道，否則加入使用者所在頻道"""
        guild = interaction.guild
        vc = guild.voice_client
        if vc is not None and vc.is_connected():
            err = self._check_channel_permissions(guild, vc.channel, need_connect=False)
            return (None, err) if err else (vc.channel, None)

        if (
            not isinstance(interaction.user, discord.Member)
            or interaction.user.voice is None
            or interaction.user.voice.channel is None
        ):
            return None, "請先加入語音頻道，或先使用 `/connect` 讓 Bot 加入語音房！"

        channel = interaction.user.voice.channel
        err = self._check_channel_permissions(guild, channel, need_connect=True)
        return (None, err) if err else (channel, None)

    async def _send_notice(self, guild_id: int, message: str) -> None:
        channel = self.text_channels.get(guild_id)
        if channel is None:
            return
        try:
            await channel.send(message)
        except discord.HTTPException:
            logger.warning("Failed to send music notice in guild %s", guild_id)

    def _start_audio(
        self,
        guild: discord.Guild,
        vc: discord.VoiceClient,
        audio: dict,
        display_link: str,
        token: int,
    ) -> None:
        source = TempFileAudio(audio["filepath"], options=FFMPEG_OPTIONS["options"])
        try:
            self.current[guild.id] = {
                "title": audio["title"],
                "link": display_link,
                "webpage_url": audio["webpage_url"],
            }

            if vc.is_playing() or vc.is_paused():
                vc.stop()

            loop = asyncio.get_running_loop()

            def after_playback(error: Exception | None):
                if error is not None:
                    logger.error("Music playback failed: %s", error)
                loop.call_soon_threadsafe(
                    lambda: asyncio.create_task(self._on_track_end(guild, token, error))
                )

            vc.play(source, after=after_playback)
        except Exception:
            source.cleanup()
            raise

    async def _on_track_end(
        self, guild: discord.Guild, expected_token: int, error: Exception | None
    ) -> None:
        if error is not None:
            await self._send_notice(guild.id, f"播放時發生錯誤：{error}")

        # 若 token 已變更，表示是被 /play、/next、/disconnect 主動中斷，不自動播下一首
        if self._play_tokens.get(guild.id) != expected_token:
            return

        self.current[guild.id] = None
        vc = guild.voice_client
        if vc is None or not vc.is_connected():
            return

        queue = self.get_queue(guild.id)
        while queue:
            track = queue.pop(0)
            new_token = self._bump_token(guild.id)
            try:
                audio = await asyncio.to_thread(download_audio, track["webpage_url"])
            except Exception as e:
                await self._send_notice(guild.id, f"播放失敗（{track['title']}）：{e}")
                if self._play_tokens.get(guild.id) != new_token:
                    return
                continue

            if self._play_tokens.get(guild.id) != new_token:
                await asyncio.to_thread(_safe_unlink, audio["filepath"])
                return

            vc = guild.voice_client
            if vc is None or not vc.is_connected():
                await asyncio.to_thread(_safe_unlink, audio["filepath"])
                return

            self._start_audio(guild, vc, audio, track["link"], new_token)
            await self._send_notice(
                guild.id, f"正在播放下一首：{audio['title']}\n連結：{track['link']}"
            )
            return

    @commands.Cog.listener()
    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        # Bot 被踢出或手動移出語音房時清理狀態
        if self.bot.user and member.id == self.bot.user.id:
            if before.channel is not None and after.channel is None:
                self._bump_token(member.guild.id)
                self.current[member.guild.id] = None

    # ==================== 指令 ====================

    @app_commands.command(name="connect", description="加入指定的語音房")
    @app_commands.guild_only()
    @app_commands.rename(channel="語音房")
    @app_commands.describe(channel="選擇要加入的語音頻道")
    async def connect(
        self, interaction: discord.Interaction, channel: discord.VoiceChannel
    ) -> None:
        err = self._check_channel_permissions(interaction.guild, channel, need_connect=True)
        if err:
            await interaction.response.send_message(err, ephemeral=True)
            return

        await interaction.response.defer()

        try:
            vc = interaction.guild.voice_client
            if vc and vc.channel == channel:
                await interaction.followup.send(f"我已經在 {channel.mention} 了")
                return

            if vc is None:
                await channel.connect()
            else:
                await vc.move_to(channel)

            await interaction.followup.send(f"已加入 {channel.mention}")
        except Exception as e:
            await interaction.followup.send(f"加入失敗：{e}")

    @app_commands.command(name="play", description="播放音樂")
    @app_commands.guild_only()
    @app_commands.describe(link="輸入音樂網址或歌名（不填則繼續播放或播放清單）")
    async def play(
        self, interaction: discord.Interaction, link: str | None = None
    ) -> None:
        guild = interaction.guild
        vc = guild.voice_client

        # 情況 1：沒有填 link
        if link is None:
            # 暫停中 → 直接繼續播放
            if vc and vc.is_paused():
                vc.resume()
                current = self.current.get(guild.id)
                title_info = f"：{current['title']}" if current else ""
                await interaction.response.send_message(f"繼續播放{title_info}")
                return

            if vc and vc.is_playing():
                await interaction.response.send_message(
                    "目前正在播放中，若要切換歌曲請輸入連結，或用 `/add` 加入清單。",
                    ephemeral=True,
                )
                return

            # 沒在播放 → 從播放清單第 0 首開始播
            queue = self.get_queue(guild.id)
            if not queue:
                await interaction.response.send_message(
                    "請輸入音樂網址或歌名，或先使用 `/add` 加入播放清單！",
                    ephemeral=True,
                )
                return

            target_channel, err = self._resolve_voice_target(interaction)
            if err:
                await interaction.response.send_message(err, ephemeral=True)
                return

            await interaction.response.defer()
            self.text_channels[guild.id] = interaction.channel
            track = queue.pop(0)
            token = self._bump_token(guild.id)
            audio = None

            try:
                vc = guild.voice_client
                if vc is None:
                    vc = await target_channel.connect()

                audio = await asyncio.to_thread(download_audio, track["webpage_url"])
                if self._play_tokens.get(guild.id) != token:
                    await asyncio.to_thread(_safe_unlink, audio["filepath"])
                    await interaction.followup.send("播放已取消")
                    return

                vc = guild.voice_client
                if vc is None or not vc.is_connected():
                    await asyncio.to_thread(_safe_unlink, audio["filepath"])
                    await interaction.followup.send("Bot 已離開語音頻道")
                    return

                self._start_audio(guild, vc, audio, track["link"], token)
                audio = None  # 已交由 TempFileAudio 接管刪除
                await interaction.followup.send(
                    f"正在播放：{self.current[guild.id]['title']}\n連結：{track['link']}"
                )
            except Exception as e:
                if audio is not None:
                    await asyncio.to_thread(_safe_unlink, audio["filepath"])
                await interaction.followup.send(f"播放失敗：{e}")
            return

        # 情況 2：有填 link → 直接下載並播放該首
        target_channel, err = self._resolve_voice_target(interaction)
        if err:
            await interaction.response.send_message(err, ephemeral=True)
            return

        await interaction.response.defer()
        self.text_channels[guild.id] = interaction.channel
        audio = None

        try:
            vc = guild.voice_client
            if vc is None:
                vc = await target_channel.connect()

            audio = await asyncio.to_thread(download_audio, link)

            vc = guild.voice_client
            if vc is None or not vc.is_connected():
                await asyncio.to_thread(_safe_unlink, audio["filepath"])
                await interaction.followup.send("Bot 已離開語音頻道")
                return

            token = self._bump_token(guild.id)
            self._start_audio(guild, vc, audio, link, token)
            audio = None  # 已交由 TempFileAudio 接管刪除
            await interaction.followup.send(
                f"正在播放：{self.current[guild.id]['title']}\n連結：{link}"
            )
        except Exception as e:
            if audio is not None:
                await asyncio.to_thread(_safe_unlink, audio["filepath"])
            await interaction.followup.send(f"播放失敗：{e}")

    @app_commands.command(name="pause", description="暫停播放音樂")
    @app_commands.guild_only()
    async def pause(self, interaction: discord.Interaction) -> None:
        vc = interaction.guild.voice_client
        if vc and vc.is_playing():
            vc.pause()
            await interaction.response.send_message("已暫停播放（輸入 `/play` 可繼續播放）")
        elif vc and vc.is_paused():
            await interaction.response.send_message(
                "目前已經是暫停狀態（輸入 `/play` 可繼續播放）", ephemeral=True
            )
        else:
            await interaction.response.send_message("目前沒有正在播放的音樂", ephemeral=True)

    @app_commands.command(name="next", description="播放下一首音樂")
    @app_commands.guild_only()
    async def next_song(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        queue = self.get_queue(guild.id)

        if not queue:
            vc = guild.voice_client
            if vc and (vc.is_playing() or vc.is_paused()):
                self._bump_token(guild.id)
                vc.stop()
                self.current[guild.id] = None
                await interaction.response.send_message("已停止目前歌曲，播放清單已經沒有下一首了")
            else:
                await interaction.response.send_message("播放清單裡沒有下一首歌", ephemeral=True)
            return

        target_channel, err = self._resolve_voice_target(interaction)
        if err:
            await interaction.response.send_message(err, ephemeral=True)
            return

        await interaction.response.defer()
        self.text_channels[guild.id] = interaction.channel
        track = queue.pop(0)
        token = self._bump_token(guild.id)
        audio = None

        try:
            vc = guild.voice_client
            if vc is None:
                vc = await target_channel.connect()

            audio = await asyncio.to_thread(download_audio, track["webpage_url"])
            if self._play_tokens.get(guild.id) != token:
                await asyncio.to_thread(_safe_unlink, audio["filepath"])
                await interaction.followup.send("播放已取消")
                return

            vc = guild.voice_client
            if vc is None or not vc.is_connected():
                await asyncio.to_thread(_safe_unlink, audio["filepath"])
                await interaction.followup.send("Bot 已離開語音頻道")
                return

            self._start_audio(guild, vc, audio, track["link"], token)
            audio = None  # 已交由 TempFileAudio 接管刪除
            await interaction.followup.send(
                f"正在播放下一首：{self.current[guild.id]['title']}\n連結：{track['link']}"
            )
        except Exception as e:
            if audio is not None:
                await asyncio.to_thread(_safe_unlink, audio["filepath"])
            await interaction.followup.send(f"播放失敗：{e}")

    @app_commands.command(name="add", description="加入音樂到播放清單中")
    @app_commands.guild_only()
    @app_commands.describe(link="輸入要加入播放清單的音樂網址或歌名")
    async def add(self, interaction: discord.Interaction, link: str) -> None:
        await interaction.response.defer()

        try:
            track = await asyncio.to_thread(resolve_track, link)
            queue = self.get_queue(interaction.guild.id)
            queue.append(
                {
                    "title": track["title"],
                    "link": link,
                    "webpage_url": track["webpage_url"],
                }
            )
            index = len(queue) - 1
            await interaction.followup.send(
                f"已加入播放清單（編號 `{index}`）：{track['title']}\n連結：{link}"
            )
        except Exception as e:
            await interaction.followup.send(f"加入失敗：{e}")

    @app_commands.command(name="musiclist", description="顯示播放清單")
    @app_commands.guild_only()
    async def musiclist(self, interaction: discord.Interaction) -> None:
        guild_id = interaction.guild.id
        current = self.current.get(guild_id)
        queue = self.get_queue(guild_id)

        lines: list[str] = []
        if current:
            lines.append(f"**目前播放：** {current['title']}")
        else:
            lines.append("**目前播放：** 無")

        if not queue:
            lines.append("\n播放清單目前是空的")
        else:
            lines.append(f"\n**播放清單（共 {len(queue)} 首）：**")
            for i, track in enumerate(queue):
                line = f"`{i}.` {track['title']}"
                if sum(len(x) + 1 for x in lines) + len(line) > 1900:
                    remaining = len(queue) - i
                    lines.append(f"...還有 {remaining} 首")
                    break
                lines.append(line)

        await interaction.response.send_message("\n".join(lines))

    @app_commands.command(name="delmusic", description="從播放清單刪除指定編號的音樂")
    @app_commands.guild_only()
    @app_commands.describe(index="要刪除的歌曲編號（從 0 開始，例如 0, 1, 2...）")
    async def delmusic(
        self,
        interaction: discord.Interaction,
        index: app_commands.Range[int, 0, None],
    ) -> None:
        queue = self.get_queue(interaction.guild.id)
        if not queue:
            await interaction.response.send_message("播放清單目前是空的", ephemeral=True)
            return

        if index < 0 or index >= len(queue):
            await interaction.response.send_message(
                f"編號超出範圍！目前可輸入 `0` 到 `{len(queue) - 1}`",
                ephemeral=True,
            )
            return

        removed = queue.pop(index)
        await interaction.response.send_message(
            f"已刪除編號 `{index}`：{removed['title']}"
        )

    @app_commands.command(name="disconnect", description="離開語音房")
    @app_commands.guild_only()
    async def disconnect(self, interaction: discord.Interaction) -> None:
        guild_id = interaction.guild.id
        vc = interaction.guild.voice_client
        if vc:
            self._bump_token(guild_id)
            self.current[guild_id] = None
            await vc.disconnect()
            await interaction.response.send_message("已離開語音頻道")
        else:
            await interaction.response.send_message("我不在語音頻道裡", ephemeral=True)


# main.py 執行 load_extension("cogs.music") 時會呼叫這個函式
async def setup(bot: commands.Bot):
    await bot.add_cog(Music(bot))
