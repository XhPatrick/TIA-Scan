from PySide6.QtCore import QObject, QTimer, Signal

from .engine import Job


LIMIT = 50


class OnlineSearch(QObject):
    started = Signal()
    results = Signal(object)
    more_available = Signal(bool)
    failed = Signal(str)

    def __init__(self, engine, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.session = None
        self.text = ""
        self.rows = []
        self.has_more = False
        self.job = None
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self._start)

    def set_source(self, session):
        self.session = session
        self.request("")
        self.results.emit([])

    def request(self, text):
        self.timer.stop()
        if self.job is not None:
            self.job.cancel()
        self.text = text.strip()
        self.rows = []
        self.has_more = False
        self.more_available.emit(False)
        if not self.text:
            return
        if self.session is not None:
            self.started.emit()
            self.timer.start(150)
        else:
            self.results.emit([])

    def load_more(self):
        if self.has_more and self.job is None:
            self._start()

    def _start(self):
        if self.job is not None or self.session is None or not self.text:
            return
        session, text, skip = self.session, self.text, len(self.rows)
        def search(job):
            return session.review(self.engine, job, action="window", query=text, address_prefix=True,
                                  skip=skip, take=LIMIT + 1)["rows"]
        self.job = Job(search, self)
        self.job.finished.connect(self._finished)
        self.job.start()
        self.more_available.emit(False)

    def _finished(self):
        job = self.sender()
        if job is None or job is not self.job:
            return
        self.job = None
        job.deleteLater()
        if job.stopped.is_set():
            if not self.timer.isActive():
                self._start()
        elif job.error is not None:
            self.more_available.emit(self.has_more)
            self.failed.emit(str(job.error))
        else:
            self.has_more = len(job.value) > LIMIT
            self.rows = self.rows + job.value[:LIMIT]
            self.more_available.emit(self.has_more)
            self.results.emit(self.rows)

    def close(self):
        self.timer.stop()
        self.session = None
        if self.job is not None:
            self.job.cancel()
            self.job.wait()
            self.job.deleteLater()
            self.job = None
