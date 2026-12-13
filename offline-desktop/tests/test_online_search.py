import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from threading import Event
from time import monotonic
from unittest.mock import Mock, patch

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from scan_ui.engine import Engine, Job
from scan_ui.online_search import LIMIT, OnlineSearch
from test_table_interaction import make_snapshot


class OnlineTagSearch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.engine = Engine()
        self.search = OnlineSearch(self.engine)
        self.received = []
        self.more = []
        self.search.results.connect(self.received.append)
        self.search.more_available.connect(self.more.append)

    def wait_for(self, condition):
        deadline = monotonic() + 5
        while not condition():
            self.assertLess(monotonic(), deadline, "timed out waiting for tag search")
            QTest.qWait(5)

    def test_literal_fragment_matches_are_identical_on_page_and_window(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "search.sqlite"
            names = ["Line_1", "LineA1", r"Line\1", "Über", "轴_速度", "轴A速度", "Step[1, 2]", "Run*?"]
            make_snapshot(source, leaves=[(name, "Bool", None, None, "symbolic-only") for name in names], policy=4)
            scan = self.engine.open(Job(lambda _: None), source)
            self.addCleanup(scan.session.close)
            for query, indices in (("ine_1", [0]), (r"INE\1", [2]), ("über", [3]), ("轴_速", [4]),
                                   ("Step[1,2]", [6]), ("*?", [7]), ("%line%1", [0, 1, 2])):
                for action in ("page", "window"):
                    with self.subTest(query=query, action=action):
                        result = scan.session.review(self.engine, None, action=action, query=query, address_prefix=True)
                        self.assertEqual([r["path"] for r in result["rows"]], [names[i] for i in indices])

    def test_searches_entire_snapshot_and_pages_results(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "signals.sqlite"
            leaves = [(f"Channel{i}", "Bool", None, None, "symbolic-only") for i in range(600)]
            leaves.extend([("Pump42Feedback", "Real", 96, "DB8.DBD12", "absolute"),
                           ("Pump1", "Real", 8, "DB8.DBD1", "absolute")])
            make_snapshot(source, block=(8, "Signals", 0), leaves=leaves, policy=4)
            with closing(sqlite3.connect(source)) as db, db:
                db.execute("INSERT INTO blocks VALUES (2,'PLC_2',8,'Other',0)")
                db.execute("INSERT INTO leaves VALUES (2,'Static','Duty','Other.Duty','Real',8,'DB8.DBD1','absolute')")
            scan = self.engine.open(Job(lambda _: None), source)
            self.addCleanup(scan.session.close)
            self.addCleanup(self.search.close)
            self.search.set_source(scan.session)
            self.assertFalse(self.search.timer.isActive())
            self.assertEqual(self.received[-1], [])
            self.search.request("Channel")
            self.wait_for(lambda: len(self.received[-1]) == LIMIT)
            first = self.received[-1]
            self.assertTrue(self.more[-1])
            self.search.load_more()
            self.wait_for(lambda: len(self.received[-1]) == 2 * LIMIT)
            self.assertEqual(self.received[-1][:LIMIT], first)
            self.assertEqual(len({r["id"] for r in self.received[-1]}), 2 * LIMIT)

            self.search.request("42FEED")
            self.wait_for(lambda: len(self.received[-1]) == 1)
            self.assertIn("Pump42Feedback", self.received[-1][0]["symbol"])
            self.assertFalse(self.more[-1])
            self.search.request("db8.dbd1")
            self.wait_for(lambda: len(self.received[-1]) == 3)
            expected = [("PLC_1", "DB8.DBD1"), ("PLC_2", "DB8.DBD1"), ("PLC_1", "DB8.DBD12")]
            self.assertEqual([(r["plc"], r["absolute_address"]) for r in self.received[-1]], expected)
            exact = scan.session.review(self.engine, None, action="window", query="db8.dbd1")
            self.assertEqual(len(exact["rows"]), 2)

    def test_source_change_discards_results_in_flight(self):
        entered, release = Event(), Event()
        self.addCleanup(self.search.close)
        self.addCleanup(release.set)

        def slow_review(*args, **kwargs):
            entered.set()
            release.wait(5)
            return {"rows": [{"id": 1}]}

        old = Mock()
        old.review.side_effect = slow_review
        current = Mock()
        current.review.return_value = {"rows": [{"id": 2}]}
        self.search.set_source(old)
        self.search.request("old")
        self.wait_for(entered.is_set)
        self.search.set_source(current)
        self.search.request("first")
        self.search.request("final")
        release.set()
        self.wait_for(lambda: self.received[-1] == [{"id": 2}])
        self.assertNotIn([{"id": 1}], self.received)
        self.assertEqual(current.review.call_count, 1)
        self.assertEqual(current.review.call_args.kwargs["query"], "final")

    def test_address_windows_keep_exact_matches_and_declaration_order_across_pages(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "addresses.sqlite"
            offsets = [*range(990, 900, -1), 9, 90, 8, 800, 1000]
            leaves = [(f"Value{i}", "Real", 8 * i, f"DB8.DBD{i}", "absolute") for i in offsets]
            make_snapshot(source, block=(8, "Signals", 0), leaves=leaves, policy=4)
            with closing(sqlite3.connect(source)) as db, db:
                db.execute("INSERT INTO blocks VALUES (2,'PLC_2',8,'Other',0)")
                db.execute("INSERT INTO leaves VALUES (2,'Static','Second','Other.Second','Real',72,'DB8.DBD9','absolute')")
            scan = self.engine.open(Job(lambda _: None), source)
            self.addCleanup(scan.session.close)
            def window(**filters):
                return scan.session.review(self.engine, None, action="window", **filters)["rows"]
            all_rows = window(take=1000)
            hidden = next(row for row in all_rows if row["absolute_address"] == "DB8.DBD920")
            scan.session.review(self.engine, None, action="pick_ids", ids=[hidden["id"]], picked=True)
            scan.session.review(self.engine, None, action="delete")
            matches = [row for row in all_rows if row["absolute_address"].startswith("DB8.DBD9") and row != hidden]
            expected = sorted(matches, key=lambda row: row["absolute_address"] != "DB8.DBD9")
            query = dict(query="P#%db8.dbd9", address_prefix=True, take=50)
            self.assertEqual(window(skip=0, **query) + window(skip=50, **query), expected)
            self.assertEqual([row["plc"] for row in expected[:2]], ["PLC_1", "PLC_2"])

    def test_online_partial_addresses_keep_the_db_prefix_after_percent_and_pointer(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "prefix.sqlite"
            leaves = [("Speed", "Real", 0, "DB8.DBD0", "absolute"),
                      ("On", "Bool", 64, "DB8.DBX8.0", "absolute"),
                      ("Off", "Bool", 640, "DB8.DBX80.0", "absolute")]
            make_snapshot(source, block=(8, "Signals", 0), leaves=leaves, policy=4)
            scan = self.engine.open(Job(lambda _: None), source)
            self.addCleanup(scan.session.close)
            for text, expected in (("%DB8.DBD", "DB8.DBD0"), ("P#%DB8.DBX8.", "DB8.DBX8.0")):
                with self.subTest(text=text):
                    rows = scan.session.review(self.engine, None, action="window", query=text, address_prefix=True)["rows"]
                    self.assertEqual([row["absolute_address"] for row in rows], [expected])

    def test_closed_search_ignores_a_queued_completion_from_a_destroyed_job(self):
        entered, release = Event(), Event()
        self.addCleanup(release.set)
        def review(*args, **kwargs):
            entered.set()
            release.wait(5)
            return {"rows": [{"id": 1}]}
        session = Mock()
        session.review.side_effect = review
        self.search.set_source(session)
        self.search.request("tag")
        self.wait_for(entered.is_set)
        job = self.search.job
        release.set()
        self.search.close()
        with patch("sys.excepthook") as errors:
            QCoreApplication.sendPostedEvents(job, QEvent.Type.DeferredDelete)
            QCoreApplication.sendPostedEvents(self.search, QEvent.Type.MetaCall)
        errors.assert_not_called()
        self.assertEqual(self.received, [[]])
