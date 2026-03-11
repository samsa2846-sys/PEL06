import json as _json
import os
from typing import Any, Dict, List, Optional, Tuple

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

# Загружаем переменные из .env (локально). На Railway переменные берутся из Variables.
load_dotenv()

# Langflow config
LANGFLOW_URL = (os.getenv("LANGFLOW_URL") or "http://127.0.0.1:7861").rstrip("/")
LANGFLOW_FLOW_ID = os.getenv("LANGFLOW_FLOW_ID") or ""
LANGFLOW_API_KEY = os.getenv("LANGFLOW_API_KEY") or ""

LANGFLOW_INPUT_TYPE = os.getenv("LANGFLOW_INPUT_TYPE") or "chat"
LANGFLOW_OUTPUT_TYPE = os.getenv("LANGFLOW_OUTPUT_TYPE") or "chat"

# CORS config (для Lovable/браузера)
LOVEABLE_ORIGIN = os.getenv("LOVEABLE_ORIGIN") or ""
CORS_ALLOW_ALL = (os.getenv("CORS_ALLOW_ALL") or "").lower() in ("1", "true", "yes")

missing: List[str] = []
for k, v in [
    ("LANGFLOW_URL", LANGFLOW_URL),
    ("LANGFLOW_FLOW_ID", LANGFLOW_FLOW_ID),
    ("LANGFLOW_API_KEY", LANGFLOW_API_KEY),
]:
    if not v:
        missing.append(k)

if missing:
    raise RuntimeError(f"Missing required env vars: {', '.join(missing)}")

app = FastAPI(
    title="SEO Copywriter API",
    description=(
        "FastAPI-прокси для Langflow SEO-агента. "
        "Принимает описание товара, возвращает SEO-контент: "
        "H1, meta-описание, описание товара, характеристики, ключевые слова."
    ),
    version="1.0.0",
)

# --- CORS ---
# Важно: при открытии web_form.html как file:// браузер отправляет Origin: null.
# Поэтому для локальной отладки разрешаем любой origin (включая null) через regex.
if CORS_ALLOW_ALL:
    allow_origins = ["*"]
    allow_origin_regex = ".*"
else:
    allow_origins = [LOVEABLE_ORIGIN] if LOVEABLE_ORIGIN else []
    allow_origin_regex = None

app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_origin_regex=allow_origin_regex,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)

# --- HTTP client ---
# trust_env=False — игнорируем системные прокси
timeout = httpx.Timeout(connect=10.0, read=120.0, write=120.0, pool=10.0)
client = httpx.AsyncClient(timeout=timeout, trust_env=False)


@app.on_event("shutdown")
async def _shutdown() -> None:
    await client.aclose()


class SeoRequest(BaseModel):
    """Запрос к SEO-агенту."""

    product_query: str = Field(
        ...,
        min_length=3,
        description=(
            "Описание товара для генерации SEO. "
            "Например: 'Крем для лица с гиалуроновой кислотой, категория: уход, ключи: увлажнение'"
        ),
    )
    session_id: Optional[str] = Field(
        default=None,
        description="Идентификатор диалога (опционально). Telegram-бот передаёт chat_id.",
    )
    mode: Optional[str] = Field(
        default="brief",
        description=(
            "Режим ответа агента: "
            "'brief' — краткий стандартный запрос (по умолчанию), "
            "'verbose' — развёрнутый с дополнительной инструкцией."
        ),
    )


def _extract_text_from_langflow(resp_json: Dict[str, Any]) -> Optional[str]:
    """
    Извлекает текст ответа из JSON Langflow.
    Поддерживает два варианта структуры ответа:
      - новый: outputs[0].outputs[0].results.message.data.text
      - старый: outputs[0].outputs[0].results.message.text
    """
    try:
        msg = resp_json["outputs"][0]["outputs"][0]["results"]["message"]
        # Новый формат Langflow: текст внутри data.text
        if "data" in msg and "text" in msg["data"]:
            value = msg["data"]["text"]
            if isinstance(value, dict):
                return _json.dumps(value, ensure_ascii=False, indent=2)
            return str(value)
        # Старый формат: текст напрямую в message.text
        if "text" in msg:
            return str(msg["text"])
        return None
    except (KeyError, IndexError, TypeError):
        return None


def _try_parse_seo_json(text: Optional[str]) -> Optional[Dict[str, Any]]:
    """
    Пробует распарсить result_text как JSON-объект с SEO-полями.
    Если агент вернул структурированный JSON — возвращаем его напрямую.
    Иначе возвращаем None (текстовый ответ остаётся в result_text).
    """
    if not text:
        return None
    try:
        # Ищем JSON-блок внутри текста (агент иногда обворачивает его markdown-fence)
        stripped = text.strip()
        # Убираем ```json ... ``` если есть
        if stripped.startswith("```"):
            lines = stripped.splitlines()
            inner = "\n".join(
                line for line in lines if not line.strip().startswith("```")
            )
            stripped = inner.strip()
        parsed = _json.loads(stripped)
        if isinstance(parsed, dict):
            return parsed
    except (ValueError, TypeError):
        pass
    return None


def _make_auth_headers() -> List[Dict[str, str]]:
    return [
        {"Authorization": f"Bearer {LANGFLOW_API_KEY}"},
        {"x-api-key": LANGFLOW_API_KEY},
    ]


async def _run_langflow(input_value: str, session_id: str) -> Tuple[Dict[str, Any], str]:
    url = f"{LANGFLOW_URL}/api/v1/run/{LANGFLOW_FLOW_ID}"

    payload: Dict[str, Any] = {
        "input_value": input_value,
        "input_type": LANGFLOW_INPUT_TYPE,
        "output_type": LANGFLOW_OUTPUT_TYPE,
        "session_id": session_id,
        "tweaks": None,
    }

    last_status: Optional[int] = None
    last_text: Optional[str] = None

    for auth in _make_auth_headers():
        headers = {"Content-Type": "application/json", **auth}

        try:
            r = await client.post(url, json=payload, headers=headers)
            last_status = r.status_code
            last_text = r.text

            if r.status_code in (401, 403):
                continue

            r.raise_for_status()
            return r.json(), ("bearer" if "Authorization" in auth else "x-api-key")

        except httpx.HTTPStatusError as e:
            raise HTTPException(
                status_code=e.response.status_code,
                detail=e.response.text,
            ) from e

        except httpx.ReadTimeout as e:
            raise HTTPException(
                status_code=502,
                detail=(
                    f"Langflow не ответил в течение 120 секунд. "
                    f"Проверьте, что Langflow запущен и доступен по адресу {LANGFLOW_URL}"
                ),
            ) from e

        except httpx.ConnectError as e:
            raise HTTPException(
                status_code=502,
                detail=(
                    f"Не удалось подключиться к Langflow по адресу {LANGFLOW_URL}. "
                    "Убедитесь, что Langflow запущен и доступен."
                ),
            ) from e

        except httpx.RequestError as e:
            raise HTTPException(
                status_code=502,
                detail=(
                    f"Ошибка при запросе к Langflow: {type(e).__name__}. "
                    f"Проверьте настройки подключения к {LANGFLOW_URL}"
                ),
            ) from e

    raise HTTPException(
        status_code=502,
        detail=(
            "Langflow auth failed (tried Bearer and x-api-key). "
            f"Last status={last_status}. Last response={last_text}"
        ),
    )


@app.get("/")
async def root() -> Dict[str, str]:
    return {"status": "up"}


@app.get("/health")
async def health() -> Dict[str, str]:
    return {"status": "ok"}


@app.post("/seo")
async def seo(req: SeoRequest) -> Dict[str, Any]:
    """
    Генерирует SEO-контент для товара через Langflow-агента.

    **brief** (по умолчанию): передаёт запрос как есть.
    **verbose**: добавляет инструкцию для развёрнутого ответа.

    Возвращает:
    - `input` — строка, отправленная в Langflow
    - `auth_used` — метод авторизации (bearer / x-api-key)
    - `result_text` — сырой текст ответа агента
    - `seo_data` — распарсенный JSON (h1, meta_description, description, specifications, keywords),
                   если агент вернул структурированный JSON; иначе `null`
    - `raw` — полный ответ Langflow (для отладки)
    """
    if req.mode == "verbose":
        input_value = "Подробно сгенерируй SEO для товара: " + req.product_query
    else:
        input_value = req.product_query

    resp_json, auth_used = await _run_langflow(
        input_value=input_value,
        session_id=req.session_id or "seo-session",
    )

    result_text = _extract_text_from_langflow(resp_json)
    seo_data = _try_parse_seo_json(result_text)

    return {
        "input": input_value,
        "auth_used": auth_used,
        "result_text": result_text,
        "seo_data": seo_data,
        "raw": resp_json,
    }
