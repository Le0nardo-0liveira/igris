"""Previsão do tempo (Open-Meteo, gratuito e sem chave).

Mostra um cartão rico no quadro e na ilha: temperatura grande, condição, máx/mín,
chuva, sensação e as próximas horas. Cache de 15 min por cidade.
"""
import time
from datetime import datetime

import requests

from jarvis import board, settings
from jarvis.tools import tool

_CODES = {
    0: "céu limpo", 1: "quase limpo", 2: "parcialmente nublado", 3: "nublado",
    45: "neblina", 48: "neblina", 51: "garoa fraca", 53: "garoa", 55: "garoa forte",
    56: "garoa congelante", 57: "garoa congelante", 61: "chuva fraca", 63: "chuva", 65: "chuva forte",
    66: "chuva congelante", 67: "chuva congelante", 71: "neve fraca", 73: "neve", 75: "neve forte",
    77: "neve", 80: "pancadas de chuva", 81: "pancadas de chuva", 82: "temporal",
    85: "neve", 86: "neve forte", 95: "trovoadas", 96: "trovoadas com granizo", 99: "trovoadas com granizo",
}
CACHE_S = 15 * 60
_cache: dict = {}


def icon(code: int, day: bool = True) -> str:
    if code == 0:
        return "☀️" if day else "🌙"
    if code in (1, 2):
        return "🌤️" if day else "☁️"
    if code == 3:
        return "☁️"
    if code in (45, 48):
        return "🌫️"
    if 51 <= code <= 57:
        return "🌦️"
    if 61 <= code <= 67 or 80 <= code <= 82:
        return "🌧️"
    if 71 <= code <= 77 or code in (85, 86):
        return "❄️"
    if code >= 95:
        return "⛈️"
    return "🌡️"


def _fetch(city: str, days: int) -> tuple[dict, dict]:
    key = (city.lower(), days)
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_S:
        return hit[1], hit[2]
    geo = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                       params={"name": city, "count": 1, "language": "pt"}, timeout=10).json()
    if not geo.get("results"):
        raise LookupError(city)
    place = geo["results"][0]
    data = requests.get("https://api.open-meteo.com/v1/forecast", params={
        "latitude": place["latitude"], "longitude": place["longitude"], "timezone": "auto",
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m,is_day",
        "hourly": "temperature_2m,weather_code,precipitation_probability,is_day",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "forecast_days": max(2, min(7, int(days))),
    }, timeout=10).json()
    _cache[key] = (time.time(), place, data)
    return place, data


@tool(description="Clima / previsão do tempo de uma cidade. Mostra um cartão bonito no quadro e na ilha "
                  "(temperatura, condição, máx/mín, chuva, sensação e as próximas horas). Use sempre que "
                  "perguntarem 'como está o clima', 'vai chover', 'qual a temperatura'. Se a pessoa não "
                  "disser a cidade, deixe city vazio (usa a cidade dos ajustes). Fale só um resumo curto.",
      params={"city": "string?: nome da cidade (vazio = cidade padrão dos ajustes)",
              "days": "integer?: quantos dias de previsão, 1 a 7"})
def weather(city="", days=3):
    city = (city or "").strip() or settings.get("city") or "Brasília"
    try:
        place, data = _fetch(city, int(days or 3))
    except LookupError:
        return {"error": f"cidade não encontrada: {city}"}
    cur, d, hr = data["current"], data["daily"], data["hourly"]
    days = max(1, min(7, int(days or 3)))

    # próximas horas: a partir da hora atual da cidade, de 1 em 1 hora (5 colunas)
    now_key = cur["time"][:13]
    start = next((i for i, t in enumerate(hr["time"]) if t[:13] >= now_key), 0)
    hours = [{"h": f"{int(hr['time'][i][11:13])}h", "temp": hr["temperature_2m"][i],
              "rain": hr["precipitation_probability"][i] or 0,
              "icon": icon(hr["weather_code"][i], bool(hr["is_day"][i]))}
             for i in range(start, min(start + 5, len(hr["time"])))]
    cond = _CODES.get(cur["weather_code"], "variável")
    card = {
        "city": place["name"], "temp": cur["temperature_2m"], "feels": cur["apparent_temperature"],
        "cond": cond, "icon": icon(cur["weather_code"], bool(cur.get("is_day", 1))),
        "max": d["temperature_2m_max"][0], "min": d["temperature_2m_min"][0],
        "rain": d["precipitation_probability_max"][0] or 0,
        "humidity": cur["relative_humidity_2m"], "wind": cur["wind_speed_10m"], "hours": hours,
    }
    rows = "\n".join(
        f"| {d['time'][i][8:10]}/{d['time'][i][5:7]} | {d['temperature_2m_min'][i]:.0f}° – {d['temperature_2m_max'][i]:.0f}° "
        f"| {d['precipitation_probability_max'][i]}% | {_CODES.get(d['weather_code'][i], 'variável')} |"
        for i in range(days))
    board.show(f"Clima · {place['name']}",
               f"## {card['icon']} {cur['temperature_2m']:.0f}°C  ·  {cond}\n"
               f"Sensação {cur['apparent_temperature']:.0f}° · umidade {cur['relative_humidity_2m']}% · "
               f"vento {cur['wind_speed_10m']:.0f} km/h\n\n| dia | temp | chuva | céu |\n|---|---|---|---|\n{rows}",
               kind="weather", data=card)
    return {
        "local": f"{place['name']}, {place.get('admin1', '')}",
        "agora": {"temperatura": cur["temperature_2m"], "sensacao": cur["apparent_temperature"],
                  "umidade": cur["relative_humidity_2m"], "vento_kmh": cur["wind_speed_10m"], "condicao": cond},
        "proximas_horas": [{k: h[k] for k in ("h", "temp", "rain")} for h in hours],
        "dias": [{"data": d["time"][i], "min": d["temperature_2m_min"][i], "max": d["temperature_2m_max"][i],
                  "chuva_prob": d["precipitation_probability_max"][i],
                  "condicao": _CODES.get(d["weather_code"][i], "variável")} for i in range(days)],
        "obs": f"cartão do clima está no quadro (consultado às {datetime.now():%H:%M})",
    }
