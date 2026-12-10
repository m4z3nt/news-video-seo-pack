"""Перевірка фактів кодом, без LLM: числа, власні назви, ліміти платформ.

Логіка проста: усе, що схоже на число або власну назву в готовому тексті, має знайтись
у транскрипті (або в картці фактів, яку людина бачить поруч із цитатами). Чого не знайшли —
показуємо редактору як попередження. Це не вирок, а список місць, які треба звірити очима.
"""
import re
from decimal import Decimal, InvalidOperation

from . import config

_URL_RE = re.compile(r"https?://\S+")
_NUM_RE = re.compile(r"\d{1,3}(?:[    ]\d{3})+(?:[.,]\d+)?(?!\d)|\d+(?:[.,]\d+)*")
_WORD_RE = re.compile(r"[A-Za-zА-Яа-яІіЇїЄєҐґ'-]+")
_APOSTROPHES = str.maketrans({"’": "'", "ʼ": "'", "`": "'"})

# Числівники, які Whisper може записати словами. Форми перелічені явно: так менше хибних збігів.
_UNITS = {
    1: "один одна одне одного однієї одному одним одній одну one",
    2: "два дві двох двом двома two",
    3: "три трьох трьом трьома three",
    4: "чотири чотирьох чотирьом чотирма four",
    5: "п'ять п'яти п'ятьох п'ятьма five",
    6: "шість шести шістьох six",
    7: "сім семи сімох seven",
    8: "вісім восьми вісьмох eight",
    9: "дев'ять дев'яти дев'ятьох nine",
    10: "десять десяти десятьох ten",
    11: "одинадцять одинадцяти eleven",
    12: "дванадцять дванадцяти twelve",
    13: "тринадцять тринадцяти thirteen",
    14: "чотирнадцять чотирнадцяти fourteen",
    15: "п'ятнадцять п'ятнадцяти fifteen",
    16: "шістнадцять шістнадцяти sixteen",
    17: "сімнадцять сімнадцяти seventeen",
    18: "вісімнадцять вісімнадцяти eighteen",
    19: "дев'ятнадцять дев'ятнадцяти nineteen",
    20: "двадцять двадцяти twenty",
    30: "тридцять тридцяти thirty",
    40: "сорок сорока forty",
    50: "п'ятдесят п'ятдесяти fifty",
    60: "шістдесят шістдесяти sixty",
    70: "сімдесят сімдесяти seventy",
    80: "вісімдесят вісімдесяти eighty",
    90: "дев'яносто дев'яноста ninety",
    100: "сто ста hundred",
    200: "двісті двохсот",
    300: "триста трьохсот",
    400: "чотириста чотирьохсот",
    500: "п'ятсот п'ятисот",
    600: "шістсот шестисот",
    700: "сімсот семисот",
    800: "вісімсот восьмисот",
    900: "дев'ятсот дев'ятисот",
}
_WORD_VALUES: dict[str, Decimal] = {w: Decimal(v) for v, forms in _UNITS.items() for w in forms.split()}
_WORD_VALUES.update({"півтора": Decimal("1.5"), "півтори": Decimal("1.5")})


def _dec(value: str) -> str:
    try:
        return format(Decimal(value).normalize(), "f")
    except InvalidOperation:
        return value


def candidates(token: str) -> set[str]:
    """Усі розумні прочитання запису числа: «1,5» = 1.5; «1,500» = 1500 або 1.5; «12.05.2025» = 12, 5, 2025."""
    t = re.sub(r"[    ]", "", token)
    seps = re.findall(r"[.,]", t)
    parts = re.split(r"[.,]", t)
    if not seps:
        return {_dec(t)}
    if len(seps) == 1:
        out = {_dec(f"{parts[0]}.{parts[1]}")}
        if len(parts[1]) == 3 and parts[0].lstrip("0"):
            out.add(_dec(parts[0] + parts[1]))          # англійський запис тисяч: 1,500
        return out
    if all(len(p) == 3 for p in parts[1:]):
        return {_dec("".join(parts))}                   # 1,500,000
    if all(len(p) == 3 for p in parts[1:-1]) and seps[-1] != seps[0]:
        return {_dec("".join(parts[:-1]) + "." + parts[-1])}   # 1,234.56
    return {_dec(p) for p in parts if p}                # дата чи час


def _digit_numbers(text: str) -> list[tuple[str, set[str]]]:
    text = _URL_RE.sub(" ", text)
    return [(m.group().strip(), candidates(m.group())) for m in _NUM_RE.finditer(text)]


def _word_numbers(text: str) -> set[str]:
    """Числа, записані словами: кожне слово окремо плюс сума сусідніх («двадцять п'ять» → 25)."""
    found: set[str] = set()
    run: list[Decimal] = []
    for word in _WORD_RE.findall(text.lower().translate(_APOSTROPHES)) + [""]:
        value = _WORD_VALUES.get(word)
        if value is not None:
            run.append(value)
            found.add(_dec(str(value)))
        else:
            if len(run) > 1:
                found.add(_dec(str(sum(run))))
            run = []
    return found


def reference_numbers(texts: list[str]) -> set[str]:
    ref: set[str] = set()
    for text in texts:
        for _, cands in _digit_numbers(text):
            ref |= cands
        ref |= _word_numbers(text)
    return ref


def unsupported_numbers(output: str, reference_texts: list[str]) -> list[str]:
    ref = reference_numbers(reference_texts)
    missing: list[str] = []
    for token, cands in _digit_numbers(output):
        if not (cands & ref) and token not in missing:
            missing.append(token)
    return missing


# --- Власні назви (лише для українських текстів) ---

_VOWEL_SHIFT = str.maketrans({c: "*" for c in "іїоеє"})   # Київ/Києва, Львів/Львова
_ALLOW = ("укра*н", "тсн", "кабм*н")                    # звичні слова, які диктор може не вимовити дослівно


def _skeleton(word: str) -> str:
    return word.lower().translate(_APOSTROPHES).replace("'", "").translate(_VOWEL_SHIFT)


def _sentence_initial(text: str, pos: int) -> bool:
    i = pos - 1
    while i >= 0:
        ch = text[i]
        if ch in ".!?…\n":
            return True
        if ch.isalnum() or ch in ",;":
            return False
        i -= 1
    return True


def unsupported_names(output: str, reference_texts: list[str]) -> list[str]:
    ref = _skeleton(" ".join(reference_texts))
    text = _URL_RE.sub(" ", output).translate(_APOSTROPHES)
    missing: list[str] = []
    for m in _WORD_RE.finditer(text):
        word = m.group().strip("-'")
        if len(word) < 4 or not word[0].isupper():
            continue
        if _sentence_initial(text, m.start()):
            continue                                     # перше слово речення велике завжди
        skel = _skeleton(word)
        stem = skel if word.isupper() else skel[: max(4, len(skel) - 3)]
        if skel.startswith(_ALLOW) or stem in ref:
            continue
        if word not in missing:
            missing.append(word)
    return missing


# --- Збирання попереджень для пакета ---

def package_text(platform: str, data: dict) -> str:
    if platform == "youtube":
        return "\n".join([data.get("title", ""), data.get("description", ""), ", ".join(data.get("tags", []))])
    return data.get("text", "")


def check_package(platform: str, data: dict, reference_texts: list[str]) -> list[dict]:
    text = package_text(platform, data)
    warnings: list[dict] = []
    for token in unsupported_numbers(text, reference_texts):
        warnings.append({"type": "number", "text": f"Числа «{token}» немає в транскрипті цифрами. Звірте з відео."})
    if platform != "facebook":   # в англійському тексті імена транслітеровані, їх перевіряє LLM
        for name in unsupported_names(text, reference_texts):
            warnings.append({"type": "name", "text": f"Назви чи імені «{name}» немає в транскрипті. Звірте з відео."})

    if platform == "youtube":
        title_len = len(data.get("title", ""))
        tags_len = len(",".join(data.get("tags", [])))
        if title_len > config.YOUTUBE_TITLE_LIMIT:
            warnings.append({"type": "limit", "text": f"Назва {title_len} знаків, ліміт YouTube {config.YOUTUBE_TITLE_LIMIT}."})
        if tags_len > config.YOUTUBE_TAGS_LIMIT:
            warnings.append({"type": "limit", "text": f"Теги {tags_len} знаків, ліміт YouTube {config.YOUTUBE_TAGS_LIMIT}."})
    if platform == "telegram":
        total = len(telegram_full_text(data))
        if total > config.TELEGRAM_CAPTION_LIMIT:
            warnings.append({"type": "limit", "text": f"Пост із підписом {total} знаків, ліміт підпису до фото {config.TELEGRAM_CAPTION_LIMIT}."})
    return warnings


_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")


def telegram_full_text(data: dict) -> str:
    """Текст так, як його порахує Telegram: без розмітки посилань і зірочок."""
    body = data.get("text", "").rstrip()
    footer = _MD_LINK_RE.sub(r"\1", config.TELEGRAM_FOOTER)
    return (body + "\n\n" + footer).replace("**", "")
