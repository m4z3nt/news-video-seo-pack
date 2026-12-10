"""Єдина точка виклику Claude: JSON за схемою, кеш статичної частини промпту, облік токенів."""
import json

from anthropic import AsyncAnthropic

from . import config

_client: AsyncAnthropic | None = None


class LLMError(RuntimeError):
    pass


def _get_client() -> AsyncAnthropic:
    global _client
    if _client is None:
        if not config.ANTHROPIC_API_KEY:
            raise LLMError("Не задано ANTHROPIC_API_KEY у файлі .env.")
        _client = AsyncAnthropic(api_key=config.ANTHROPIC_API_KEY)
    return _client


def cost_usd(model: str, usage: dict) -> float:
    price = config.PRICES.get(model)
    if not price:
        return 0.0
    total = (
        usage["input_tokens"] * price["in"]
        + usage["output_tokens"] * price["out"]
        + usage["cache_write_tokens"] * price["cache_write"]
        + usage["cache_read_tokens"] * price["cache_read"]
    )
    return round(total / 1_000_000, 5)


async def call_json(*, step: str, model: str, effort: str, system: str, user: str, schema: dict) -> tuple[dict, dict]:
    """Повертає (розібраний JSON, запис про використання).

    system — статична частина (правила, стиль, приклади): вона однакова для всіх відео,
    тому позначена для кешу. user — усе, що стосується конкретного відео.
    temperature не передаємо: Sonnet 5.5 відповідає на неї помилкою 400.
    """
    client = _get_client()
    try:
        resp = await client.messages.create(
            model=model,
            max_tokens=config.MAX_TOKENS,
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user}],
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        )
    except Exception as exc:
        raise LLMError(f"Claude API ({step}): {exc}") from exc

    if resp.stop_reason == "refusal":
        raise LLMError(f"Модель відмовилась виконати крок «{step}».")
    if resp.stop_reason == "max_tokens":
        raise LLMError(f"Крок «{step}»: відповідь не вмістилась у MAX_TOKENS. Збільште значення в .env.")

    text = next((b.text for b in resp.content if b.type == "text"), "")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise LLMError(f"Крок «{step}»: модель повернула не JSON.") from exc

    u = resp.usage
    usage = {
        "step": step,
        "model": model,
        "input_tokens": u.input_tokens or 0,
        "output_tokens": u.output_tokens or 0,
        "cache_write_tokens": getattr(u, "cache_creation_input_tokens", 0) or 0,
        "cache_read_tokens": getattr(u, "cache_read_input_tokens", 0) or 0,
    }
    usage["cost_usd"] = cost_usd(model, usage)
    return data, usage
