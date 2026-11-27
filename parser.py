"""
parser.py — сборщик реальных скидок и новостей из официального API Steam (регион РФ, cc=ru).

Установка зависимости (терминал Windows):  pip install requests
Запуск:                                    python parser.py

Результат — файл data.json в той же папке, где лежат parser.py и index.html.
"""

import html
import json
import re
from datetime import datetime
from pathlib import Path

import requests

# ----------------------------- Настройки -----------------------------
TIMEOUT = 20  # таймаут HTTP-запросов, секунды
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

FEATURED_URL = "https://store.steampowered.com/api/featuredcategories?cc=ru&l=russian"
NEWS_URL = "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"

# Популярные бесплатные игры: appid -> актуальное название в Steam
FREE_GAMES = {
    730: "Counter-Strike 2",
    570: "Dota 2",
    1172470: "Apex Legends™",
    230410: "Warframe",
}

# Русские сокращения месяцев — как в датах Steam ("27 нояб. 2026")
MONTHS_RU = ["янв.", "февр.", "мар.", "апр.", "мая", "июн.",
             "июл.", "авг.", "сент.", "окт.", "нояб.", "дек."]


def format_date(dt: datetime) -> str:
    """Дата в стиле Steam: '27 нояб. 2026' (не зависит от локали Windows)."""
    return f"{dt.day} {MONTHS_RU[dt.month - 1]} {dt.year}"


def clean_text(raw: str) -> str:
    """Очищает текст новости от HTML-тегов, BB-кодов и служебного мусора Steam."""
    text = re.sub(r"<[^>]+>", " ", raw)                                # HTML-теги: <br>, <a ...>
    text = re.sub(r"\[/?[^\]]*\]", "", text)                           # BB-коды: [b], [/b], [url=...]
    text = re.sub(r"\{STEAM_CLAN_IMAGE\}\S*?\.(?:png|jpe?g|gif)", "", text)  # картинки Steam с путём
    text = re.sub(r"\{[A-Z_]+\}", "", text)                            # прочие плейсхолдеры Steam
    text = re.sub(r"https?://\S+?\.(?:png|jpe?g|gif)\b", "", text)     # прямые ссылки на картинки
    text = html.unescape(text)                                         # HTML-сущности: &amp; и т.п.
    text = text.replace("\\", " ")                                     # случайные обратные слэши
    text = re.sub(r"\s+", " ", text).strip()                           # схлопываем пробелы/переносы
    return text


def get_deals(today: str) -> list:
    """Игры со скидками из блока specials -> items. Цены: копейки -> рубли (// 100)."""
    try:
        resp = requests.get(FEATURED_URL, headers=HEADERS, timeout=TIMEOUT)
        resp.raise_for_status()
        specials = resp.json().get("specials", {}).get("items", [])
    except (requests.RequestException, ValueError) as e:
        print(f"[ОШИБКА] Не удалось получить скидки: {e}")
        return []

    deals = []
    seen = set()
    # Сначала — самые большие скидки
    for item in sorted(specials, key=lambda x: x.get("discount_percent", 0), reverse=True):
        app_id = item.get("id")
        old = item.get("original_price")
        new = item.get("final_price")
        # Берём только игры (type == 0), без дублей и с корректной скидкой
        if item.get("type") != 0 or not app_id or app_id in seen:
            continue
        if not old or new is None or new >= old:
            continue
        seen.add(app_id)
        deals.append({
            "type": "deal",
            "title": item.get("name", f"App {app_id}"),
            "app_id": app_id,
            "old_price": old // 100,  # копейки -> рубли
            "price": new // 100,      # копейки -> рубли
            "date": today,
        })
    return deals


def get_free_games(today: str) -> list:
    """Популярные бесплатные игры: price = 0, old_price = 0."""
    return [
        {
            "type": "deal",
            "title": name,
            "app_id": app_id,
            "old_price": 0,
            "price": 0,
            "date": today,
        }
        for app_id, name in FREE_GAMES.items()
    ]


def get_news() -> list:
    """По одной свежей новости для каждой из 4 популярных игр (итого 4 новости)."""
    news = []
    for app_id in FREE_GAMES:
        try:
            resp = requests.get(
                NEWS_URL,
                params={"appid": app_id, "count": 1, "maxlength": 200, "format": "json"},
                headers=HEADERS,
                timeout=TIMEOUT,
            )
            resp.raise_for_status()
            items = resp.json().get("appnews", {}).get("newsitems", [])
        except (requests.RequestException, ValueError) as e:
            print(f"[ОШИБКА] Новость для app {app_id} не получена: {e}")
            continue
        if not items:
            continue
        n = items[0]

        # Ссылка на конкретную новость Steam, иначе — на ленту новостей игры
        gid = n.get("gid")
        if n.get("feed_type") == 1 and gid:
            url = f"https://store.steampowered.com/news/app/{app_id}/view/{gid}"
        else:
            url = n.get("url") or f"https://store.steampowered.com/news/app/{app_id}"

        ts = n.get("date")  # дата публикации новости (unix-время)
        dt = datetime.fromtimestamp(ts) if ts else datetime.now()
        news.append((ts or 0, {
            "type": "news",
            "title": n.get("title", "Новость Steam"),
            "excerpt": clean_text(n.get("contents", "")),
            "date": format_date(dt),
            "app_id": app_id,
            "url": url,
        }))

    # Самые свежие новости — первыми
    news.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in news]


def main():
    now = datetime.now()
    today = format_date(now)

    deals = get_deals(today)          # игры со скидками
    free_games = get_free_games(today)  # бесплатные хиты
    news = get_news()                 # 4 свежие новости

    data = {
        "updated_at": now.strftime("%d.%m, %H:%M"),  # например: "27.11, 17:00"
        "items": deals + free_games + news,
    }

    # data.json сохраняется рядом со скриптом (там же, где index.html),
    # независимо от того, из какой папки запущен Python
    out_path = Path(__file__).resolve().parent / "data.json"
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print(f"Игр со скидками загружено: {len(deals)}")
    print(f"Бесплатных игр добавлено: {len(free_games)}")
    print(f"Новостей загружено: {len(news)}")
    print(f"Итого записей: {len(data['items'])}")
    print(f"Файл сохранён: {out_path}")


if __name__ == "__main__":
    main()