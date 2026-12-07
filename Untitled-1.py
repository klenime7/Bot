git add .
git commit -m "first version"
import aiohttp

WEATHER_CODES = {
    0: "☀️ 晴朗", 1: "🌤️ 大致晴朗", 2: "⛅ 多雲", 3: "☁️ 陰天",
    45: "🌫️ 霧", 48: "🌫️ 霧凇",
    51: "🌦️ 毛毛雨", 53: "🌦️ 毛毛雨", 55: "🌦️ 毛毛雨",
    61: "🌧️ 小雨", 63: "🌧️ 中雨", 65: "🌧️ 大雨",
    80: "🌧️ 陣雨", 81: "🌧️ 陣雨", 82: "⛈️ 強陣雨",
    95: "⛈️ 雷雨", 96: "⛈️ 雷雨冰雹", 99: "⛈️ 雷雨冰雹",
}

@client.tree.command(name="weather", description="查詢天氣")
@app_commands.describe(city="城市名稱，例如 台北、Tokyo")
async def weather(i: discord.Interaction, city: str):
    await i.response.defer()
    async with aiohttp.ClientSession() as s:
        # 1. 地名 → 經緯度
        async with s.get("https://geocoding-api.open-meteo.com/v1/search",
                         params={"name": city, "count": 1, "language": "zh"}) as r:
            geo = await r.json()
        if not geo.get("results"):
            await i.followup.send(f"找不到「{city}」")
            return
        p = geo["results"][0]

        # 2. 經緯度 → 天氣
        async with s.get("https://api.open-meteo.com/v1/forecast", params={
            "latitude": p["latitude"],
            "longitude": p["longitude"],
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "timezone": "auto",
            "forecast_days": 1,
        }) as r:
            w = await r.json()

    c, d = w["current"], w["daily"]
    embed = discord.Embed(
        title=f"{p['name']}（{p.get('country', '')}）天氣",
        description=WEATHER_CODES.get(c["weather_code"], "未知"),
        color=0x3498db,
    )
    embed.add_field(name="🌡️ 目前氣溫", value=f"{c['temperature_2m']}°C（體感 {c['apparent_temperature']}°C）")
    embed.add_field(name="💧 濕度", value=f"{c['relative_humidity_2m']}%")
    embed.add_field(name="💨 風速", value=f"{c['wind_speed_10m']} km/h")
    embed.add_field(name="📈 今日高低溫", value=f"{d['temperature_2m_min'][0]}° ~ {d['temperature_2m_max'][0]}°C")
    embed.add_field(name="☔ 降雨機率", value=f"{d['precipitation_probability_max'][0]}%")
    await i.followup.send(embed=embed)
    git push origin Jeremy123199