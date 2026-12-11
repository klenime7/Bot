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


def get_audio(query: str) -> tuple[str, str, dict[str, str]]:
    """輸入網址或歌名，回傳（音訊網址, 歌名）"""
    if not query.startswith("http"):
        query = "ytsearch1:" + query  # 不是網址就改成 YouTube 搜尋

    with yt_dlp.YoutubeDL(YDL_OPTIONS) as ydl:
        info = ydl.extract_info(query, download=False)  # 只拿網址，不下載

    if "entries" in info:  # 搜尋結果會放在 entries 裡，取第一筆
        info = info["entries"][0]
    return info["url"], info["title"], info.get("http_headers", {})


class Music(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="play", description="播放音樂")
    @app_commands.guild_only()
    async def play(self, interaction: discord.Interaction, query: str):
        # 1. 使用者要先在語音頻道
        if not isinstance(interaction.user, discord.Member) or interaction.user.voice is None:
            await interaction.response.send_message("請先加入語音頻道！", ephemeral=True)
            return

        guild = interaction.guild
        channel = interaction.user.voice.channel
        bot_member = guild.me
        if bot_member is None:
            await interaction.response.send_message("無法取得 Bot 的伺服器成員資料。", ephemeral=True)
            return

        permissions = channel.permissions_for(bot_member)
        if not permissions.connect or not permissions.speak:
            missing = []
            if not permissions.connect:
                missing.append("連線")
            if not permissions.speak:
                missing.append("發言")
            await interaction.response.send_message(
                f"Bot 在 {channel.mention} 缺少「{'」和「'.join(missing)}」權限。",
                ephemeral=True,
            )
            return

        # 2. 抓音樂要花幾秒，先回覆「處理中」（之後要用 followup.send 回覆）
        await interaction.response.defer()

        try:
            # 3. Bot 加入語音頻道
            vc = guild.voice_client
            if vc is None:
                vc = await channel.connect()
            elif vc.channel != channel:
                await vc.move_to(channel)

            # 4. 用 yt-dlp 取得音訊網址（丟到背景跑，Bot 才不會卡住）
            url, title, headers = await asyncio.to_thread(get_audio, query)

            # 5. 停掉上一首，用 FFmpeg 轉碼後播放
            before_options = FFMPEG_OPTIONS["before_options"]
            if headers:
                header_lines = "".join(f"{key}: {value}\r\n" for key, value in headers.items())
                before_options += " -headers " + shlex.quote(header_lines)

            vc.stop()
            source = discord.FFmpegPCMAudio(
                url,
                before_options=before_options,
                options=FFMPEG_OPTIONS["options"],
            )
            loop = asyncio.get_running_loop()

            def report_playback_error(error: Exception | None):
                if error is None:
                    return
                logger.error("Music playback failed: %s", error)
                loop.call_soon_threadsafe(
                    lambda: asyncio.create_task(
                        interaction.followup.send(f"播放時發生錯誤：{error}")
                    )
                )

            vc.play(source, after=report_playback_error)

            await interaction.followup.send(f"正在播放：{title}")
        except Exception as e:
            await interaction.followup.send(f"播放失敗：{e}")

    @app_commands.command(name="stop", description="停止並離開語音頻道")
    @app_commands.guild_only()
    async def stop(self, interaction: discord.Interaction):
        vc = interaction.guild.voice_client
        if vc:
            await vc.disconnect()
            await interaction.response.send_message("已離開語音頻道")
        else:
            await interaction.response.send_message("我不在語音頻道裡")

    @app_commands.command(name="join", description="讓Bot加入指定的語音頻道")
    @app_commands.guild_only()
    @app_commands.rename(channel="語音房")
    @app_commands.describe(channel="選擇要加入的語音頻道")
    async def join(self, interaction: discord.Interaction, channel: discord.VoiceChannel):
        await interaction.response.defer()

        try:
            vc = interaction.guild.voice_client
            if vc and vc.channel == channel:
                await interaction.followup.send(f"我已經在{channel.mention}了")
                return

            if vc is None:
                await channel.connect()
            else:
                await vc.move_to(channel)

            await interaction.followup.send(f"已加入 {channel.mention}")
        except Exception as e:
            # 例如 Bot 沒有該頻道的「連接」權限
            await interaction.followup.send(f"加入失敗：{e}")


# main.py執行 load_extension("cogs.music") 時會呼叫這個函式
async def setup(bot):
    await bot.add_cog(Music(bot))