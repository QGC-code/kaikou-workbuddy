import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from kaikou.scripts import learning_store as archive, evidence_store


class ReviewHardeningTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "test.sqlite"
        archive.init(self.db)
        self.conn = archive.connect(self.db, writable=True)
        self.addCleanup(self.conn.close)

    def commit(self, kind, key, body, **extra):
        data = {"event": {"id": key, "kind": kind, "lesson_id": "lesson", "body": body},
                "expected_revision": archive.get_status(self.conn)["revision"], **extra}
        return archive.commit_event(self.conn, data)

    def test_reserved_adaptive_prefix_cannot_be_written_manually(self):
        with self.assertRaises(archive.StoreError):
            self.commit("lesson", "seed", {"title": "x"},
                        review_updates=[{"id": "adaptive:really", "due": "2020-01-01"}])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM review_items").fetchone()[0], 0)

    def test_locked_commit_does_not_commit_or_roll_back_outer_transaction(self):
        self.commit("question", "q", {"prompt": "How?"})
        request = {"expected_revision": 0,
                   "event": {"id": "q", "kind": "question", "lesson_id": "lesson",
                             "body": {"prompt": "How?"}}}
        self.conn.execute("BEGIN IMMEDIATE")
        self.conn.execute("INSERT INTO review_items VALUES ('outer', '2020-01-01', '{}')")
        reused = archive.commit_event(self.conn, request, locked=True)
        self.assertTrue(reused["reused"])
        self.assertTrue(self.conn.in_transaction)  # outer transaction still owned by caller
        self.conn.rollback()
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM review_items WHERE id='outer'").fetchone()[0], 0)
        # A failing locked commit rolls back only to its savepoint.
        self.conn.execute("BEGIN IMMEDIATE")
        self.conn.execute("INSERT INTO review_items VALUES ('outer', '2020-01-01', '{}')")
        with self.assertRaises(archive.StoreError):
            archive.commit_event(self.conn, {**request, "expected_revision": 99,
                                             "event": {**request["event"], "id": "q2"}},
                                 locked=True)
        self.assertEqual(self.conn.execute(
            "SELECT COUNT(*) FROM review_items WHERE id='outer'").fetchone()[0], 1)
        self.conn.rollback()

    def test_legacy_scalar_and_partial_payloads_are_normalised(self):
        self.conn.execute("INSERT INTO review_items VALUES ('legacy-a', '2020-01-01', '\"oops\"')")
        self.conn.execute("INSERT INTO review_items VALUES ('legacy-b', '2020-01-02', '{\"text\": \"x\"}')")
        self.conn.commit()
        report = evidence_store.report(self.conn, "INPUT", "2026-01-01")
        self.assertEqual([i["id"] for i in report["reviewSchedule"]["legacyDue"]],
                         ["legacy-a", "legacy-b"])
        self.assertEqual(report["reviewSchedule"]["legacyDueTotal"], 2)
        self.assertEqual(report["plan"]["reviewTargets"], ["legacy-a", "legacy-b"])

    def test_oversized_cursors_raise_value_error_not_overflow(self):
        evidence_store.initialize(self.conn)
        self.conn.commit()
        with self.assertRaises(ValueError):
            evidence_store.report(self.conn, "INPUT", "2026-01-01", graph_after=10 ** 30)
        args = type("A", (), {"date": None, "lesson": None, "after": 10 ** 30, "limit": 10})()
        with self.assertRaises(archive.StoreError):
            archive.history(self.conn, args)

    def test_corrupt_snapshot_is_a_structured_error(self):
        evidence_store.initialize(self.conn)
        self.conn.execute("INSERT INTO adaptive_targets VALUES ('t', 1, 'not-json')")
        self.conn.commit()
        with self.assertRaisesRegex(ValueError, "corrupt adaptive snapshot"):
            evidence_store.sync_review_schedule(self.conn)
        self.conn.rollback()
        with self.assertRaisesRegex(ValueError, "corrupt adaptive snapshot"):
            evidence_store.report(self.conn, "INPUT", "2026-01-01")


if __name__ == "__main__":
    unittest.main()
