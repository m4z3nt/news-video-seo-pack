"""Три кроки з LLM: картка фактів, пакет для платформи, перевірка пакета.

Промпти лежать у app/prompts/*.md, опис стилю і зразки постів у app/style/*.md.
У коді немає жодного тексту про конкретне відео, тому на іншому відео каналу
все працює без правок.
"""
import json
import re

from . import config, factcheck, llm

_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
NO_EXAMPLES = "(Зразків немає. Орієнтуйся лише на опис стилю вище.)"


def _read(path) -> str:
    return _COMMENT_RE.sub("", path.read_text(encoding="utf-8")).strip()


def style_status() -> dict:
    """Чи заповнені файли зі зразками. Інтерфейс показує попередження, якщо ні."""
    return {p: bool(_read(config.STYLE_DIR / f"{p}_examples.md")) for p in config.PLATFORMS}


def _platform_system(platform: str) -> str:
    guide = _read(config.STYLE_DIR / f"{platform}_guide.md")
    examples = _read(config.STYLE_DIR / f"{platform}_examples.md") or NO_EXAMPLES
    body = _read(config.PROMPTS_DIR / f"{platform}.md")
    body = body.replace("{{style_guide}}", guide).replace("{{examples}}", examples)
    return _read(config.PROMPTS_DIR / "system.md") + "\n\n" + body


# --- Схеми відповіді. Structured outputs гарантують, що JSON їм відповідає. ---

def _obj(props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


_STR = {"type": "string"}
_STR_LIST = {"type": "array", "items": _STR}

FACTS_SCHEMA = _obj({
    "stories": {"type": "array", "items": _obj({
        "id": _STR,
        "title": _STR,
        "summary": _STR,
        "first_paragraph": {"type": "integer"},
        "last_paragraph": {"type": "integer"},
        "facts": {"type": "array", "items": _obj({"claim": _STR, "quote": _STR})},
        "numbers": {"type": "array", "items": _obj({"value": _STR, "meaning": _STR, "quote": _STR})},
        "people": {"type": "array", "items": _obj({"name": _STR, "role": _STR})},
        "quotes": {"type": "array", "items": _obj({"speaker": _STR, "text": _STR})},
        "missing": _STR_LIST,
    })},
})

PACKAGE_SCHEMAS = {
    "youtube": _obj({"title": _STR, "description": _STR, "tags": _STR_LIST, "missing_data": _STR_LIST}),
    "telegram": _obj({"text": _STR, "photo_queries": _STR_LIST, "missing_data": _STR_LIST}),
    "facebook": _obj({"text": _STR, "photo_queries": _STR_LIST, "missing_data": _STR_LIST}),
}

VERIFY_SCHEMA = _obj({"issues": {"type": "array", "items": _obj({"fragment": _STR, "problem": _STR})}})


# --- Транскрипт ---

def paragraphs(transcript: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n|\n", transcript) if p.strip()]


def numbered(transcript: str) -> str:
    return "\n\n".join(f"[{i}] {p}" for i, p in enumerate(paragraphs(transcript), 1))


def story_text(transcript: str, story: dict) -> str:
    """Частина транскрипту, що належить сюжету. Якщо межі зламані, беремо весь текст."""
    pars = paragraphs(transcript)
    first, last = story.get("first_paragraph", 1), story.get("last_paragraph", len(pars))
    if not (1 <= first <= last <= len(pars)):
        return "\n\n".join(pars)
    return "\n\n".join(pars[first - 1:last])


def find_story(facts: dict, story_id: str) -> dict:
    for story in facts.get("stories", []):
        if story["id"] == story_id:
            return story
    raise KeyError(story_id)


def reference_texts(transcript: str, story: dict) -> list[str]:
    """З чим звіряємо числа й імена: текст сюжету плюс числа з картки фактів."""
    numbers = " ".join(n["value"] for n in story.get("numbers", []))
    return [story_text(transcript, story), numbers]


# --- Кроки ---

async def extract_facts(transcript: str) -> tuple[dict, dict]:
    system = _read(config.PROMPTS_DIR / "system.md") + "\n\n" + _read(config.PROMPTS_DIR / "facts.md")
    user = f"<transcript>\n{numbered(transcript)}\n</transcript>"
    data, usage = await llm.call_json(
        step="facts", model=config.GEN_MODEL, effort=config.GEN_EFFORT,
        system=system, user=user, schema=FACTS_SCHEMA,
    )
    for i, story in enumerate(data["stories"], 1):   # id потрібні унікальні й передбачувані
        story["id"] = f"s{i}"
    return data, usage


async def generate_package(
    platform: str,
    transcript: str,
    story: dict,
    *,
    source: dict | None = None,
    comment: str = "",
    previous: dict | None = None,
) -> tuple[dict, dict]:
    card = {k: story[k] for k in ("title", "summary", "facts", "numbers", "people", "quotes", "missing")}
    parts = [
        "<fact_card>\n" + json.dumps(card, ensure_ascii=False, indent=1) + "\n</fact_card>",
        "<transcript>\n" + story_text(transcript, story) + "\n</transcript>",
    ]
    if platform == "youtube" and source and source.get("original_title"):
        parts.append(
            "<original_video>\nОригінальна назва: " + source["original_title"]
            + "\nОригінальний опис: " + (source.get("original_description") or "(немає)")
            + "\n</original_video>\nНові назва й опис мають відрізнятися від оригінальних."
        )
    if previous:
        parts.append(
            "<previous_version>\n" + json.dumps(previous, ensure_ascii=False, indent=1)
            + "\n</previous_version>\nРедактор попросив інший варіант. Не повторюй попередній: зміни заголовок і подачу."
        )
    if comment.strip():
        parts.append("<editor_comment>\n" + comment.strip() + "\n</editor_comment>\n"
                     "Врахуй побажання редактора. Якщо воно вимагає факту, якого немає у відео, не вигадуй і напиши про це в missing_data.")

    data, usage = await llm.call_json(
        step=f"generate:{platform}", model=config.GEN_MODEL, effort=config.GEN_EFFORT,
        system=_platform_system(platform), user="\n\n".join(parts), schema=PACKAGE_SCHEMAS[platform],
    )
    if platform == "youtube":
        data["tags"] = [t.strip().lstrip("#") for t in data["tags"] if t.strip()]
    return data, usage


async def verify_package(platform: str, transcript: str, story: dict, data: dict) -> tuple[list[dict], dict]:
    user = (
        "<transcript>\n" + story_text(transcript, story) + "\n</transcript>\n\n"
        "<publication>\n" + factcheck.package_text(platform, data) + "\n</publication>"
    )
    result, usage = await llm.call_json(
        step=f"verify:{platform}", model=config.CHECK_MODEL, effort=config.CHECK_EFFORT,
        system=_read(config.PROMPTS_DIR / "verify.md"), user=user, schema=VERIFY_SCHEMA,
    )
    return result["issues"], usage
