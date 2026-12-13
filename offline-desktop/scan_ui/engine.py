import json
import os
import subprocess
import sys
from contextlib import contextmanager, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock
from typing import NamedTuple
from weakref import finalize

from PySide6.QtCore import QThread

from .i18n import tr
from .session_view import read_view


class Cancelled(Exception):
    pass


class Job(QThread):
    def __init__(self, action, parent=None, *, quiet=False):
        super().__init__(parent)
        self.action = action
        self.quiet = quiet
        self.stopped = Event()
        self._guard = Lock()
        self._process = None
        self.value = self.error = None

    def cancel(self):
        with self._guard:
            self.stopped.set()
            if self._process is not None:
                self._process.kill()

    @contextmanager
    def interruptible(self, process):
        with self._guard:
            if self.stopped.is_set():
                process.kill()
                raise Cancelled()
            self._process = process
        try:
            yield
        finally:
            with self._guard:
                self._process = None

    def check(self):
        if self.stopped.is_set():
            raise Cancelled()

    def run(self):
        try:
            self.check()
            self.value = self.action(self)
            self.check()
        except Exception as exc:
            self.error = exc


class Scan(NamedTuple):
    session: object
    catalog: dict
    rules: dict | None
    page: dict
    view: dict


class Session:
    def __init__(self):
        self.folder = TemporaryDirectory(prefix="MingcedarScan-")
        self.path = Path(self.folder.name) / "review.sqlite"
        self._lock = Lock()
        self._reader = self._release = None

    def review(self, engine, job, **request):
        payload = (json.dumps(request, ensure_ascii=False) + "\n").encode("utf-8")
        # A cancelled search must be able to leave the queue while another
        # request owns the reader. Selection commits (job=None) wait normally.
        while not self._lock.acquire(timeout=0.05 if job is not None else -1):
            job.check()
        try:
            if job is not None:
                job.check()
            if self._reader is not None and self._reader.poll() is not None:
                self._stop_reader()
            if self._reader is None:
                self._reader = engine.start("review-session", self.path, stdin=subprocess.PIPE, stderr=subprocess.STDOUT)
                self._release = finalize(self, self._reader.communicate)
            reader = self._reader
            line = b""
            try:
                with job.interruptible(reader) if job is not None else nullcontext():
                    reader.stdin.write(payload)
                    reader.stdin.flush()
                    line = reader.stdout.readline()
                    result = json.loads(line)
            except (OSError, ValueError, Cancelled) as error:
                reader.kill()
                self._stop_reader()
                if job is not None:
                    job.check()
                detail = line.decode("utf-8", errors="replace").strip()
                raise RuntimeError(detail or tr("读取器退出，错误码 {code}", code=reader.returncode)) from error
            if isinstance(result, dict) and "error" in result:
                raise RuntimeError(result["error"])
            return result
        finally:
            self._lock.release()

    def _stop_reader(self):
        if self._reader is not None:
            self._release()
            self._reader = self._release = None

    def close(self):
        with self._lock:
            self._stop_reader()
            self.folder.cleanup()


class Engine:
    def __init__(self):
        app = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
        binary = "ssdb.exe" if os.name == "nt" else "ssdb"
        self.path = Path(os.environ.get("SSDB_EXECUTABLE", app / binary))

    def start(self, *args, **pipes):
        if not self.path.is_file():
            raise FileNotFoundError(tr("找不到离线读取器，请完整解压程序包或设置 SSDB_EXECUTABLE。"))
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        return subprocess.Popen([str(self.path), *(str(value) for value in args)],
                                stdout=subprocess.PIPE, creationflags=flags, **pipes)

    def run(self, job, *args):
        job.check()
        with self.start(*args, stderr=subprocess.PIPE, encoding="utf-8", errors="replace") as process:
            with job.interruptible(process):
                out, error = process.communicate()
        job.check()
        if process.returncode:
            raise RuntimeError(error.strip() or tr("读取器退出，错误码 {code}", code=process.returncode))
        return out

    def json(self, job, *args):
        return json.loads(self.run(job, *args))

    def open(self, job, source, options=None):
        session = Session()
        try:
            if options is None:
                self.run(job, "review-init", source, session.path)
                rules = self.json(job, "review-profile", session.path)
                view = read_view(session.path)
            else:
                spec = session.path.with_name("scope.json")
                spec.write_text(json.dumps(options, ensure_ascii=False), encoding="utf-8")
                self.run(job, "review-project", source, session.path, spec)
                rules = options["rules"]
                view = {}
            catalog = self.json(job, "catalog", session.path)
            page = session.review(self, job, action="page", take=500, **view)
            return Scan(session, catalog, rules, page, view)
        except Exception:
            session.close()
            raise
