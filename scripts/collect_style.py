"""Збирає останні публікації ТСН як зразки стилю для промптів.

    python scripts/collect_style.py              # Telegram і YouTube, по 12 публікацій
    python scripts/collect_style.py --count 20

Telegram: публічна веб-версія каналу t.me/s/<канал>, акаунт не потрібен.
YouTube:  yt-dlp читає назви, описи й теги останніх відео каналу.
Facebook: пости закриті входом, тому їх треба вставити вручну в app/style/facebook_examples.md.

Запускай перед демонстрацією: зразки мають бути свіжими.
"""
import argparse
import re
import sys
from pathlib import Path

import httpx
from bs4 import BeautifulSoup

STYLE_DIR = Path(__file__).resolve().parent.parent / "app" / "style"
TELEGRAM_CHANNEL = "TCH_channel"
YOUTUBE_CHANNEL = "https://www.youtube.com/channel/UCXoJ8kY9zpLBEz-8saaT3ew/videos"
FOOTER_RE = re.compile(r"\n*🔗.*$", re.S)   # рядок-підпис каналу додає програма, у зразках він зайвий


def telegram_html_to_text(node) -> str:
    for br in node.find_all("br"):
        br.replace_with("\n")
    for b in node.find_all(["b", "strong"]):
        b.replace_with(f"**{b.get_text()}**")
    return node.get_text().strip()


def collect_telegram(count: int) -> list[str]:
    posts: list[str] = []
    url = f"https://t.me/s/{TELEGRAM_CHANNEL}"
    with httpx.Client(timeout=20, headers={"User-Agent": "Mozilla/5.0"}) as client:
        for _ in range(6):   # кожна сторінка містить близько 20 постів
            soup = BeautifulSoup(client.get(url).text, "html.parser")
            wraps = soup.select(".tgme_widget_message_wrap")
            if not wraps:
                break
            page: list[str] = []
            for wrap in wraps:
                node = wrap.select_one(".tgme_widget_message_text")
                if not node:
                    continue
                text = FOOTER_RE.sub("", telegram_html_to_text(node)).strip()
                if len(text) >= 60:   # короткі сповіщення про тривогу стилю не показують
                    page.append(text)
            posts = page + posts
            if len(posts) >= count:
                break
            first = wraps[0].select_one("[data-post]")
            if not first:
                break
            url = f"https://t.me/s/{TELEGRAM_CHANNEL}?before={first['data-post'].split('/')[-1]}"
    return posts[-count:]


def collect_youtube(count: int) -> list[str]:
    import yt_dlp

    with yt_dlp.YoutubeDL({"quiet": True, "extract_flat": True, "playlistend": count}) as ydl:
        listing = ydl.extract_info(YOUTUBE_CHANNEL, download=False)
    examples = []
    with yt_dlp.YoutubeDL({"quiet": True, "skip_download": True}) as ydl:
        for entry in (listing.get("entries") or [])[:count]:
            info = ydl.extract_info(f"https://www.youtube.com/watch?v={entry['id']}", download=False)
            tags = ", ".join(info.get("tags") or []) or "(тегів немає)"
            examples.append(f"Назва: {info.get('title', '')}\n\nОпис:\n{(info.get('description') or '').strip()}\n\nТеги: {tags}")
    return examples


def write_examples(name: str, examples: list[str]) -> None:
    body = "\n\n".join(f"### Приклад {i}\n\n{text}" for i, text in enumerate(examples, 1))
    path = STYLE_DIR / f"{name}_examples.md"
    path.write_text(body + "\n", encoding="utf-8")
    print(f"{path.name}: записано {len(examples)} зразків")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--count", type=int, default=12, help="скільки публікацій брати з кожної платформи")
    args = parser.parse_args()

    failed = False
    for name, collect in (("telegram", collect_telegram), ("youtube", collect_youtube)):
        try:
            examples = collect(args.count)
            if not examples:
                raise RuntimeError("не знайдено жодної публікації")
            write_examples(name, examples)
        except Exception as exc:
            failed = True
            print(f"{name}: не вдалося зібрати зразки: {exc}", file=sys.stderr)
    print("facebook: встав 10+ постів вручну в app/style/facebook_examples.md (пояснення всередині файлу)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
