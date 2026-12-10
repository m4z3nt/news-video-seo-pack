"""Сховище завдань: один JSON на відео в data/jobs/<id>/job.json.

Для демо й команди до 30 людей цього досить. Якщо знадобляться черги на кількох
воркерах, тут єдине місце, яке треба замінити на PostgreSQL.
"""
import json
import re
import threading
import time
import uuid
from pathlib import Path

_ID_RE = re.compile(r"^[0-9a-f]{12}$")


class JobStore:
    def __init__(self, root: Path):
        self.root = Path(root) / "jobs"
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._jobs: dict[str, dict] = {}

    def dir(self, job_id: str) -> Path:
        if not _ID_RE.match(job_id):
            raise KeyError(job_id)
        return self.root / job_id

    def create(self, source: dict) -> dict:
        job_id = uuid.uuid4().hex[:12]
        job = {
            "id": job_id,
            "created": time.time(),
            "status": "queued",       # queued → extracting → transcribing → ready | error
            "error": "",
            "source": source,
            "duration": 0,
            "transcript": "",
            "facts": None,            # {"stories": [...]}
            "packages": {},           # platform → {"story_id", "data", "warnings", "issues"}
            "usage": [],              # журнал викликів LLM: модель, токени, вартість
        }
        self.dir(job_id).mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._jobs[job_id] = job
            self._save(job)
        return job

    def get(self, job_id: str) -> dict | None:
        try:
            path = self.dir(job_id) / "job.json"
        except KeyError:
            return None
        with self._lock:
            if job_id in self._jobs:
                return self._jobs[job_id]
            if not path.exists():
                return None
            job = json.loads(path.read_text(encoding="utf-8"))
            # Сервер перезапустили посеред обробки: фонова задача загубилась.
            if job["status"] not in ("ready", "error"):
                job["status"] = "error"
                job["error"] = "Сервер перезапустили під час обробки. Завантажте відео ще раз."
            self._jobs[job_id] = job
            return job

    def update(self, job_id: str, **fields) -> dict:
        with self._lock:
            job = self._jobs[job_id]
            job.update(fields)
            self._save(job)
            return job

    def save(self, job: dict) -> None:
        with self._lock:
            self._save(job)

    def _save(self, job: dict) -> None:
        path = self.dir(job["id"]) / "job.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
