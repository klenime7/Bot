"""城市天氣查詢指令。"""

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands 

ALIAS = {
    "台北": "Taipei", "臺北": "Taipei",
    "新北": "New Taipei",
    "桃園": "Taoyuan",
    "新竹": "Hsinchu",
    "台中": "Taichung", "臺中": "Taichung",
    "彰化": "Changhua",
    "嘉義": "Chiayi",
    "台南": "Tainan", "臺南": "Tainan",
    "高雄": "Kaohsiung",
    "花蓮": "Hualien",
    "台東": "Taitung", "臺東": "Taitung",
}

WEATHER_CODES = {
    0: "☀️ 晴朗", 1: "🌤️ 大致晴朗", 2: "⛅ 多雲", 3: "☁️ 陰天",
    45: "🌫️ 霧", 48: "🌫️ 霧凇",
    51: "🌦️ 毛毛雨", 53: "🌦️ 毛毛雨", 55: "🌦️ 毛毛雨",
    61: "🌧️ 小雨", 63: "🌧️ 中雨", 65: "🌧️ 大雨",
    80: "🌧️ 陣雨", 81: "🌧️ 陣雨", 82: "⛈️ 強陣雨",
    95: "⛈️ 雷雨", 96: "⛈️ 雷雨冰雹", 99: "⛈️ 雷雨冰雹",
}


class Weather(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="weather", description="查詢天氣")
    @app_commands.describe(city="城市名稱，例如 台北、Tokyo")
    async def weather(self, interaction: discord.Interaction, city: str):
        await interaction.response.defer()

        search_city = ALIAS.get(city.strip(), city.strip())
        print(f"輸入：{city} → 查詢：{search_city}")

        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": search_city, "count": 1, "language": "zh"},
            ) as response:
                response.raise_for_status()
                geo = await response.json()

            if not geo.get("results"):
                await interaction.followup.send(f"找不到「{city}」")
                return

            place = geo["results"][0]
            async with session.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": place["latitude"],
                    "longitude": place["longitude"],
                    "current": (
                        "temperature_2m,apparent_temperature,"
                        "relative_humidity_2m,weather_code,wind_speed_10m"
                    ),
                    "daily": (
                        "temperature_2m_max,temperature_2m_min,"
                        "precipitation_probability_max"
                    ),
                    "timezone": "auto",
                    "forecast_days": 1,
                },
            ) as response:
                response.raise_for_status()
                forecast = await response.json()

        current, daily = forecast["current"], forecast["daily"]
        embed = discord.Embed(
            title=f"{place['name']}（{place.get('country', '')}）天氣",
            description=WEATHER_CODES.get(current["weather_code"], "未知"),
            color=0x3498DB,
        )
        embed.add_field(
            name="🌡️ 目前氣溫",
            value=(
                f"{current['temperature_2m']}°C"
                f"（體感 {current['apparent_temperature']}°C）"
            ),
        )
        embed.add_field(name="💧 濕度", value=f"{current['relative_humidity_2m']}%")
        embed.add_field(name="💨 風速", value=f"{current['wind_speed_10m']} km/h")
        embed.add_field(
            name="📈 今日高低溫",
            value=f"{daily['temperature_2m_min'][0]}° ~ {daily['temperature_2m_max'][0]}°C",
        )
        embed.add_field(
            name="☔ 降雨機率",
            value=f"{daily['precipitation_probability_max'][0]}%",
        )
        await interaction.followup.send(embed=embed)


async def setup(bot: commands.Bot):
    await bot.add_cog(Weather(bot))
