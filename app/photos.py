"""Пошук реальних фото на безкоштовних ресурсах: Wikimedia Commons (без ключа), Pixabay і Pexels (з ключем).

Повертаємо кандидатів з автором і ліцензією. Обирає людина: модель не бачить картинок
і не може гарантувати, що на фото саме те, про що новина.
"""
import asyncio
import re

import httpx

from . import config

_TAG_RE = re.compile(r"<[^>]+>")
_TIMEOUT = httpx.Timeout(15.0)


def _clean(html: str) -> str:
    return re.sub(r"\s+", " ", _TAG_RE.sub("", html or "")).strip()


def _user_agent() -> str:
    contact = config.CONTACT_EMAIL or "no-contact-set"
    return f"news-video-seo-pack/0.1 ({contact})"


async def search_wikimedia(client: httpx.AsyncClient, query: str, limit: int = 8) -> list[dict]:
    params = {
        "action": "query", "format": "json", "generator": "search",
        "gsrsearch": f"{query} filetype:bitmap", "gsrnamespace": 6, "gsrlimit": limit * 2,
        "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 640,
    }
    resp = await client.get("https://commons.wikimedia.org/w/api.php", params=params,
                            headers={"User-Agent": _user_agent()})
    resp.raise_for_status()
    pages = (resp.json().get("query") or {}).get("pages") or {}
    results = []
    for page in sorted(pages.values(), key=lambda p: p.get("index", 0)):
        info = (page.get("imageinfo") or [{}])[0]
        if info.get("mime") not in ("image/jpeg", "image/png") or info.get("width", 0) < 1000:
            continue   # обкладинці потрібне фото нормального розміру, не іконка чи схема
        meta = info.get("extmetadata") or {}
        results.append({
            "source": "Wikimedia Commons",
            "title": page.get("title", "").removeprefix("File:"),
            "thumb": info.get("thumburl") or info.get("url"),
            "image": info.get("url"),
            "page": info.get("descriptionurl"),
            "author": _clean((meta.get("Artist") or {}).get("value", "")) or "автор не вказаний",
            "license": (meta.get("LicenseShortName") or {}).get("value", "") or "див. сторінку файлу",
            "width": info.get("width"), "height": info.get("height"),
        })
    return results[:limit]


async def search_pexels(client: httpx.AsyncClient, query: str, limit: int = 8) -> list[dict]:
    if not config.PEXELS_API_KEY:
        return []
    resp = await client.get("https://api.pexels.com/v1/search",
                            params={"query": query, "per_page": limit, "orientation": "landscape"},
                            headers={"Authorization": config.PEXELS_API_KEY})
    resp.raise_for_status()
    return [{
        "source": "Pexels",
        "title": p.get("alt") or "Photo",
        "thumb": p["src"]["medium"],
        "image": p["src"]["large2x"],
        "page": p["url"],
        "author": p.get("photographer") or "автор не вказаний",
        "license": "Pexels License",
        "width": p.get("width"), "height": p.get("height"),
    } for p in resp.json().get("photos", [])]


async def search_pixabay(client: httpx.AsyncClient, query: str, limit: int = 8) -> list[dict]:
    if not config.PIXABAY_API_KEY:
        return []
    resp = await client.get("https://pixabay.com/api/", params={
        "key": config.PIXABAY_API_KEY, "q": query, "image_type": "photo",
        "orientation": "horizontal", "min_width": 1000, "safesearch": "true", "per_page": max(limit, 3),
    })
    resp.raise_for_status()
    return [{
        "source": "Pixabay",
        "title": p.get("tags") or "Photo",
        "thumb": p.get("webformatURL") or p.get("previewURL"),
        "image": p.get("largeImageURL"),
        "page": p.get("pageURL"),
        "author": p.get("user") or "автор не вказаний",
        "license": "Pixabay Content License",
        "width": p.get("imageWidth"), "height": p.get("imageHeight"),
    } for p in resp.json().get("hits", [])[:limit]]


async def search(query: str) -> dict:
    """Шукає в усіх джерелах одночасно. Збій одного джерела не ламає інші."""
    query = query.strip()[:120]
    if not query:
        return {"photos": [], "errors": []}
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        results = await asyncio.gather(
            search_wikimedia(client, query), search_pixabay(client, query), search_pexels(client, query),
            return_exceptions=True,
        )
    photos, errors = [], []
    for name, result in zip(("Wikimedia Commons", "Pixabay", "Pexels"), results):
        if isinstance(result, Exception):
            errors.append(f"{name}: {result}")
        else:
            photos.extend(result)
    return {"photos": photos, "errors": errors}
