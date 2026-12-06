"""
防刷頻

指令（需要「管理伺服器」權限）：
    /antispam            開關防刷頻、選擇禁言身分組、設定重複訊息／表情符號的門檻
    /antispam_ignore     指定頻道不檢查防刷頻
    /antispam_unignore   取消指定頻道的忽略

偵測規則：
    1. 同一個人連續傳「一模一樣」的訊息，超過指定則數 → 警告一次
    2. 同一個人 10 秒內使用「不同的表情符號」，種類超過指定數量 → 警告一次
    3. 累積警告 3 次 → 套上禁言身分組，並計點一次（警告歸零）

禁言時間（依累積點數）：
    1 點 5 分鐘 / 2 點 10 分鐘 / 3 點 30 分鐘 / 4 點 1 小時 / 5 點 1 天
    5 點為上限，之後不再增加點數。

注意：
    - 需要在 Developer Portal 開啟 Message Content Intent。
    - 禁言身分組要先在伺服器設定好「不能發言」的權限，bot 只負責套上／移除。
    - bot 的身分組位置必須高於禁言身分組。
"""

import json
import re
import time
from collections import deque
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands, tasks

DATA_FILE = Path("data/antispam.json")

WARN_LIMIT = 3  # 警告幾次後禁言
MAX_POINTS = 5
MUTE_SECONDS = {1: 5 * 60, 2: 10 * 60, 3: 30 * 60, 4: 60 * 60, 5: 24 * 60 * 60}
MUTE_TEXT = {1: "5 分鐘", 2: "10 分鐘", 3: "30 分鐘", 4: "1 小時", 5: "1 天"}

REPEAT_WINDOW = 60  # 秒：超過這段時間沒再傳同樣訊息，就重新計算
EMOJI_WINDOW = 10  # 秒：計算「不同表情符號」的時間範圍

CUSTOM_EMOJI = re.compile(r"<a?:\w+:\d+>")
UNICODE_EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF☀-➿⭐⭕←-⇿⌀-⏿]"
)

DEFAULT_CONFIG = {
    "enabled": False,
    "mute_role_id": None,
    "repeat": 5,
    "emoji": 5,
    "delete_spam": False,  # 警告後是否刪除刷頻訊息
    "ignored": [],
    "points": {},  # user_id -> 點數
    "mutes": {},  # user_id -> 解除禁言的時間戳
}


class AntiSpam(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.data = self.load_data()
        # 以下只放記憶體，重開就清掉
        self.warns: dict[tuple[int, int], int] = {}
        self.repeats: dict[tuple[int, int], dict] = {}
        self.emojis: dict[tuple[int, int], deque] = {}

    async def cog_load(self):
        self.check_mutes.start()

    async def cog_unload(self):
        self.check_mutes.cancel()

    # ==================== 資料存取 ====================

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
        for key, value in DEFAULT_CONFIG.items():
            if key not in cfg:
                cfg[key] = value.copy() if isinstance(value, (list, dict)) else value
        return cfg

    # ==================== 指令 ====================

    @app_commands.command(
        name="antispam",
        description="防刷頻設定：開關、禁言身分組、門檻",
    )
    @app_commands.rename(
        mode="模式",
        mute_role="禁言身分組",
        repeat="重複訊息則數",
        emoji="不同表情符號數量",
        delete_spam="刪除刷頻訊息",
    )
    @app_commands.describe(
        delete_spam="跳出警告後，是否刪除該用戶的刷頻訊息",
        mode="是否開啟防刷頻模式（輸入時會顯示目前狀態）",
        mute_role="警告三次後要套用的禁言身分組",
        repeat="連續重複同樣訊息超過幾則就警告（5 以上）",
        emoji="10 秒內使用不同表情符號超過幾種就警告（5 以上）",
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def antispam(
        self,
        interaction: discord.Interaction,
        mode: str | None = None,
        mute_role: discord.Role | None = None,
        repeat: app_commands.Range[int, 5, 50] | None = None,
        emoji: app_commands.Range[int, 5, 50] | None = None,
        delete_spam: bool | None = None,
    ):
        guild = interaction.guild
        cfg = self.config(guild.id)

        if mode not in (None, "on", "off"):
            await interaction.response.send_message(
                "❌ 模式只能選「開啟」或「關閉」。", ephemeral=True
            )
            return

        if mute_role is not None:
            error = self.check_role(guild, mute_role)
            if error:
                await interaction.response.send_message(error, ephemeral=True)
                return
            cfg["mute_role_id"] = mute_role.id

        if mode == "on":
            if not cfg["mute_role_id"] or guild.get_role(cfg["mute_role_id"]) is None:
                await interaction.response.send_message(
                    "❌ 開啟前請先選擇「禁言身分組」。", ephemeral=True
                )
                return
            cfg["enabled"] = True
        elif mode == "off":
            cfg["enabled"] = False

        if repeat is not None:
            cfg["repeat"] = repeat
        if emoji is not None:
            cfg["emoji"] = emoji
        if delete_spam is not None:
            cfg["delete_spam"] = delete_spam
        self.save_data()

        role = guild.get_role(cfg["mute_role_id"]) if cfg["mute_role_id"] else None
        ignored = [f"<#{cid}>" for cid in cfg["ignored"] if guild.get_channel(cid)]

        embed = discord.Embed(
            title="🛡️ 防刷頻設定",
            color=discord.Color.green() if cfg["enabled"] else discord.Color.red(),
        )
        embed.add_field(name="狀態", value="✅ 已開啟" if cfg["enabled"] else "❌ 已關閉")
        embed.add_field(name="禁言身分組", value=role.mention if role else "未設定")
        embed.add_field(name="重複訊息門檻", value=f"超過 `{cfg['repeat']}` 則", inline=False)
        embed.add_field(name="不同表情符號門檻", value=f"超過 `{cfg['emoji']}` 種", inline=False)
        embed.add_field(
            name="警告後刪除刷頻訊息", value="✅ 是" if cfg["delete_spam"] else "❌ 否", inline=False
        )
        embed.add_field(name="忽略頻道", value="、".join(ignored) or "無", inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @antispam.autocomplete("mode")
    async def antispam_mode_autocomplete(
        self, interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        enabled = self.config(interaction.guild_id)["enabled"]
        state = "已開啟" if enabled else "已關閉"
        return [
            app_commands.Choice(name=f"開啟（目前：{state}）", value="on"),
            app_commands.Choice(name=f"關閉（目前：{state}）", value="off"),
        ]

    @app_commands.command(
        name="antispam_ignore",
        description="指定頻道不檢查防刷頻",
    )
    @app_commands.rename(channel="頻道")
    @app_commands.describe(channel="要忽略的頻道")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def antispam_ignore(
        self,
        interaction: discord.Interaction,
        channel: discord.abc.GuildChannel,
    ):
        cfg = self.config(interaction.guild_id)
        if channel.id in cfg["ignored"]:
            await interaction.response.send_message(
                f"❌ {channel.mention} 已經在忽略名單裡。", ephemeral=True
            )
            return
        cfg["ignored"].append(channel.id)
        self.save_data()
        await interaction.response.send_message(
            f"✅ 防刷頻將忽略 {channel.mention}。", ephemeral=True
        )

    @app_commands.command(
        name="antispam_unignore",
        description="取消忽略頻道，讓防刷頻重新檢查",
    )
    @app_commands.rename(channel="頻道")
    @app_commands.describe(channel="要取消忽略的頻道")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def antispam_unignore(
        self,
        interaction: discord.Interaction,
        channel: discord.abc.GuildChannel,
    ):
        cfg = self.config(interaction.guild_id)
        if channel.id not in cfg["ignored"]:
            await interaction.response.send_message(
                f"❌ {channel.mention} 不在忽略名單裡。", ephemeral=True
            )
            return
        cfg["ignored"].remove(channel.id)
        self.save_data()
        await interaction.response.send_message(
            f"✅ 防刷頻會重新檢查 {channel.mention}。", ephemeral=True
        )

    @app_commands.command(
        name="antispam_unmute",
        description="提前解除防刷頻的禁言",
    )
    @app_commands.rename(member="成員", reset_points="清除點數")
    @app_commands.describe(
        member="要解除禁言的成員",
        reset_points="是否一併清除該成員的累計點數（預設不清除）",
    )
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def antispam_unmute(
        self,
        interaction: discord.Interaction,
        member: discord.Member,
        reset_points: bool = False,
    ):
        guild = interaction.guild
        cfg = self.config(guild.id)
        uid = str(member.id)
        role = guild.get_role(cfg["mute_role_id"] or 0)

        is_muted = uid in cfg["mutes"] or (role is not None and role in member.roles)
        if not is_muted and not reset_points:
            await interaction.response.send_message(
                f"❌ {member.mention} 目前沒有被防刷頻禁言。", ephemeral=True
            )
            return

        if role is not None and role in member.roles:
            try:
                await member.remove_roles(role, reason=f"{interaction.user} 手動解除防刷頻禁言")
            except discord.HTTPException:
                await interaction.response.send_message(
                    f"❌ 無法移除 {member.mention} 的禁言身分組，請確認 bot 的身分組高於 {role.mention}。",
                    ephemeral=True,
                )
                return

        cfg["mutes"].pop(uid, None)
        self.warns.pop((guild.id, member.id), None)
        if reset_points:
            cfg["points"].pop(uid, None)
        self.save_data()

        text = f"🔊 已解除 {member.mention} 的禁言。"
        if reset_points:
            text += "累計點數已清除。"
        else:
            text += f"累計點數維持 `{cfg['points'].get(uid, 0)}/{MAX_POINTS}`。"
        await interaction.response.send_message(text, ephemeral=True)

    # ==================== 偵測 ====================

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.guild is None or message.author.bot:
            return
        if not isinstance(message.author, discord.Member):
            return

        cfg = self.config(message.guild.id)
        if not cfg["enabled"] or message.channel.id in cfg["ignored"]:
            return

        # 管理員／能管理訊息的人不檢查
        perms = message.author.guild_permissions
        if perms.administrator or perms.manage_messages:
            return

        role = message.guild.get_role(cfg["mute_role_id"] or 0)
        if role is None or role in message.author.roles:
            return  # 沒設定身分組，或已經被禁言

        key = (message.guild.id, message.author.id)
        now = time.monotonic()

        # 1. 重複訊息
        content = message.content.strip()
        if content:
            state = self.repeats.get(key)
            if state and state["content"] == content and now - state["time"] <= REPEAT_WINDOW:
                state["count"] += 1
                state["time"] = now
                state["messages"].append(message)
            else:
                state = {"content": content, "count": 1, "time": now, "messages": [message]}
                self.repeats[key] = state

            if state["count"] > cfg["repeat"]:
                self.repeats.pop(key, None)
                await self.warn(
                    message, role, f"重複傳送相同訊息超過 {cfg['repeat']} 則", state["messages"]
                )
                return
        else:
            self.repeats.pop(key, None)

        # 2. 不同表情符號
        found = set(CUSTOM_EMOJI.findall(message.content)) | set(
            UNICODE_EMOJI.findall(message.content)
        )
        if found:
            history = self.emojis.setdefault(key, deque())
            history.append((now, found, message))
            while history and now - history[0][0] > EMOJI_WINDOW:
                history.popleft()
            distinct = set().union(*(emojis for _, emojis, _ in history))

            if len(distinct) > cfg["emoji"]:
                self.emojis.pop(key, None)
                await self.warn(
                    message,
                    role,
                    f"{EMOJI_WINDOW} 秒內使用超過 {cfg['emoji']} 種不同表情符號",
                    [m for _, _, m in history],
                )

    async def warn(
        self,
        message: discord.Message,
        role: discord.Role,
        reason: str,
        spam_messages: list[discord.Message],
    ):
        # 先送出警告（或禁言通知），再刪除刷頻訊息
        await self.issue_warning(message, role, reason)

        if self.config(message.guild.id)["delete_spam"]:
            await self.delete_spam(spam_messages)

    @staticmethod
    async def delete_spam(spam_messages: list[discord.Message]):
        # 依頻道分組，用批次刪除（一次 API 請求），避免逐則刪除被 Discord 限速
        by_channel: dict[int, list[discord.Message]] = {}
        for spam in spam_messages:
            by_channel.setdefault(spam.channel.id, []).append(spam)

        for messages in by_channel.values():
            channel = messages[0].channel
            try:
                if len(messages) == 1:
                    await messages[0].delete()
                else:
                    # delete_messages 一次最多 100 則
                    for i in range(0, len(messages), 100):
                        chunk = messages[i : i + 100]
                        if len(chunk) == 1:
                            await chunk[0].delete()
                        else:
                            await channel.delete_messages(chunk)
            except discord.HTTPException:
                pass  # 已被刪除或沒有「管理訊息」權限

    async def issue_warning(self, message: discord.Message, role: discord.Role, reason: str):
        member = message.author
        key = (message.guild.id, member.id)
        self.warns[key] = self.warns.get(key, 0) + 1
        count = self.warns[key]

        if count < WARN_LIMIT:
            await self.safe_send(
                message.channel,
                f"⚠️ {member.mention} 請勿刷頻（{reason}）。警告 `{count}/{WARN_LIMIT}`",
            )
            return

        # 警告滿三次 → 禁言並計點
        self.warns.pop(key, None)
        cfg = self.config(message.guild.id)
        uid = str(member.id)
        points = min(cfg["points"].get(uid, 0) + 1, MAX_POINTS)
        cfg["points"][uid] = points
        seconds = MUTE_SECONDS[points]

        try:
            await member.add_roles(role, reason=f"防刷頻：警告 {WARN_LIMIT} 次（第 {points} 點）")
        except discord.HTTPException:
            await self.safe_send(
                message.channel,
                f"❌ 無法替 {member.mention} 套用禁言身分組，請確認 bot 的身分組高於 {role.mention}。",
            )
            self.save_data()
            return

        cfg["mutes"][uid] = time.time() + seconds
        self.save_data()
        await self.safe_send(
            message.channel,
            f"🔇 {member.mention} 警告已滿 {WARN_LIMIT} 次，禁言 **{MUTE_TEXT[points]}**"
            f"（累計 `{points}/{MAX_POINTS}` 點）。",
        )

    # ==================== 自動解除禁言 ====================

    @tasks.loop(seconds=30)
    async def check_mutes(self):
        now = time.time()
        changed = False
        for guild_id, cfg in self.data.items():
            expired = [uid for uid, until in cfg.get("mutes", {}).items() if until <= now]
            if not expired:
                continue

            guild = self.bot.get_guild(int(guild_id))
            if guild is None:
                continue
            role = guild.get_role(cfg.get("mute_role_id") or 0)

            for uid in expired:
                member = guild.get_member(int(uid))
                if member and role and role in member.roles:
                    try:
                        await member.remove_roles(role, reason="防刷頻：禁言時間結束")
                    except discord.HTTPException:
                        continue  # 下一輪再試
                cfg["mutes"].pop(uid, None)
                changed = True

        if changed:
            self.save_data()

    @check_mutes.before_loop
    async def before_check_mutes(self):
        await self.bot.wait_until_ready()

    # ==================== 工具函式 ====================

    @staticmethod
    def check_role(guild: discord.Guild, role: discord.Role) -> str | None:
        if role.is_default():
            return "❌ 不能使用 @everyone 當禁言身分組。"
        if role.managed:
            return "❌ 這個身分組是由整合／bot 管理的，無法手動套用。"
        if role >= guild.me.top_role:
            return f"❌ bot 的身分組位置必須高於 {role.mention}，請先在伺服器設定調整順序。"
        return None

    @staticmethod
    async def safe_send(channel: discord.abc.Messageable, text: str):
        try:
            await channel.send(text, delete_after=30)
        except discord.HTTPException:
            pass


async def setup(bot: commands.Bot):
    await bot.add_cog(AntiSpam(bot))
