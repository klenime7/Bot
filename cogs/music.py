import asyncio
import discord
import yt_dlp
from discord import app_commands
from discord.ext import commands

# yt-dlp 設定：只抓音訊，並使用電腦上的 Node.js 解析 YouTube
YDL_OPTIONS = {
    "format": "bestaudio/best",
    "noplaylist": True,
    "quiet": True,
    "js_runtimes": {"node": {}},
}

# FFmpeg 設定：斷線自動重連，只要聲音不要畫面
FFMPEG_OPTIONS = {
    "before_options": "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
    "options": "-vn",
}


def get_audio(query):
    """輸入網址或歌名，回傳（音訊網址, 歌名）"""
    if not query.startswith("http"):
        query = "ytsearch1:" + query  # 不是網址就改成 YouTube 搜尋

    with yt_dlp.YoutubeDL(YDL_OPTIONS) as ydl:
        info = ydl.extract_info(query, download=False)  # 只拿網址，不下載

    if "entries" in info:  # 搜尋結果會放在 entries 裡，取第一筆
        info = info["entries"][0]
    return info["url"], info["title"]


class Music(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="play", description="播放音樂")
    async def play(self, interaction: discord.Interaction, query: str):
        # 1. 使用者要先在語音頻道
        if interaction.user.voice is None:
            await interaction.response.send_message("請先加入語音頻道！")
            return

        # 2. 抓音樂要花幾秒，先回覆「處理中」（之後要用 followup.send 回覆）
        await interaction.response.defer()

        try:
            # 3. Bot 加入語音頻道
            vc = interaction.guild.voice_client
            if vc is None:
                vc = await interaction.user.voice.channel.connect()

            # 4. 用 yt-dlp 取得音訊網址（丟到背景跑，Bot 才不會卡住）
            url, title = await asyncio.to_thread(get_audio, query)

            # 5. 停掉上一首，用 FFmpeg 轉碼後播放
            vc.stop()
            vc.play(discord.FFmpegPCMAudio(url, **FFMPEG_OPTIONS))

            await interaction.followup.send(f"正在播放：{title}")
        except Exception as e:
            await interaction.followup.send(f"播放失敗：{e}")

    @app_commands.command(name="stop", description="停止並離開語音頻道")
    async def stop(self, interaction: discord.Interaction):
        vc = interaction.guild.voice_client
        if vc:
            await vc.disconnect()
            await interaction.response.send_message("已離開語音頻道")
        else:
            await interaction.response.send_message("我不在語音頻道裡")


# main.py 執行 load_extension("cogs.music") 時會呼叫這個函式
async def setup(bot):
    await bot.add_cog(Music(bot))