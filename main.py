import os

import discord
from discord.ext import commands
from dotenv import load_dotenv


class Bot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.members = True  # 需要在 Developer Portal 開啟 Server Members Intent
        intents.message_content = True  # 防刷頻需要讀訊息內容，要在 Developer Portal 開啟 Message Content Intent
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=intents,
        )

    async def setup_hook(self):
        await self.load_extension("cogs.createchatroom")
        await self.load_extension("cogs.antispam")
        await self.load_extension("cogs.welcome")
        await self.load_extension("cogs.wordfilter")
        await self.load_extension("cogs.weather")
        await self.load_extension("cogs.music")
        await self.load_extension("cogs.daily_remind")
        synced = await self.tree.sync()
        print(f"已同步 {len(synced)} 個斜線指令")

    async def on_ready(self):
        print(f"已登入：{self.user}（{len(self.guilds)} 個伺服器）")


if __name__ == "__main__":
    load_dotenv(override=True)  # .env 優先，避免終端機殘留的舊值蓋掉它
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        raise SystemExit("找不到 DISCORD_TOKEN，請檢查 .env")
    Bot().run(token, root_logger=True)
