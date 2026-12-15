@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist .env (
  copy .env.example .env >nul
  echo Створено .env. Впиши ANTHROPIC_API_KEY і APP_PASSWORD, потім запусти run.bat ще раз.
  notepad .env
  exit /b 1
)

if not exist .venv (
  python -m venv .venv || (echo Потрібен Python 3.11+ & exit /b 1)
  call .venv\Scripts\activate
  python -m pip install -U pip
  pip install -r requirements.txt || exit /b 1
) else (
  call .venv\Scripts\activate
)

where ffmpeg >nul 2>nul || echo УВАГА: ffmpeg не знайдено в PATH. Встанови: winget install Gyan.FFmpeg

findstr /c:"Порожньо" app\style\telegram_examples.md >nul && python scripts\collect_style.py --count 12

echo Інтерфейс: http://127.0.0.1:8000
uvicorn app.main:app --host 127.0.0.1 --port 8000
