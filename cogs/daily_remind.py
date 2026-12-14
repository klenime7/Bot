"""個人待辦清單與自訂時間提醒。"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import discord
from discord import app_commands
from discord.ext import commands, tasks

DATA_FILE = Path("data/todos.json")
TAIPEI = timezone(timedelta(hours=8), name="Asia/Taipei")
RETRY_INTERVAL_SECONDS = 60 * 60
CLOCK_FORMATS = (
    "%Y",
    "%Y-%m",
    "%Y-%m-%d",
    "%Y-%m-%d %H",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d %H:%M:%S",
)


def parse_clock(value: str) -> datetime:
    value = value.strip().replace("T", " ")
    for clock_format in CLOCK_FORMATS:
        try:
            return datetime.strptime(value, clock_format).replace(tzinfo=TAIPEI)
        except ValueError:
            continue
    raise ValueError("clock 格式不正確")


class DailyRemind(commands.Cog):
    daily = app_commands.Group(name="daily", description="管理待辦事項與提醒")

    def __init__(self, bot: commands.Bot):
        self.bot = bot
        self.data = self.load_data()

    async def cog_load(self):
        self.check_reminders.start()

    async def cog_unload(self):
        self.check_reminders.cancel()

    def load_data(self) -> dict:
        if DATA_FILE.exists():
            with DATA_FILE.open("r", encoding="utf-8") as file:
                return json.load(file)
        return {}

    def save_data(self):
        DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
        with DATA_FILE.open("w", encoding="utf-8") as file:
            json.dump(self.data, file, ensure_ascii=False, indent=2)

    def user_todos(self, user_id: int) -> list[dict]:
        return self.data.setdefault(str(user_id), [])

    @daily.command(name="remind", description="新增待辦事項與提醒時間")
    @app_commands.describe(
        thing="待辦事項（最多 100 字）",
        clock=(
            "台灣時間：YYYY、YYYY-MM、YYYY-MM-DD 或加上 HH[:MM[:SS]]；"
            "缺少日期補 01，時間補 00"
        ),
    )
    async def todo_add(
        self,
        interaction: discord.Interaction,
        thing: app_commands.Range[str, 1, 100],
        clock: str,
    ):
        thing = thing.strip()
        if not thing:
            await interaction.response.send_message(
                "❌ 待辦事項不能只有空白。", ephemeral=True
            )
            return

        try:
            due_at = parse_clock(clock)
        except ValueError:
            await interaction.response.send_message(
                "❌ 時間格式不正確。可使用 `YYYY`、`YYYY-MM`、`YYYY-MM-DD`，"
                "或加上小時、分鐘、秒（台灣時間）。",
                ephemeral=True,
            )
            return

        if due_at <= datetime.now(TAIPEI):
            await interaction.response.send_message(
                "❌ 提醒時間必須是未來時間。", ephemeral=True
            )
            return

        todos = self.user_todos(interaction.user.id)
        todo_id = uuid4().hex[:8]
        while any(todo["id"] == todo_id for todo in todos):
            todo_id = uuid4().hex[:8]

        todos.append(
            {
                "id": todo_id,
                "title": thing,
                "due_at": due_at.isoformat(),
                "completed": False,
                "notified": False,
            }
        )
        self.save_data()
        await interaction.response.send_message(
            f"✅ 已新增待辦 **{thing}**\n"
            f"提醒時間：{due_at:%Y-%m-%d %H:%M:%S}（台灣時間）\n"
            f"編號：`{todo_id}`",
            ephemeral=True,
        )

    @daily.command(name="list", description="查看自己的待辦事項")
    async def todo_list(self, interaction: discord.Interaction):
        todos = sorted(
            self.user_todos(interaction.user.id),
            key=lambda todo: todo["due_at"],
        )
        if not todos:
            await interaction.response.send_message(
                "目前沒有待辦事項。使用 `/daily remind` 新增一筆。",
                ephemeral=True,
            )
            return

        embed = discord.Embed(title="📅 我的待辦事項", color=discord.Color.blurple())
        for todo in todos[:10]:
            due_at = datetime.fromisoformat(todo["due_at"]).astimezone(TAIPEI)
            status = "✅ 已完成" if todo["completed"] else "⏳ 未完成"
            embed.add_field(
                name=f"{status}｜{todo['title'][:240]}",
                value=(
                    f"提醒：{due_at:%Y-%m-%d %H:%M:%S}（台灣時間）"
                    f"　編號：`{todo['id']}`"
                ),
                inline=False,
            )
        if len(todos) > 10:
            embed.set_footer(text=f"只顯示前 10 筆，共 {len(todos)} 筆")

        await interaction.response.send_message(embed=embed, ephemeral=True)

    @daily.command(name="done", description="將待辦事項標記為完成")
    @app_commands.rename(todo_id="編號")
    @app_commands.describe(todo_id="從 /daily list 取得的待辦編號")
    async def todo_done(self, interaction: discord.Interaction, todo_id: str):
        todo = next(
            (
                item
                for item in self.user_todos(interaction.user.id)
                if item["id"] == todo_id.strip()
            ),
            None,
        )
        if todo is None:
            await interaction.response.send_message(
                "❌ 找不到這筆待辦，請用 `/daily list` 確認編號。",
                ephemeral=True,
            )
            return
        if todo["completed"]:
            await interaction.response.send_message(
                "這筆待辦已經完成了。", ephemeral=True
            )
            return

        todo["completed"] = True
        self.save_data()
        await interaction.response.send_message(
            f"✅ 已完成：**{todo['title']}**", ephemeral=True
        )

    @daily.command(name="delete", description="刪除一筆待辦事項")
    @app_commands.rename(todo_id="編號")
    @app_commands.describe(todo_id="從 /daily list 取得的待辦編號")
    async def todo_delete(self, interaction: discord.Interaction, todo_id: str):
        todos = self.user_todos(interaction.user.id)
        todo = next(
            (item for item in todos if item["id"] == todo_id.strip()),
            None,
        )
        if todo is None:
            await interaction.response.send_message(
                "❌ 找不到這筆待辦，請用 `/daily list` 確認編號。",
                ephemeral=True,
            )
            return

        todos.remove(todo)
        self.save_data()
        await interaction.response.send_message(
            f"🗑️ 已刪除：**{todo['title']}**", ephemeral=True
        )

    @tasks.loop(seconds=1)
    async def check_reminders(self):
        now = datetime.now(TAIPEI)
        for user_id, todos in self.data.items():
            for todo in todos:
                if todo["completed"] or todo["notified"]:
                    continue

                due_at = datetime.fromisoformat(todo["due_at"])
                if due_at > now:
                    continue

                last_attempt = todo.get("last_attempt")
                if last_attempt:
                    attempted_at = datetime.fromisoformat(last_attempt)
                    if (now - attempted_at).total_seconds() < RETRY_INTERVAL_SECONDS:
                        continue

                user = self.bot.get_user(int(user_id))
                try:
                    if user is None:
                        user = await self.bot.fetch_user(int(user_id))
                    await user.send(
                        f"⏰ 待辦提醒：**{todo['title']}**\n"
                        f"原定時間：{due_at.astimezone(TAIPEI):%Y-%m-%d %H:%M:%S}"
                        "（台灣時間）\n"
                        f"編號：`{todo['id']}`"
                    )
                except discord.HTTPException as error:
                    todo["last_attempt"] = now.isoformat()
                    self.save_data()
                    print(f"[Todo] 無法傳送提醒給使用者 {user_id}：{error}")
                    continue

                todo["notified"] = True
                self.save_data()

    @check_reminders.before_loop
    async def before_check_reminders(self):
        await self.bot.wait_until_ready()


async def setup(bot: commands.Bot):
    await bot.add_cog(DailyRemind(bot))