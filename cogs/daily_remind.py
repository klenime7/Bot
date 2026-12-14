"""個人待辦清單與自訂時間提醒。"""

import asyncio
import json
from calendar import monthrange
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


class ReminderFieldSelect(discord.ui.Select):
    def __init__(
        self,
        form: "ReminderCreationView",
        field: str,
        label: str,
        options: list[discord.SelectOption],
        row: int,
    ):
        self.form = form
        self.field = field
        super().__init__(
            placeholder=label,
            options=options,
            min_values=1,
            max_values=1,
            row=row,
        )

    async def callback(self, interaction: discord.Interaction):
        await self.form.update_field(interaction, self.field, self.values[0])


class ReminderActionButton(discord.ui.Button):
    def __init__(
        self,
        form: "ReminderCreationView",
        label: str,
        action: str,
        row: int,
        style: discord.ButtonStyle = discord.ButtonStyle.secondary,
        disabled: bool = False,
    ):
        self.form = form
        self.action = action
        super().__init__(label=label, style=style, row=row, disabled=disabled)

    async def callback(self, interaction: discord.Interaction):
        await self.form.handle_action(interaction, self.action)


class ReminderTitleModal(discord.ui.Modal, title="新增提醒"):
    thing = discord.ui.TextInput(
        label="提醒事項",
        placeholder="輸入要提醒自己的事項",
        max_length=100,
    )

    def __init__(self, cog: "DailyRemind", user_id: int):
        super().__init__()
        self.cog = cog
        self.user_id = user_id

    async def on_submit(self, interaction: discord.Interaction):
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                "❌ 這不是你的提醒設定視窗。", ephemeral=True
            )
            return

        thing = str(self.thing).strip()
        if not thing:
            await interaction.response.send_message(
                "❌ 提醒事項不能只有空白。", ephemeral=True
            )
            return

        view = ReminderCreationView(self.cog, self.user_id, thing)
        now = datetime.now(TAIPEI)
        view.normalize_selection(now)
        view.rebuild_components(now)
        await interaction.response.send_message(
            embed=view.make_embed(now), view=view, ephemeral=True
        )
        view.start_refresh(interaction)


class ReminderCreationView(discord.ui.View):
    def __init__(self, cog: "DailyRemind", user_id: int, thing: str):
        super().__init__(timeout=15 * 60)
        self.cog = cog
        self.user_id = user_id
        self.thing = thing
        self.stage = "date"
        self.year = 0
        self.month = 1
        self.day = 1
        self.hour = 0
        self.minute = 0
        self.minute_page = -1
        self.refresh_interaction: discord.Interaction | None = None
        self.refresh_task: asyncio.Task | None = None

    def selected_time(self) -> datetime:
        return datetime(
            self.year,
            self.month,
            self.day,
            self.hour,
            self.minute,
            tzinfo=TAIPEI,
        )

    def normalize_selection(self, now: datetime):
        reset_time = False
        if self.year == 0:
            next_minute = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
            self.year = next_minute.year
            self.month = next_minute.month
            self.day = next_minute.day
            self.hour = next_minute.hour
            self.minute = next_minute.minute
            reset_time = True

        self.year = min(max(self.year, now.year), now.year + 24)
        min_month = now.month if self.year == now.year else 1
        self.month = min(max(self.month, min_month), 12)

        min_day = (
            now.day
            if self.year == now.year and self.month == now.month
            else 1
        )
        max_day = monthrange(self.year, self.month)[1]
        self.day = min(max(self.day, min_day), max_day)

        min_hour = (
            now.hour
            if self.year == now.year
            and self.month == now.month
            and self.day == now.day
            else 0
        )
        self.hour = min(max(self.hour, min_hour), 23)

        if self.selected_time() <= now:
            next_minute = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
            self.year = next_minute.year
            self.month = next_minute.month
            self.day = next_minute.day
            self.hour = next_minute.hour
            self.minute = next_minute.minute
            reset_time = True

        available_pages = self.available_minute_pages(now)
        selected_page = self.minute // 25
        if reset_time or self.minute_page not in available_pages:
            self.minute_page = (
                selected_page
                if selected_page in available_pages
                else available_pages[0]
            )

    def available_minute_pages(self, now: datetime) -> list[int]:
        return [
            page
            for page in range(3)
            if self.minute_options(now, page)
        ]

    def is_current_hour(self, now: datetime) -> bool:
        return (
            self.year == now.year
            and self.month == now.month
            and self.day == now.day
            and self.hour == now.hour
        )

    def minute_options(self, now: datetime, page: int) -> list[int]:
        start = page * 25
        end = min(start + 25, 60)
        values = list(range(start, end))
        if self.is_current_hour(now):
            values = [value for value in values if value > now.minute]
        return values

    def options(
        self, values: range | list[int], selected: int
    ) -> list[discord.SelectOption]:
        return [
            discord.SelectOption(
                label=f"{value:02d}",
                value=str(value),
                default=value == selected,
            )
            for value in values
        ]

    def rebuild_components(self, now: datetime):
        self.clear_items()
        if self.stage == "date":
            min_month = now.month if self.year == now.year else 1
            self.add_item(
                ReminderFieldSelect(
                    self,
                    "year",
                    "年",
                    self.options(range(now.year, now.year + 25), self.year),
                    row=0,
                )
            )
            self.add_item(
                ReminderFieldSelect(
                    self,
                    "month",
                    "月",
                    self.options(range(min_month, 13), self.month),
                    row=1,
                )
            )
            min_day = (
                now.day
                if self.year == now.year and self.month == now.month
                else 1
            )
            days = range(min_day, monthrange(self.year, self.month)[1] + 1)
            self.add_item(
                ReminderFieldSelect(
                    self, "day", "日", self.options(days, self.day), row=2
                )
            )
            self.add_item(
                ReminderActionButton(
                    self, "選擇時、分", "time", row=3, style=discord.ButtonStyle.primary
                )
            )
            return

        min_hour = (
            now.hour
            if self.year == now.year
            and self.month == now.month
            and self.day == now.day
            else 0
        )
        self.add_item(
            ReminderFieldSelect(
                self, "hour", "時", self.options(range(min_hour, 24), self.hour), row=0
            )
        )
        self.add_item(
            ReminderFieldSelect(
                self,
                "minute",
                "分",
                self.options(self.minute_options(now, self.minute_page), self.minute),
                row=1,
            )
        )
        pages = self.available_minute_pages(now)
        page_index = pages.index(self.minute_page)
        self.add_item(
            ReminderActionButton(
                self,
                "返回日期",
                "date",
                row=2,
            )
        )
        self.add_item(
            ReminderActionButton(
                self,
                "上一頁分鐘",
                "minute_prev",
                row=2,
                disabled=page_index == 0,
            )
        )
        self.add_item(
            ReminderActionButton(
                self,
                "下一頁分鐘",
                "minute_next",
                row=2,
                disabled=page_index == len(pages) - 1,
            )
        )
        self.add_item(
            ReminderActionButton(
                self,
                "建立提醒",
                "create",
                row=2,
                style=discord.ButtonStyle.success,
            )
        )

    def make_embed(self, now: datetime) -> discord.Embed:
        due_at = self.selected_time()
        embed = discord.Embed(
            title="新增個人提醒",
            description=(
                f"提醒事項：{self.thing}\n"
                f"提醒時間：\n"
                f"年：{due_at.year}　月：{due_at.month:02d}　"
                f"日：{due_at.day:02d}\n"
                f"時：{due_at.hour:02d}　分：{due_at.minute:02d}"
            ),
            color=discord.Color.blurple(),
        )
        embed.set_footer(
            text=f"台灣時間 · 選單每分鐘更新一次 · 更新時間 {now:%H:%M}"
        )
        return embed

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.user_id:
            await interaction.response.send_message(
                "❌ 這不是你的提醒設定視窗。", ephemeral=True
            )
            return False
        return True

    async def update_field(
        self, interaction: discord.Interaction, field: str, value: str
    ):
        setattr(self, field, int(value))
        if field == "hour":
            self.minute_page = self.minute // 25
        now = datetime.now(TAIPEI)
        self.normalize_selection(now)
        self.rebuild_components(now)
        await interaction.response.edit_message(
            embed=self.make_embed(now), view=self
        )

    async def handle_action(self, interaction: discord.Interaction, action: str):
        now = datetime.now(TAIPEI)
        self.normalize_selection(now)
        if action == "time":
            self.stage = "time"
        elif action == "date":
            self.stage = "date"
        elif action == "minute_prev":
            pages = self.available_minute_pages(now)
            self.minute_page = pages[max(0, pages.index(self.minute_page) - 1)]
        elif action == "minute_next":
            pages = self.available_minute_pages(now)
            self.minute_page = pages[
                min(len(pages) - 1, pages.index(self.minute_page) + 1)
            ]
        elif action == "create":
            due_at = self.selected_time()
            if due_at <= now:
                self.rebuild_components(now)
                await interaction.response.edit_message(
                    embed=self.make_embed(now), view=self
                )
                return

            todos = self.cog.user_todos(self.user_id)
            todo_id = uuid4().hex[:8]
            while any(todo["id"] == todo_id for todo in todos):
                todo_id = uuid4().hex[:8]

            todos.append(
                {
                    "id": todo_id,
                    "title": self.thing,
                    "due_at": due_at.isoformat(),
                    "completed": False,
                    "notified": False,
                }
            )
            self.cog.save_data()
            self.stop()
            if self.refresh_task is not None:
                self.refresh_task.cancel()
            await interaction.response.edit_message(
                content=(
                    f"✅ 已新增待辦 **{self.thing}**\n"
                    f"提醒時間：{due_at:%Y-%m-%d %H:%M}（台灣時間）\n"
                    f"編號：`{todo_id}`"
                ),
                embed=None,
                view=None,
            )
            return

        self.rebuild_components(now)
        await interaction.response.edit_message(
            embed=self.make_embed(now), view=self
        )

    def start_refresh(self, interaction: discord.Interaction):
        self.refresh_interaction = interaction
        self.refresh_task = asyncio.create_task(self.refresh_loop())

    async def refresh_loop(self):
        interaction = self.refresh_interaction
        if interaction is None:
            return
        while not self.is_finished():
            now = datetime.now(TAIPEI)
            await asyncio.sleep(60 - now.second)
            if self.is_finished():
                return
            now = datetime.now(TAIPEI)
            self.normalize_selection(now)
            self.rebuild_components(now)
            try:
                await interaction.edit_original_response(
                    embed=self.make_embed(now), view=self
                )
            except discord.HTTPException as error:
                print(f"[Todo] 無法更新提醒選單：{error}")
                self.stop()
                return

    async def on_timeout(self):
        if self.refresh_task is not None:
            self.refresh_task.cancel()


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
    async def todo_add(self, interaction: discord.Interaction):
        await interaction.response.send_modal(
            ReminderTitleModal(self, interaction.user.id)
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