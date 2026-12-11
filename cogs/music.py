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
import shlex

import discord
import yt_dlp
from discord import app_commands
from discord.ext import commands

logger = logging.getLogger(__name__)

YDL_OPTIONS = {
    "format": "bestaudio/best",
    "noplaylist": True,
    "quiet": True,
    "js_runtimes": {"node": {}},
}

FFMPEG_OPTIONS = {
    "before_options": "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
    "options": "-vn",
}


def get_audio(query: str) -> dict:
    """輸入網址或歌名，回傳音訊串流資訊（同步函式，需用 asyncio.to_thread 呼叫）"""
    if not query.startswith(("http://", "https://")):
        query = "ytsearch1:" + query  # 不是網址就改成 YouTube 搜尋

    with yt_dlp.YoutubeDL(YDL_OPTIONS) as ydl:
        info = ydl.extract_info(query, download=False)  # 只拿網址，不下載

    if "entries" in info:  # 搜尋結果會放在 entries 裡，取第一筆
        entries = info["entries"]
        if not entries:
            raise ValueError("找不到符合的影片")
        info = entries[0]

    return {
        "url": info["url"],
        "title": info.get("title", "未知曲目"),
        "headers": info.get("http_headers") or {},
        "webpage_url": info.get("webpage_url") or query,
    }


def build_ffmpeg_source(url: str, headers: dict[str, str]) -> discord.FFmpegPCMAudio:
    """建立 FFmpeg 音源，必要時附上 yt-dlp 提供的 HTTP headers"""
    before_options = FFMPEG_OPTIONS["before_options"]
    if headers:
        header_lines = "".join(f"{key}: {value}\r\n" for key, value in headers.items())
        before_options += " -headers " + shlex.quote(header_lines)
    return discord.FFmpegPCMAudio(
        url,
        before_options=before_options,
        options=FFMPEG_OPTIONS["options"],
    )


class Music(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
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
        source = build_ffmpeg_source(audio["url"], audio["headers"])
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
                audio = await asyncio.to_thread(get_audio, track["webpage_url"])
            except Exception as e:
                await self._send_notice(guild.id, f"播放失敗（{track['title']}）：{e}")
                if self._play_tokens.get(guild.id) != new_token:
                    return
                continue

            if self._play_tokens.get(guild.id) != new_token:
                return

            vc = guild.voice_client
            if vc is None or not vc.is_connected():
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

            try:
                vc = guild.voice_client
                if vc is None:
                    vc = await target_channel.connect()

                audio = await asyncio.to_thread(get_audio, track["webpage_url"])
                if self._play_tokens.get(guild.id) != token:
                    await interaction.followup.send("播放已取消")
                    return

                vc = guild.voice_client
                if vc is None or not vc.is_connected():
                    await interaction.followup.send("Bot 已離開語音頻道")
                    return

                self._start_audio(guild, vc, audio, track["link"], token)
                await interaction.followup.send(
                    f"正在播放：{audio['title']}\n連結：{track['link']}"
                )
            except Exception as e:
                await interaction.followup.send(f"播放失敗：{e}")
            return

        # 情況 2：有填 link → 直接播放該首
        target_channel, err = self._resolve_voice_target(interaction)
        if err:
            await interaction.response.send_message(err, ephemeral=True)
            return

        await interaction.response.defer()
        self.text_channels[guild.id] = interaction.channel

        try:
            vc = guild.voice_client
            if vc is None:
                vc = await target_channel.connect()

            audio = await asyncio.to_thread(get_audio, link)

            vc = guild.voice_client
            if vc is None or not vc.is_connected():
                await interaction.followup.send("Bot 已離開語音頻道")
                return

            token = self._bump_token(guild.id)
            self._start_audio(guild, vc, audio, link, token)
            await interaction.followup.send(f"正在播放：{audio['title']}\n連結：{link}")
        except Exception as e:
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

        try:
            vc = guild.voice_client
            if vc is None:
                vc = await target_channel.connect()

            audio = await asyncio.to_thread(get_audio, track["webpage_url"])
            if self._play_tokens.get(guild.id) != token:
                await interaction.followup.send("播放已取消")
                return

            vc = guild.voice_client
            if vc is None or not vc.is_connected():
                await interaction.followup.send("Bot 已離開語音頻道")
                return

            self._start_audio(guild, vc, audio, track["link"], token)
            await interaction.followup.send(
                f"正在播放下一首：{audio['title']}\n連結：{track['link']}"
            )
        except Exception as e:
            await interaction.followup.send(f"播放失敗：{e}")

    @app_commands.command(name="add", description="加入音樂到播放清單中")
    @app_commands.guild_only()
    @app_commands.describe(link="輸入要加入播放清單的音樂網址或歌名")
    async def add(self, interaction: discord.Interaction, link: str) -> None:
        await interaction.response.defer()

        try:
            audio = await asyncio.to_thread(get_audio, link)
            queue = self.get_queue(interaction.guild.id)
            queue.append(
                {
                    "title": audio["title"],
                    "link": link,
                    "webpage_url": audio["webpage_url"],
                }
            )
            index = len(queue) - 1
            await interaction.followup.send(
                f"已加入播放清單（編號 `{index}`）：{audio['title']}\n連結：{link}"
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
