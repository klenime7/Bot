"""
歡迎訊息 / 離開訊息

指令（需要「管理伺服器」權限）：
    /welcome          設定歡迎訊息：頻道、內容、圖片網址、開關
    /welcome_preview  預覽目前的歡迎訊息（只有你看得到）
    /leave            設定離開訊息（選項和 /welcome 一樣）
    /leave_preview    預覽目前的離開訊息（只有你看得到）

內容可使用的代號：
    {mention} → 提及該成員（歡迎訊息會通知他，離開訊息不會）
    {user}    → 該成員的暱稱
    {server}  → 伺服器名稱
    {count}   → 目前伺服器人數
    \\n        → 換行（斜線指令無法直接輸入換行，請打 \\n）

圖片：貼上圖片網址（http:// 或 https:// 開頭），會顯示在訊息下方。
要移除圖片，把圖片網址填「無」。
"""

import json
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

DATA_FILE = Path("data/welcome.json")

# kind → 顯示名稱、預設內容、Embed 顏色
KINDS = {
    "welcome": {
        "label": "歡迎訊息",
        "emoji": "👋",
        "message": "歡迎 {mention} 加入 {server}！你是第 {count} 位成員 🎉",
        "color": discord.Color.blurple(),
    },
    "leave": {
        "label": "離開訊息",
        "emoji": "🚪",
        "message": "{user} 離開了 {server}，目前剩下 {count} 位成員。",
        "color": discord.Color.dark_grey(),
    },
}


class Welcome(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.data = self.load_data()

    # ==================== 資料存取 ====================
    # 資料格式：
    # { "伺服器ID": { "welcome": {設定}, "leave": {設定} } }
    # （舊版的歡迎訊息設定直接放在伺服器ID底下，讀取時會自動搬進 "welcome"）

    def load_data(self) -> dict:
        if DATA_FILE.exists():
            with DATA_FILE.open("r", encoding="utf-8") as f:
                return json.load(f)
        return {}

    def save_data(self):
        DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
        with DATA_FILE.open("w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)

    def config(self, guild_id: int, kind: str) -> dict:
        guild_data = self.data.setdefault(str(guild_id), {})

        # 舊格式轉換
        if "welcome" not in guild_data and "channel_id" in guild_data:
            old = {
                k: guild_data.pop(k)
                for k in ("enabled", "channel_id", "message", "image_url")
                if k in guild_data
            }
            guild_data["welcome"] = old

        cfg = guild_data.setdefault(kind, {})
        cfg.setdefault("enabled", False)
        cfg.setdefault("channel_id", None)
        cfg.setdefault("message", KINDS[kind]["message"])
        cfg.setdefault("image_url", None)
        return cfg

    # ==================== 指令 ====================

    @app_commands.command(
        name="welcome",
        description="設定歡迎訊息：頻道、內容、圖片",
    )
    @app_commands.rename(
        channel="頻道",
        message="內容",
        image_url="圖片網址",
        enabled="是否開啟",
    )
    @app_commands.describe(
        channel="要發送歡迎訊息的頻道",
        message="歡迎內容，可用 {mention} {user} {server} {count}，換行請打 \\n",
        image_url="歡迎圖片的網址（填「無」可移除圖片）",
        enabled="是否開啟歡迎訊息",
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def welcome(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel | None = None,
        message: str | None = None,
        image_url: str | None = None,
        enabled: bool | None = None,
    ):
        await self.configure(interaction, "welcome", channel, message, image_url, enabled)

    @app_commands.command(
        name="leave",
        description="設定離開訊息：頻道、內容、圖片",
    )
    @app_commands.rename(
        channel="頻道",
        message="內容",
        image_url="圖片網址",
        enabled="是否開啟",
    )
    @app_commands.describe(
        channel="要發送離開訊息的頻道",
        message="離開內容，可用 {mention} {user} {server} {count}，換行請打 \\n",
        image_url="離開圖片的網址（填「無」可移除圖片）",
        enabled="是否開啟離開訊息",
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def leave(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel | None = None,
        message: str | None = None,
        image_url: str | None = None,
        enabled: bool | None = None,
    ):
        await self.configure(interaction, "leave", channel, message, image_url, enabled)

    @app_commands.command(
        name="welcome_preview",
        description="預覽目前的歡迎訊息（只有你看得到）",
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def welcome_preview(self, interaction: discord.Interaction):
        await self.preview(interaction, "welcome")

    @app_commands.command(
        name="leave_preview",
        description="預覽目前的離開訊息（只有你看得到）",
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def leave_preview(self, interaction: discord.Interaction):
        await self.preview(interaction, "leave")

    # ==================== 事件監聽 ====================

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        await self.announce(member, "welcome")

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        await self.announce(member, "leave")

    # ==================== 工具函式 ====================

    async def configure(
        self,
        interaction: discord.Interaction,
        kind: str,
        channel: discord.TextChannel | None,
        message: str | None,
        image_url: str | None,
        enabled: bool | None,
    ):
        guild = interaction.guild
        info = KINDS[kind]
        cfg = self.config(guild.id, kind)

        if image_url is not None:
            if image_url.strip() in ("無", "none", "None"):
                cfg["image_url"] = None
            elif image_url.strip().startswith(("http://", "https://")):
                cfg["image_url"] = image_url.strip()
            else:
                await interaction.response.send_message(
                    "❌ 圖片網址必須以 http:// 或 https:// 開頭。", ephemeral=True
                )
                return

        if channel is not None:
            perms = channel.permissions_for(guild.me)
            if not (perms.send_messages and perms.embed_links):
                await interaction.response.send_message(
                    f"❌ bot 在 {channel.mention} 沒有「發送訊息」或「嵌入連結」權限。",
                    ephemeral=True,
                )
                return
            cfg["channel_id"] = channel.id

        if message is not None:
            cfg["message"] = message

        if enabled is True and not cfg["channel_id"]:
            await interaction.response.send_message(
                f"❌ 開啟前請先選擇要發送{info['label']}的「頻道」。", ephemeral=True
            )
            return
        if enabled is not None:
            cfg["enabled"] = enabled

        self.save_data()

        target = guild.get_channel(cfg["channel_id"]) if cfg["channel_id"] else None
        embed = discord.Embed(
            title=f"{info['emoji']} {info['label']}設定",
            color=discord.Color.green() if cfg["enabled"] else discord.Color.red(),
        )
        embed.add_field(name="狀態", value="✅ 已開啟" if cfg["enabled"] else "❌ 已關閉")
        embed.add_field(name="頻道", value=target.mention if target else "未設定")
        embed.add_field(name="內容", value=f"```{cfg['message']}```", inline=False)
        embed.add_field(name="圖片", value=cfg["image_url"] or "無", inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    async def preview(self, interaction: discord.Interaction, kind: str):
        cfg = self.config(interaction.guild.id, kind)
        content, embed = self.build_message(interaction.user, cfg, kind)
        await interaction.response.send_message(
            content=content, embed=embed, ephemeral=True
        )

    async def announce(self, member: discord.Member, kind: str):
        if member.bot:
            return

        cfg = self.config(member.guild.id, kind)
        if not cfg["enabled"] or not cfg["channel_id"]:
            return

        channel = member.guild.get_channel(cfg["channel_id"])
        if not isinstance(channel, discord.TextChannel):
            return

        content, embed = self.build_message(member, cfg, kind)
        try:
            await channel.send(
                content=content,
                embed=embed,
                allowed_mentions=discord.AllowedMentions(users=[member]),
            )
        except discord.HTTPException:
            print(f"[Welcome] 無法在 {member.guild.name} 的 #{channel.name} 發送{KINDS[kind]['label']}")

    @staticmethod
    def build_message(
        member: discord.Member, cfg: dict, kind: str
    ) -> tuple[str | None, discord.Embed]:
        text = (
            cfg["message"]
            .replace("\\n", "\n")
            .replace("{mention}", member.mention)
            .replace("{user}", member.display_name)
            .replace("{server}", member.guild.name)
            .replace("{count}", str(member.guild.member_count))
        )

        embed = discord.Embed(description=text, color=KINDS[kind]["color"])
        embed.set_thumbnail(url=member.display_avatar.url)
        if cfg["image_url"]:
            embed.set_image(url=cfg["image_url"])

        # 歡迎訊息：embed 內的提及不會通知，所以在訊息本文再提及一次
        # 離開訊息：對方已經不在伺服器，不需要提及
        content = member.mention if kind == "welcome" else None
        return content, embed


async def setup(bot: commands.Bot):
    await bot.add_cog(Welcome(bot))
