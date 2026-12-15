"""Робота з файлами: завантаження за посиланням (yt-dlp) і витяг аудіо (ffmpeg)."""
import json
import subprocess
from pathlib import Path
from urllib.parse import urlparse

ALLOWED_HOSTS = {"www.youtube.com", "youtube.com", "m.youtube.com", "youtu.be"}


class MediaError(RuntimeError):
    pass


def check_url(url: str) -> str:
    parsed = urlparse(url.strip())
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
        raise MediaError("Підтримуються лише посилання на YouTube (https://www.youtube.com/... або https://youtu.be/...).")
    return parsed.geturl()


def download_from_url(url: str, job_dir: Path) -> tuple[Path, dict]:
    """Завантажує аудіодоріжку і повертає шлях та метадані оригіналу."""
    try:
        import yt_dlp
    except ImportError as exc:  # pragma: no cover
        raise MediaError("Не встановлено yt-dlp: pip install yt-dlp") from exc

    opts = {
        "format": "bestaudio/best",
        "outtmpl": str(job_dir / "source.%(ext)s"),
        "quiet": True,
        "noplaylist": True,
        "no_warnings": True,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            path = Path(ydl.prepare_filename(info))
    except Exception as exc:
        raise MediaError(f"Не вдалося завантажити відео: {exc}") from exc

    meta = {
        "original_title": info.get("title") or "",
        "original_description": (info.get("description") or "")[:3000],
        "channel": info.get("channel") or info.get("uploader") or "",
    }
    return path, meta


def extract_audio(src: Path, dst: Path) -> None:
    """Будь-яке відео чи аудіо → WAV 16 кГц моно, як очікує Whisper."""
    cmd = ["ffmpeg", "-y", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(dst)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise MediaError("Не знайдено ffmpeg. Встановіть його і додайте в PATH.") from exc
    if proc.returncode != 0 or not dst.exists():
        tail = (proc.stderr or "").strip().splitlines()[-1:] or ["невідома помилка"]
        raise MediaError(f"ffmpeg не зміг прочитати файл: {tail[0]}")


def probe_duration(path: Path) -> float:
    cmd = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True).stdout
        return round(float(json.loads(out)["format"]["duration"]), 1)
    except Exception:
        return 0.0
