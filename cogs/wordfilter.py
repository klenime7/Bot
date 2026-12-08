"""
違禁字警告

指令（需要「管理伺服器」權限）：
    /wordfilter         開關違禁字警告、自訂「預設」警告內容
    /wordfilter_add     新增違禁字（可同時設定這個字專屬的警告內容）
    /wordfilter_edit    修改某個違禁字專屬的警告內容（填「無」改回預設）
    /wordfilter_remove  移除違禁字
    /wordfilter_list    查看目前的違禁字（只有你看得到）

規則：
    訊息（包含編輯後的訊息）出現任何違禁字 → 先在頻道提及並警告該用戶（附上違規句子），再刪除該訊息。
    比對不分大小寫，只要訊息「包含」該字詞就算。
    bot、管理員、有「管理訊息」權限的人不檢查。

警告內容可使用的代號：
    {mention} → 提及該用戶
    {user}    → 該用戶的暱稱
    {word}    → 觸發的違禁字
    \\n        → 換行（斜線指令無法直接輸入換行，請打 \\n）

注意：需要在 Developer Portal 開啟 Message Content Intent，
      bot 也需要「管理訊息」權限才能刪除訊息。
"""

import json
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

DATA_FILE = Path("data/wordfilter.json")

DEFAULT_WARNING = "⚠️ {mention} 你的訊息包含禁止的字詞，已被刪除。"
MAX_WORD_LENGTH = 100


class WordFilter(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.data = self.load_data()

    # ==================== 資料存取 ====================
    # { "伺服器ID": {"enabled": bool, "warning": "預設警告內容", "words": ["字詞", ...],
    #                "warnings": {"字詞": "專屬警告內容"}} }

    def load_data(self) -> dict:
        if DATA_FILE.exists():
            with DATA_FILE.open("r", encoding="utf-8") as f:
                return json.load(f)
        return {}

    def save_data(self):
        DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
        with DATA_FILE.open("w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)

    def config(self, guild_id: int) -> dict:
        cfg = self.data.setdefault(str(guild_id), {})
        cfg.setdefault("enabled", False)
        cfg.setdefault("warning", DEFAULT_WARNING)
        cfg.setdefault("words", [])
        cfg.setdefault("warnings", {})
        return cfg

    # ==================== 指令 ====================

    @app_commands.command(
        name="wordfilter",
        description="違禁字警告：開關、自訂預設警告內容",
    )
    @app_commands.rename(enabled="是否開啟", warning="預設警告內容")
    @app_commands.describe(
        enabled="是否開啟違禁字警告（輸入時會顯示目前狀態）",
        warning="警告內容，可用 {mention} {user} {word}，換行請打 \\n",
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def wordfilter(
        self,
        interaction: discord.Interaction,
        enabled: str | None = None,
        warning: str | None = None,
    ):
        cfg = self.config(interaction.guild_id)

        if enabled not in (None, "on", "off"):
            await interaction.response.send_message(
                "❌ 請從選項中選擇「開啟」或「關閉」。", ephemeral=True
            )
            return
        if enabled == "on" and not cfg["words"]:
            await interaction.response.send_message(
                "❌ 開啟前請先用 `/wordfilter_add` 新增至少一個違禁字。", ephemeral=True
            )
            return

        if enabled is not None:
            cfg["enabled"] = enabled == "on"
        if warning is not None:
            cfg["warning"] = warning
        self.save_data()

        embed = discord.Embed(
            title="🚫 違禁字警告設定",
            color=discord.Color.green() if cfg["enabled"] else discord.Color.red(),
        )
        embed.add_field(name="狀態", value="✅ 已開啟" if cfg["enabled"] else "❌ 已關閉")
        embed.add_field(name="違禁字數量", value=f"`{len(cfg['words'])}` 個")
        embed.add_field(name="預設警告內容",value=f"```{cfg['warning']}```", inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @wordfilter.autocomplete("enabled")
    async def wordfilter_enabled_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        state = "已開啟" if self.config(interaction.guild_id)["enabled"] else "已關閉"
        return [
            app_commands.Choice(name=f"開啟（目前：{state}）", value="on"),
            app_commands.Choice(name=f"關閉（目前：{state}）", value="off"),
        ]

    @app_commands.command(
        name="wordfilter_add",
        description="新增違禁字",
    )
    @app_commands.rename(word="字詞", warning="警告內容")
    @app_commands.describe(
        word="要禁止的字詞（不分大小寫，訊息包含就會觸發）",
        warning="這個字專屬的警告內容（不填就用預設），可用 {mention} {user} {word}",
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def wordfilter_add(
        self,
        interaction: discord.Interaction,
        word: str,
        warning: app_commands.Range[str, 1, 1000] | None = None,
    ):
        word = word.strip()
        if not word:
            await interaction.response.send_message("❌ 字詞不能是空的。", ephemeral=True)
            return
        if len(word) > MAX_WORD_LENGTH:
            await interaction.response.send_message(
                f"❌ 字詞最長 {MAX_WORD_LENGTH} 個字。", ephemeral=True
            )
            return

        cfg = self.config(interaction.guild_id)
        if word.casefold() in (w.casefold() for w in cfg["words"]):
            await interaction.response.send_message(
                f"❌ `{word}` 已經在違禁字清單裡，要改警告內容請用 `/wordfilter_edit`。", ephemeral=True
            )
            return

        cfg["words"].append(word)
        if warning is not None:
            cfg["warnings"][word] = warning
        self.save_data()
        await interaction.response.send_message(
            f"✅ 已新增違禁字 `{word}`（目前共 `{len(cfg['words'])}` 個）。", ephemeral=True
        )

    @app_commands.command(
        name="wordfilter_remove",
        description="移除違禁字",
    )
    @app_commands.rename(word="字詞")
    @app_commands.describe(word="要移除的違禁字")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def wordfilter_remove(self, interaction: discord.Interaction, word: str):
        cfg = self.config(interaction.guild_id)
        match = next((w for w in cfg["words"] if w.casefold() == word.strip().casefold()), None)
        if match is None:
            await interaction.response.send_message(
                f"❌ `{word}` 不在違禁字清單裡。", ephemeral=True
            )
            return

        cfg["words"].remove(match)
        cfg["warnings"].pop(match, None)
        self.save_data()
        await interaction.response.send_message(
            f"🗑️ 已移除違禁字 `{match}`（目前共 `{len(cfg['words'])}` 個）。", ephemeral=True
        )

    @wordfilter_remove.autocomplete("word")
    async def wordfilter_remove_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        words = self.config(interaction.guild_id)["words"]
        matches = [w for w in words if current.casefold() in w.casefold()]
        return [app_commands.Choice(name=w, value=w) for w in matches[:25]]

    @app_commands.command(
        name="wordfilter_edit",
        description="修改某個違禁字專屬的警告內容",
    )
    @app_commands.rename(word="字詞", warning="警告內容")
    @app_commands.describe(
        word="要修改的違禁字",
        warning="新的警告內容，可用 {mention} {user} {word}；填「無」改回預設",
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def wordfilter_edit(
        self,
        interaction: discord.Interaction,
        word: str,
        warning: app_commands.Range[str, 1, 1000],
    ):
        cfg = self.config(interaction.guild_id)
        match = next((w for w in cfg["words"] if w.casefold() == word.strip().casefold()), None)
        if match is None:
            await interaction.response.send_message(
                f"❌ `{word}` 不在違禁字清單裡。", ephemeral=True
            )
            return

        if warning.strip() == "無":
            cfg["warnings"].pop(match, None)
            text = f"✅ `{match}` 已改回使用預設警告內容。"
        else:
            cfg["warnings"][match] = warning
            text = f"✅ 已更新 `{match}` 的警告內容：```{warning}```"
        self.save_data()
        await interaction.response.send_message(text, ephemeral=True)

    @wordfilter_edit.autocomplete("word")
    async def wordfilter_edit_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        return await self.wordfilter_remove_autocomplete(interaction, current)

    @app_commands.command(
        name="wordfilter_list",
        description="查看目前的違禁字（只有你看得到）",
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def wordfilter_list(self, interaction: discord.Interaction):
        cfg = self.config(interaction.guild_id)
        words = cfg["words"]
        if not words:
            await interaction.response.send_message("目前沒有設定任何違禁字。", ephemeral=True)
            return

        text = chr(10).join(f"`{w}` → {cfg['warnings'].get(w, '（預設）')}" for w in words)
        embed = discord.Embed(
            title=f"🚫 違禁字清單（{len(words)} 個）",
            description=text[:4000],
            color=discord.Color.orange(),
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    # ==================== 偵測 ====================

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        await self.check(message)

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if before.content != after.content:
            await self.check(after)

    async def check(self, message: discord.Message):
        if message.guild is None or message.author.bot or not message.content:
            return
        if not isinstance(message.author, discord.Member):
            return

        cfg = self.config(message.guild.id)
        if not cfg["enabled"] or not cfg["words"]:
            return

        perms = message.author.guild_permissions
        if perms.administrator or perms.manage_messages:
            return

        text = message.content.casefold()
        hit = next((w for w in cfg["words"] if w.casefold() in text), None)
        if hit is None:
            return

        # 先警告，再刪除訊息
        template = cfg["warnings"].get(hit, cfg["warning"])
        if "{mention}" not in template:
            template = "{mention} " + template  # 自訂內容沒寫 {mention} 也一定會提及

        warning = (
            template
            .replace("\\n", "\n")
            .replace("{mention}", message.author.mention)
            .replace("{user}", message.author.display_name)
            .replace("{word}", hit)
        )

        # 用行內程式碼顯示違規句子：換行併成一行，反引號換掉以免破壞格式
        sentence = " ".join(message.content.split()).replace("`", "ˋ")
        if len(sentence) > 500:
            sentence = sentence[:500] + "…"
        warning = f"{warning[:1400]}{chr(10)}`{sentence}`"  # Discord 單則上限 2000 字

        try:
            await message.channel.send(
                warning,
                delete_after=30,
                allowed_mentions=discord.AllowedMentions(users=[message.author]),
            )
        except discord.HTTPException:
            pass

        try:
            await message.delete()
        except discord.HTTPException:
            print(f"[WordFilter] 無法刪除 {message.guild.name} 的違禁訊息，請確認 bot 有「管理訊息」權限")


async def setup(bot: commands.Bot):
    await bot.add_cog(WordFilter(bot))
