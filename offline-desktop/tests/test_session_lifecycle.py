from threading import Event
from unittest.mock import patch

from scan_ui.engine import Cancelled, Job, Session
from test_table_interaction import SnapshotTableCase


class SessionLifecycle(SnapshotTableCase):
    def test_cancel_a_search_waiting_for_the_shared_reader(self):
        session = Session()
        self.addCleanup(session.close)
        entered = Event()

        def search(job):
            entered.set()
            return session.review(None, job, action="page", query="Speed")

        job = Job(search)
        with session._lock:
            job.start()
            self.assertTrue(entered.wait(2))
            job.cancel()
            stopped_while_busy = job.wait(1000)
        job.wait()
        self.assertTrue(stopped_while_busy)
        self.assertIsInstance(job.error, Cancelled)

    def test_close_stops_catalog_query_before_waiting_for_queued_pick(self):
        self.open_table(2, leaves=[("A", "Bool", 0, "DB8.DBX0.0", "absolute"),
                                   ("B", "Bool", 1, "DB8.DBX0.1", "absolute")],
                        block=(8, "Line", 0), policy=4)
        window = self.window
        session = window.review.session
        original = session.review
        started = Event()

        def blocked_review(engine, job, **request):
            if request.get("query") == "Speed":
                with session._lock:
                    started.set()
                    job.stopped.wait(3)
                    job.check()
            return original(engine, job, **request)

        with patch.object(session, "review", side_effect=blocked_review):
            window.online_search.request("Speed")
            self.wait_for(started.is_set)
            stopped = window.online_search.job.stopped
            window.review.pick(0, 0, 0)
            window.close()
            self.assertTrue(stopped.is_set())
            self.wait_for(lambda: not window.isVisible())
        self.assertFalse(session.path.exists())
        self.assertFalse(window.review.pending_picks)
