"""HTTP-сервер: три етапи з ТЗ.

1. POST /api/jobs                         завантаження відео (файл або посилання на YouTube)
2. GET/PUT /api/jobs/{id}[/transcript]    транскрипт і його правки
3. POST /api/jobs/{id}/facts              картка фактів
   POST /api/jobs/{id}/packages/{p}       генерація або перегенерація пакета
   PUT  /api/jobs/{id}/packages/{p}       збереження ручних правок
   POST /api/jobs/{id}/packages/{p}/verify  повторна перевірка фактів після правок
"""
import asyncio
import base64
import secrets
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, factcheck, llm, media, photos, pipeline, transcribe
from .store import JobStore

app = FastAPI(title="News video → SEO pack")
store = JobStore(config.DATA_DIR)
_tasks: set[asyncio.Task] = set()   # тримаємо посилання, щоб фонові задачі не зібрав GC


# --- Доступ: Basic Auth, якщо задано APP_PASSWORD (обов'язково, коли сервер видно ззовні) ---

@app.middleware("http")
async def basic_auth(request: Request, call_next):
    if config.APP_PASSWORD:
        expected = base64.b64encode(f"{config.APP_USER}:{config.APP_PASSWORD}".encode()).decode()
        given = request.headers.get("authorization", "").removeprefix("Basic ").strip()
        if not secrets.compare_digest(given, expected):
            return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="seo-pack"'})
    return await call_next(request)


@app.exception_handler(llm.LLMError)
async def llm_error(_: Request, exc: llm.LLMError):
    return PlainTextResponse(str(exc), status_code=502)


def _job(job_id: str) -> dict:
    job = store.get(job_id)
    if not job:
        raise HTTPException(404, "Завдання не знайдено.")
    return job


def _public(job: dict) -> dict:
    out = dict(job)
    out["cost_usd"] = round(sum(u["cost_usd"] for u in job["usage"]), 4)
    return out


def _platform(platform: str) -> str:
    if platform not in config.PLATFORMS:
        raise HTTPException(404, "Невідома платформа.")
    return platform


# --- Етап 1: завантаження ---

async def _process(job_id: str) -> None:
    job_dir = store.dir(job_id)
    job = store.get(job_id)
    try:
        store.update(job_id, status="extracting")
        if job["source"]["kind"] == "url":
            src, meta = await asyncio.to_thread(media.download_from_url, job["source"]["url"], job_dir)
            store.update(job_id, source={**job["source"], **meta})
        else:
            src = job_dir / job["source"]["stored_as"]
        wav = job_dir / "audio.wav"
        await asyncio.to_thread(media.extract_audio, src, wav)
        store.update(job_id, status="transcribing", duration=media.probe_duration(wav))
        result = await asyncio.to_thread(transcribe.transcribe, wav)
        if not result["text"].strip():
            raise media.MediaError("У відео не знайдено мовлення.")
        store.update(job_id, status="ready", transcript=result["text"])
    except Exception as exc:
        store.update(job_id, status="error", error=str(exc))


def _start(job_id: str) -> None:
    task = asyncio.create_task(_process(job_id))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


@app.post("/api/jobs")
async def create_job(file: UploadFile | None = File(None), url: str = Form("")):
    if file is not None and file.filename:
        suffix = Path(file.filename).suffix.lower()[:10] or ".bin"
        job = store.create({"kind": "file", "name": file.filename, "stored_as": f"source{suffix}"})
        dst = store.dir(job["id"]) / f"source{suffix}"
        limit = config.MAX_UPLOAD_MB * 1024 * 1024
        size = 0
        with dst.open("wb") as out:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > limit:
                    out.close()
                    dst.unlink(missing_ok=True)
                    store.update(job["id"], status="error", error="Файл завеликий.")
                    raise HTTPException(413, f"Файл більший за {config.MAX_UPLOAD_MB} МБ.")
                out.write(chunk)
    elif url.strip():
        try:
            clean = media.check_url(url)
        except media.MediaError as exc:
            raise HTTPException(400, str(exc))
        job = store.create({"kind": "url", "name": clean, "url": clean})
    else:
        raise HTTPException(400, "Додайте файл або посилання на YouTube.")
    _start(job["id"])
    return _public(job)


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str):
    return _public(_job(job_id))


# --- Етап 2: транскрипт ---

class TranscriptIn(BaseModel):
    text: str


@app.put("/api/jobs/{job_id}/transcript")
async def save_transcript(job_id: str, body: TranscriptIn):
    job = _job(job_id)
    if job["status"] != "ready":
        raise HTTPException(409, "Транскрипт ще не готовий.")
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "Транскрипт порожній.")
    if text != job["transcript"]:
        # Факти й пакети побудовані зі старого тексту: після правок вони недійсні.
        store.update(job_id, transcript=text, facts=None, packages={})
    return _public(_job(job_id))


# --- Етап 3: картка фактів і пакети ---

@app.post("/api/jobs/{job_id}/facts")
async def build_facts(job_id: str):
    job = _job(job_id)
    if job["status"] != "ready":
        raise HTTPException(409, "Транскрипт ще не готовий.")
    facts, usage = await pipeline.extract_facts(job["transcript"])
    job["usage"].append(usage)
    store.update(job_id, facts=facts, packages={})
    return _public(job)


def _story(job: dict, story_id: str) -> dict:
    if not job["facts"]:
        raise HTTPException(409, "Спершу побудуйте картку фактів.")
    try:
        return pipeline.find_story(job["facts"], story_id)
    except KeyError:
        raise HTTPException(404, "Сюжет не знайдено.")


class GenerateIn(BaseModel):
    story_id: str
    comment: str = ""


@app.post("/api/jobs/{job_id}/packages/{platform}")
async def generate(job_id: str, platform: str, body: GenerateIn):
    job, platform = _job(job_id), _platform(platform)
    story = _story(job, body.story_id)
    current = job["packages"].get(platform)
    previous = None
    if current and current["story_id"] == body.story_id:
        previous = {k: v for k, v in current["data"].items() if k in ("title", "description", "text")}

    data, usage = await pipeline.generate_package(
        platform, job["transcript"], story, source=job["source"], comment=body.comment, previous=previous,
    )
    job["usage"].append(usage)
    issues, usage = await pipeline.verify_package(platform, job["transcript"], story, data)
    job["usage"].append(usage)

    photo = current["data"].get("photo") if current and current["story_id"] == body.story_id else None
    if photo:
        data["photo"] = photo   # перегенерація тексту не скидає вже обране фото
    job["packages"][platform] = {
        "story_id": body.story_id,
        "data": data,
        "warnings": factcheck.check_package(platform, data, pipeline.reference_texts(job["transcript"], story)),
        "issues": issues,
        "issues_stale": False,
    }
    store.save(job)
    return _public(job)


class PackageIn(BaseModel):
    data: dict


@app.put("/api/jobs/{job_id}/packages/{platform}")
async def save_package(job_id: str, platform: str, body: PackageIn):
    job, platform = _job(job_id), _platform(platform)
    pkg = job["packages"].get(platform)
    if not pkg:
        raise HTTPException(409, "Пакет ще не згенеровано.")
    story = _story(job, pkg["story_id"])
    allowed = set(pipeline.PACKAGE_SCHEMAS[platform]["properties"]) | {"photo"}
    data = {k: v for k, v in body.data.items() if k in allowed}
    merged = {**pkg["data"], **data}
    text_changed = factcheck.package_text(platform, merged) != factcheck.package_text(platform, pkg["data"])
    pkg["data"] = merged
    pkg["warnings"] = factcheck.check_package(platform, pkg["data"], pipeline.reference_texts(job["transcript"], story))
    if text_changed:
        pkg["issues_stale"] = True   # перевірка LLM стосувалась старого тексту
    store.save(job)
    return _public(job)


@app.post("/api/jobs/{job_id}/packages/{platform}/verify")
async def verify(job_id: str, platform: str):
    job, platform = _job(job_id), _platform(platform)
    pkg = job["packages"].get(platform)
    if not pkg:
        raise HTTPException(409, "Пакет ще не згенеровано.")
    story = _story(job, pkg["story_id"])
    issues, usage = await pipeline.verify_package(platform, job["transcript"], story, pkg["data"])
    job["usage"].append(usage)
    pkg["issues"], pkg["issues_stale"] = issues, False
    store.save(job)
    return _public(job)


@app.get("/api/photos")
async def photo_search(q: str):
    return await photos.search(q)


# --- Експорт готового пакета ---

def _photo_line(data: dict) -> str:
    photo = data.get("photo")
    if not photo:
        return "Фото: не обрано\n"
    return (f"Фото: {photo['image']}\nАвтор: {photo['author']} · Ліцензія: {photo['license']} · "
            f"Джерело: {photo['source']} ({photo['page']})\n")


@app.get("/api/jobs/{job_id}/export", response_class=PlainTextResponse)
async def export(job_id: str):
    job = _job(job_id)
    pk = job["packages"]
    out = [f"# SEO-пакет: {job['source']['name']}\n"]
    if "youtube" in pk:
        d = pk["youtube"]["data"]
        out.append(f"## YouTube\n\nНазва: {d['title']}\n\nОпис:\n{d['description']}\n\nТеги: {', '.join(d['tags'])}\n")
    if "telegram" in pk:
        d = pk["telegram"]["data"]
        out.append(f"## Telegram\n\n{d['text'].rstrip()}\n\n{config.TELEGRAM_FOOTER}\n\n{_photo_line(d)}")
    if "facebook" in pk:
        d = pk["facebook"]["data"]
        out.append(f"## Facebook (EN)\n\n{d['text'].rstrip()}\n\n{_photo_line(d)}")
    return "\n".join(out)


# --- Службове ---

@app.get("/api/config")
async def get_config():
    return {
        "gen_model": config.GEN_MODEL,
        "check_model": config.CHECK_MODEL,
        "whisper": (f"whisper.cpp · {Path(config.WHISPER_CPP_MODEL).stem}" if config.WHISPER_BACKEND == "cpp"
                    else f"{config.WHISPER_MODEL} ({config.WHISPER_DEVICE})"),
        "has_api_key": bool(config.ANTHROPIC_API_KEY),
        "pexels": bool(config.PEXELS_API_KEY),
        "pixabay": bool(config.PIXABAY_API_KEY),
        "style_examples": pipeline.style_status(),
        "telegram_footer": config.TELEGRAM_FOOTER,
        "limits": {"youtube_title": config.YOUTUBE_TITLE_LIMIT, "youtube_tags": config.YOUTUBE_TAGS_LIMIT,
                   "telegram_caption": config.TELEGRAM_CAPTION_LIMIT},
    }


app.mount("/static", StaticFiles(directory=config.STATIC_DIR), name="static")


@app.get("/")
async def index():
    return FileResponse(config.STATIC_DIR / "index.html")
