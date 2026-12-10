"""Транскрипція через faster-whisper. Модель вантажиться один раз і живе в пам'яті."""
import threading
from pathlib import Path

from . import config

_model = None
_lock = threading.Lock()   # одна транскрипція за раз: GPU одна

PARAGRAPH_GAP = 1.2        # пауза в секундах, після якої починаємо новий абзац
PARAGRAPH_MAX_CHARS = 600


def _get_model():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel

        _model = WhisperModel(
            config.WHISPER_MODEL,
            device=config.WHISPER_DEVICE,
            compute_type=config.WHISPER_COMPUTE,
        )
    return _model


def to_paragraphs(segments: list[dict]) -> str:
    """Склеює сегменти в абзаци: новий абзац після паузи або коли абзац задовгий."""
    paragraphs: list[str] = []
    current: list[str] = []
    length = 0
    prev_end = None
    for seg in segments:
        text = seg["text"].strip()
        if not text:
            continue
        gap = seg["start"] - prev_end if prev_end is not None else 0
        ends_sentence = bool(current) and current[-1][-1:] in ".!?…"
        if current and ((gap >= PARAGRAPH_GAP and ends_sentence) or (length >= PARAGRAPH_MAX_CHARS and ends_sentence)):
            paragraphs.append(" ".join(current))
            current, length = [], 0
        current.append(text)
        length += len(text) + 1
        prev_end = seg["end"]
    if current:
        paragraphs.append(" ".join(current))
    return "\n\n".join(paragraphs)


def transcribe(audio_path: Path) -> dict:
    with _lock:
        model = _get_model()
        segments_iter, info = model.transcribe(
            str(audio_path),
            language=config.WHISPER_LANGUAGE or None,
            vad_filter=True,                      # ріже тишу й заставки, менше галюцинацій
            beam_size=5,
            initial_prompt=config.WHISPER_PROMPT or None,
            condition_on_previous_text=False,     # помилка в одному сегменті не тягнеться далі
        )
        segments = [{"start": s.start, "end": s.end, "text": s.text} for s in segments_iter]
    return {"text": to_paragraphs(segments), "segments": segments, "language": info.language}
