"""
自動建立語音房（Join to Create）

用法：
    /createchatroom 指定語音房:<語音頻道> 建立語音房的類別:<類別> 建立語音房格式:<命名格式>

    有人加入「指定語音房」時，bot 會在「建立語音房的類別」底下
    依照「建立語音房格式」建立一個新語音房，並把那個人移進去。
    新語音房沒人之後會自動刪除。

命名格式可以使用的代號：
    {user}   → 加入者的暱稱
    {count}  → 目前是第幾間自動建立的語音房
    例如："{user} 的房間"、"讀書房 #{count}"
"""

import json
from datetime import timedelta
from pathlib import Path

import discord
from discord import app_commands
from discord.ext import commands

DATA_FILE = Path("data/voice_rooms.json")


class VoiceRoom(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.data = self.load_data()

    # ==================== 資料存取 ====================
    # 資料格式：
    # {
    #   "triggers": { "指定語音房ID": {"category_id": 類別ID, "format": "命名格式"} },
    #   "temp_channels": [自動建立的語音房ID, ...]
    # }

    def load_data(self) -> dict:
        if DATA_FILE.exists():
            with DATA_FILE.open("r", encoding="utf-8") as f:
                return json.load(f)
        return {"triggers": {}, "temp_channels": []}

    def save_data(self):
        DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
        with DATA_FILE.open("w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)

    # ==================== 指令 ====================

    @app_commands.command(
        name="createchatroom",
        description="設定指定語音房：有人加入時，自動建立新的語音房",
    )
    @app_commands.rename(
        trigger="指定語音房",
        category="建立語音房的類別",
        name_format="建立語音房格式",
    )
    @app_commands.describe(
        trigger="加入這個語音房就會自動建立新房間",
        category="新語音房要放在哪個類別底下",
        name_format="新語音房的名稱，可用 {user}（暱稱）、{count}（編號）",
    )
    @app_commands.default_permissions(manage_channels=True)  # 只有能管理頻道的人看得到
    @app_commands.guild_only()
    async def create_chat_room(
        self,
        interaction: discord.Interaction,
        trigger: discord.VoiceChannel,
        category: discord.CategoryChannel,
        name_format: str,
    ):
        self.data["triggers"][str(trigger.id)] = {
            "category_id": category.id,
            "format": name_format,
        }
        self.save_data()

        # 預覽命名結果
        preview = self.format_name(name_format, interaction.user.display_name, 1)

        embed = discord.Embed(title="✅ 自動語音房設定完成", color=discord.Color.green())
        embed.add_field(name="指定語音房", value=trigger.mention, inline=False)
        embed.add_field(name="建立語音房的類別", value=category.name, inline=False)
        embed.add_field(name="建立語音房格式", value=f"`{name_format}`", inline=False)
        embed.add_field(name="命名預覽", value=preview, inline=False)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @app_commands.command(
        name="removechatroom",
        description="取消某個語音房的自動建立設定",
    )
    @app_commands.rename(trigger="指定語音房")
    @app_commands.describe(trigger="要取消設定的語音房")
    @app_commands.default_permissions(manage_channels=True)
    @app_commands.guild_only()
    async def remove_chat_room(
        self,
        interaction: discord.Interaction,
        trigger: discord.VoiceChannel,
    ):
        if self.data["triggers"].pop(str(trigger.id), None) is None:
            await interaction.response.send_message(
                f"❌ {trigger.mention} 沒有設定自動建立語音房。", ephemeral=True
            )
            return

        self.save_data()
        await interaction.response.send_message(
            f"🗑️ 已取消 {trigger.mention} 的自動建立語音房設定。", ephemeral=True
        )

    @app_commands.command(
        name="serverinformation",
        description="查看伺服器資訊",
    )
    @app_commands.rename(hidden="隱藏模式")
    @app_commands.describe(hidden="是否以隱藏模式查看（只有你看得到）")
    @app_commands.guild_only()
    async def server_information(
        self,
        interaction: discord.Interaction,
        hidden: bool = False,
    ):
        guild = interaction.guild
        ping = round(self.bot.latency * 1000)

        embed = discord.Embed(
            title=f"📊 {guild.name} 伺服器資訊",
            description=(
                f"伺服器人數:`{guild.member_count}`,\n"
                f"伺服器頻道數:`{len(guild.channels)}`,\n"
                f"身分組數量:`{len(guild.roles)}`,\n"
                f"伺服器延遲:`{ping} ms`"
            ),
            color=discord.Color.blue(),
        )
        await interaction.response.send_message(embed=embed, ephemeral=hidden)

    @app_commands.command(
        name="rolecheck",
        description="查看特定身分組的人數",
    )
    @app_commands.rename(role="身分組", hidden="隱藏模式")
    @app_commands.describe(
        role="要查看人數的身分組",
        hidden="是否以隱藏模式查看（只有你看得到）",
    )
    @app_commands.guild_only()
    async def role_check(
        self,
        interaction: discord.Interaction,
        role: discord.Role,
        hidden: bool = False,
    ):
        # 確保成員快取完整，role.members 才會準確
        guild = interaction.guild
        if not guild.chunked:
            await interaction.response.defer(ephemeral=hidden)
            await guild.chunk()
            send = interaction.followup.send
            kwargs = {}
        else:
            send = interaction.response.send_message
            kwargs = {"ephemeral": hidden}

        embed = discord.Embed(
            title="🔎 身分組人數",
            description=f"{role.mention} 目前有 `{len(role.members)}` 人",
            color=role.color if role.color.value else discord.Color.blue(),
        )
        await send(embed=embed, **kwargs)

    @app_commands.command(
        name="purge",
        description="批量刪除指定頻道的訊息",
    )
    @app_commands.rename(channel="頻道", amount="數量", user="使用者")
    @app_commands.describe(
        channel="要刪除訊息的頻道",
        amount="要刪除幾則（1～500）",
        user="只刪除這位使用者的訊息（不填就不分使用者）",
    )
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.guild_only()
    async def purge(
        self,
        interaction: discord.Interaction,
        channel: discord.TextChannel | discord.VoiceChannel | discord.Thread,
        amount: app_commands.Range[int, 1, 500],
        user: discord.User | None = None,
    ):
        # 指令的使用者和 bot 都要在「目標頻道」有權限
        if not channel.permissions_for(interaction.user).manage_messages:
            await interaction.response.send_message(
                f"❌ 你在 {channel.mention} 沒有「管理訊息」權限。", ephemeral=True
            )
            return
        perms = channel.permissions_for(interaction.guild.me)
        if not (perms.view_channel and perms.read_message_history and perms.manage_messages):
            await interaction.response.send_message(
                f"❌ bot 在 {channel.mention} 需要「檢視頻道」、「讀取訊息歷史」、「管理訊息」權限。",
                ephemeral=True,
            )
            return

        await interaction.response.defer(ephemeral=True)

        # Discord 只能批量刪除 14 天內的訊息
        cutoff = discord.utils.utcnow() - timedelta(days=14) + timedelta(minutes=5)
        deleted = 0

        try:
            # 先找出要刪的訊息（指定使用者時，最多往回搜尋 5000 則）
            targets = []
            async for message in channel.history(limit=5000):
                if message.created_at < cutoff:
                    break
                if user is None or message.author.id == user.id:
                    targets.append(message)
                    if len(targets) >= amount:
                        break

            for i in range(0, len(targets), 100):
                chunk = targets[i : i + 100]
                await channel.delete_messages(
                    chunk, reason=f"{interaction.user} 使用 /purge"
                )
                deleted += len(chunk)
        except discord.HTTPException as error:
            await interaction.followup.send(
                f"❌ 刪除時發生錯誤，已刪除 `{deleted}` 則。（{error.text}）", ephemeral=True
            )
            return

        target_text = f" {user.mention} 的" if user else ""
        text = f"🧹 已刪除 {channel.mention} 中{target_text} `{deleted}` 則訊息。"
        if deleted < amount:
            text += f"{chr(10)}（要求 `{amount}` 則，但可刪除的只有這些：超過 14 天的訊息無法批量刪除）"
        await interaction.followup.send(text, ephemeral=True)

    # ==================== 事件監聽 ====================

    @commands.Cog.listener()
    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ):
        # 1. 加入指定語音房 → 建立新語音房
        if after.channel and str(after.channel.id) in self.data["triggers"]:
            await self.create_room(member, after.channel)

        # 2. 離開自動建立的語音房，且房間沒人了 → 刪除
        if (
            before.channel
            and before.channel.id in self.data["temp_channels"]
            and len(before.channel.members) == 0
        ):
            await self.delete_room(before.channel)

    @commands.Cog.listener()
    async def on_ready(self):
        # bot 重開時，清掉關機期間已經沒人的自動語音房
        for channel_id in list(self.data["temp_channels"]):
            channel = self.bot.get_channel(channel_id)
            if channel is None:
                self.data["temp_channels"].remove(channel_id)
            elif isinstance(channel, discord.VoiceChannel) and len(channel.members) == 0:
                await self.delete_room(channel)
        self.save_data()

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel):
        # 指定語音房被手動刪掉時，一併移除設定
        changed = False
        if self.data["triggers"].pop(str(channel.id), None) is not None:
            changed = True
        if channel.id in self.data["temp_channels"]:
            self.data["temp_channels"].remove(channel.id)
            changed = True
        if changed:
            self.save_data()

    # ==================== 工具函式 ====================

    @staticmethod
    def format_name(name_format: str, user_name: str, count: int) -> str:
        name = name_format.replace("{user}", user_name).replace("{count}", str(count))
        return name[:100]  # Discord 頻道名稱上限 100 字

    async def create_room(self, member: discord.Member, trigger: discord.VoiceChannel):
        config = self.data["triggers"][str(trigger.id)]
        guild = member.guild

        # 找類別，找不到（被刪掉）就放在指定語音房所在的類別
        category = guild.get_channel(config["category_id"])
        if not isinstance(category, discord.CategoryChannel):
            category = trigger.category

        # 計算目前這個伺服器有幾間自動語音房
        count = sum(1 for cid in self.data["temp_channels"] if guild.get_channel(cid)) + 1
        name = self.format_name(config["format"], member.display_name, count)

        try:
            new_channel = await guild.create_voice_channel(
                name=name,
                category=category,
                reason=f"{member} 加入了 {trigger.name}，自動建立語音房",
            )
        except discord.Forbidden:
            print(f"[VoiceRoom] 沒有「管理頻道」權限，無法在 {guild.name} 建立語音房")
            return

        self.data["temp_channels"].append(new_channel.id)
        self.save_data()

        try:
            await member.move_to(new_channel)
        except discord.HTTPException:
            # 移動失敗（例如成員已經離開），把剛建的空房間刪掉
            await self.delete_room(new_channel)

    async def delete_room(self, channel: discord.VoiceChannel):
        try:
            await channel.delete(reason="自動建立的語音房已經沒人")
        except discord.NotFound:
            pass  # 已經被刪掉了
        except discord.Forbidden:
            print(f"[VoiceRoom] 沒有權限刪除語音房 {channel.name}")
            return

        if channel.id in self.data["temp_channels"]:
            self.data["temp_channels"].remove(channel.id)
            self.save_data()


async def setup(bot: commands.Bot):
    await bot.add_cog(VoiceRoom(bot))