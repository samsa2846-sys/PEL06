"""
Эмуляция Telegram-бота для SEO-агента.

Имитирует работу бота, который:
- Получает команду /seo от пользователя с описанием товара
- Парсит запрос и режим из текста
- Отправляет POST-запрос к FastAPI -> Langflow
- Выводит сгенерированные SEO-поля пользователю

Примеры команд:
  /seo Крем для лица с гиалуроновой кислотой
  /seo_verbose Смартфон Samsung Galaxy S24, категория: электроника

Запуск: python test_telegram.py
"""

import httpx
import json
import sys

# Fix Unicode output on Windows console
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

API_URL = "http://127.0.0.1:8001/seo"


def parse_seo_command(text: str) -> tuple[str, str]:
    """
    Парсит команды вида:
      /seo <описание товара>          -> brief
      /seo_verbose <описание товара>  -> verbose
    """
    parts = text.strip().split(maxsplit=1)
    command = parts[0]
    query = parts[1] if len(parts) > 1 else ""
    mode = "verbose" if "verbose" in command else "brief"
    return query, mode


def simulate_telegram_message(chat_id: int, text: str) -> None:
    """Имитирует обработку входящего сообщения от пользователя."""
    print("=" * 65)
    print(f"[Telegram] Входящее сообщение | chat_id={chat_id}")
    print(f"[Telegram] Текст: {text}")
    print()

    try:
        query, mode = parse_seo_command(text)
        if not query:
            print("[Бот] Укажите описание товара после команды.")
            return
    except Exception as e:
        print(f"[Бот] Ошибка парсинга: {e}")
        return

    print(f"[Бот] Запрос товара: {query}")
    print(f"[Бот] Режим: {mode}")

    payload = {
        "product_query": query,           # описание товара напрямую
        "session_id": f"telegram-{chat_id}",  # session_id = chat_id пользователя
        "mode": mode,
    }

    print(f"[Бот] Отправляю запрос к API...")
    print(f"[Бот] Payload: {json.dumps(payload, ensure_ascii=False)}")
    print()

    try:
        response = httpx.post(API_URL, json=payload, timeout=60.0)
        data = response.json()

        if response.status_code != 200:
            print(f"[API] Ошибка {response.status_code}: {data.get('detail', data)}")
            return

        print(f"[API] Статус: {response.status_code} OK")
        print(f"[API] input -> Langflow: \"{data['input']}\"")
        print(f"[API] Авторизация: {data['auth_used']}")
        print()

        # Если агент вернул структурированный JSON — выводим красиво
        seo = data.get("seo_data")
        if seo and isinstance(seo, dict):
            print("[Бот -> Пользователь] (структурированный SEO-ответ):")
            if seo.get("h1"):
                print(f"  H1: {seo['h1']}")
            if seo.get("meta_description"):
                print(f"  Meta: {seo['meta_description']}")
            if seo.get("description"):
                print(f"  Описание: {seo['description'][:120]}...")
            if seo.get("keywords"):
                print(f"  Ключевые слова: {', '.join(seo['keywords'][:5])}")
        else:
            # Текстовый ответ агента
            result = str(data.get("result_text") or "")
            print("[Бот -> Пользователь]:")
            print(f"  {result[:600]}")

    except httpx.ConnectError:
        print("[Ошибка] Не удалось подключиться к API (http://127.0.0.1:8001).")
        print("         Убедитесь, что uvicorn запущен: python -m uvicorn main:app --port 8001")
    except httpx.HTTPStatusError as e:
        print(f"[Ошибка] HTTP {e.response.status_code}: {e.response.text}")
    except Exception as e:
        print(f"[Ошибка] {type(e).__name__}: {e}")

    print("=" * 65)


if __name__ == "__main__":
    print("=== ЭМУЛЯЦИЯ TELEGRAM-БОТА (SEO-копирайтер) ===")
    print()
    print("Архитектура запроса:")
    print("  [Telegram-bot] -> POST /seo -> [FastAPI] -> [Langflow:7861]")
    print()

    # --- Тест 1: краткий режим (brief) ---
    simulate_telegram_message(
        chat_id=123456789,
        text="/seo Крем для лица с гиалуроновой кислотой, категория: уход, ключи: увлажнение",
    )

    print()

    # --- Тест 2: подробный режим (verbose) ---
    simulate_telegram_message(
        chat_id=987654321,
        text="/seo_verbose Смартфон Samsung Galaxy S24, категория: электроника, ключи: android, 5G",
    )
