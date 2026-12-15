"""Транскрипція через faster-whisper. Модель вантажиться один раз і живе в пам'яті."""
import threading
import wave
from pathlib import Path

from . import config

_model = None
_lock = threading.Lock()   # одна транскрипція за раз: GPU одна

PARAGRAPH_GAP = 1.2        # пауза в секундах, після якої починаємо новий абзац
PARAGRAPH_MAX_CHARS = 600


def _add_cuda_dll_dirs() -> None:
    """Windows: бібліотеки CUDA з pip-пакетів nvidia-* лежать у site-packages/nvidia/*/bin,
    і ctranslate2 сам їх не знаходить (помилка cublas64_12.dll). Додаємо ці папки в пошук DLL."""
    import os
    import sys

    if sys.platform != "win32":
        return
    import site

    roots = list(site.getsitepackages()) + [site.getusersitepackages()]
    for root in roots:
        nvidia = Path(root) / "nvidia"
        if not nvidia.is_dir():
            continue
        for bin_dir in nvidia.glob("*/bin"):
            os.add_dll_directory(str(bin_dir))
            os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")


def _get_model():
    global _model
    if _model is None:
        if config.WHISPER_DEVICE == "cuda":
            _add_cuda_dll_dirs()
        from faster_whisper import WhisperModel

        _model = WhisperModel(
            config.WHISPER_MODEL,
            device=config.WHISPER_DEVICE,
            compute_type=config.WHISPER_COMPUTE,
        )
    return _model


def _load_wav(path: Path):
    """Читає WAV 16 кГц моно (його готує ffmpeg) у масив float32.

    Передаємо Whisper масив, а не шлях: так faster-whisper не відкриває файл через PyAV,
    у новіших версіях якого змінився API (помилка про metadata_errors).
    """
    import numpy as np

    with wave.open(str(path), "rb") as wf:
        if wf.getsampwidth() != 2 or wf.getnchannels() != 1:
            raise ValueError("Очікується WAV 16-біт моно")
        frames = wf.readframes(wf.getnframes())
    return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0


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


def _transcribe_cpp(audio_path: Path) -> dict:
    """whisper.cpp (whisper-cli): окремий процес, пише JSON із сегментами."""
    import json
    import subprocess

    exe, model = config.WHISPER_CPP_BIN, config.WHISPER_CPP_MODEL
    if not exe or not Path(exe).is_file():
        raise RuntimeError(f"Не знайдено whisper-cli: WHISPER_CPP_BIN={exe!r}")
    if not model or not Path(model).is_file():
        raise RuntimeError(f"Не знайдено модель: WHISPER_CPP_MODEL={model!r}")
    out_base = audio_path.with_name("whisper_cpp")
    cmd = [
        exe, "-m", model, "-f", str(audio_path),
        "-l", config.WHISPER_LANGUAGE or "auto",
        "-mc", "0",          # без перенесення контексту: не зациклюється
        "-sns",              # без службових токенів
        "-np",               # без зайвого виводу в консоль
        "-oj", "-of", str(out_base),
    ]
    if config.WHISPER_PROMPT:
        cmd += ["--prompt", config.WHISPER_PROMPT]
    proc = subprocess.run(cmd, capture_output=True)
    json_path = out_base.with_suffix(".json")
    if proc.returncode != 0 or not json_path.exists():
        err = proc.stderr.decode("utf-8", errors="replace").strip().splitlines()[-3:]
        raise RuntimeError("whisper-cli завершився з помилкою: " + " | ".join(err))
    data = json.loads(json_path.read_bytes().decode("utf-8", errors="replace"))
    segments = []
    for item in data.get("transcription", []):
        off = item.get("offsets") or {}
        segments.append({
            "start": (off.get("from") or 0) / 1000,
            "end": (off.get("to") or 0) / 1000,
            "text": item.get("text", ""),
        })
    language = (data.get("result") or {}).get("language") or config.WHISPER_LANGUAGE
    return {"text": to_paragraphs(segments), "segments": segments, "language": language}


def transcribe(audio_path: Path) -> dict:
    if config.WHISPER_BACKEND == "cpp":
        with _lock:
            return _transcribe_cpp(audio_path)
    with _lock:
        model = _get_model()
        segments_iter, info = model.transcribe(
            _load_wav(audio_path),
            language=config.WHISPER_LANGUAGE or None,
            vad_filter=True,                      # ріже тишу й заставки, менше галюцинацій
            beam_size=5,
            initial_prompt=config.WHISPER_PROMPT or None,
            condition_on_previous_text=False,     # помилка в одному сегменті не тягнеться далі
        )
        segments = [{"start": s.start, "end": s.end, "text": s.text} for s in segments_iter]
    return {"text": to_paragraphs(segments), "segments": segments, "language": info.language}
