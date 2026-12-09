import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from kaikou.scripts import learning_store as archive, evidence_store


class ReviewLinkageTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "test.sqlite"
        archive.init(self.db)
        self.conn = archive.connect(self.db, writable=True)
        self.addCleanup(self.conn.close)
        self.n = 0

    def commit(self, kind, key, body, **extra):
        data = {"event": {"id": key, "kind": kind, "lesson_id": "lesson", "body": body},
                "expected_revision": archive.get_status(self.conn)["revision"], **extra}
        return archive.commit_event(self.conn, data)

    def answer_with_evidence(self, target, kind="guided_production", verdict="correct",
                             assistance="guided", quote="Really"):
        self.n += 1
        qid, aid = f"q{self.n}", f"a{self.n}"
        self.commit("question", qid, {"prompt": "How?"})
        self.commit("answer", aid, {"answer": f"{quote} useful chunk {self.n}.",
                                    "question_id": qid, "assistance": assistance})
        obs = dict(sourceAttemptId=aid, targetId=target, dimension="production",
                   kind=kind, verdict=verdict, assistance=assistance,
                   contextId="daily", evidenceQuote=quote)
        self.commit("learning_evidence", f"ev{self.n}", obs)
        return aid

    def review_rows(self):
        return {r[0]: (r[1], json.loads(r[2])) for r in
                self.conn.execute("SELECT id, due, item FROM review_items")}

    def test_evidence_syncs_review_items_and_not_observed_keeps_due(self):
        self.answer_with_evidence("really")
        rows = self.review_rows()
        self.assertIn("adaptive:really", rows)
        due, item = rows["adaptive:really"]
        self.assertEqual((item["targetId"], item["level"], item["source"]), ("really", 3, "adaptive"))
        # not_observed must not move/reset the schedule (T15/T17)
        self.answer_with_evidence("really", kind="not_observed", verdict="not_observed",
                                  assistance="unknown")
        self.assertEqual(self.review_rows()["adaptive:really"][0], due)
        # retrieval failure resets to the 1-day step (due recomputed, row kept)
        self.answer_with_evidence("really", kind="retrieval_failure", verdict="incorrect",
                                  assistance="unknown")
        item = self.review_rows()["adaptive:really"][1]
        self.assertEqual(item["step"], 0)

    def test_legacy_review_items_preserved_and_merged_in_plan(self):
        self.commit("lesson", "legacy-seed", {"title": "old"},
                    review_updates=[{"id": "legacy-1", "due": "2020-01-01", "text": "old chunk"}])
        self.answer_with_evidence("really")
        rows = self.review_rows()
        self.assertEqual(rows["legacy-1"][1]["text"], "old chunk")  # untouched
        report = evidence_store.report(self.conn, "INPUT", "2999-01-01")
        self.assertEqual([i["id"] for i in report["reviewSchedule"]["legacyDue"]], ["legacy-1"])
        self.assertIn("legacy-1", report["plan"]["reviewTargets"])
        self.assertIn("really", report["plan"]["reviewTargets"])
        self.assertEqual(report["reviewSchedule"]["mergedTargets"], report["plan"]["reviewTargets"])

    def test_sync_reviews_backfills_after_upgrade(self):
        self.answer_with_evidence("really")
        self.conn.execute("DELETE FROM review_items WHERE id LIKE 'adaptive:%'")
        self.conn.commit()
        self.assertEqual(self.review_rows(), {})
        self.assertEqual(evidence_store.sync_review_schedule(self.conn), 1)
        self.conn.commit()
        self.assertIn("adaptive:really", self.review_rows())
        self.assertEqual(evidence_store.sync_review_schedule(self.conn), 1)  # idempotent
        self.conn.commit()

    def test_graph_pagination_and_aggregates(self):
        for i in range(5):
            self.answer_with_evidence(f"target-{i}")
        page1 = evidence_store.report(self.conn, "INPUT", "2999-01-01", graph_limit=2)
        self.assertEqual((len(page1["graph"]), page1["graphTotal"]), (2, 5))
        self.assertIsNotNone(page1["graphNextAfter"])
        page2 = evidence_store.report(self.conn, "INPUT", "2999-01-01",
                                      graph_after=page1["graphNextAfter"], graph_limit=2)
        page3 = evidence_store.report(self.conn, "INPUT", "2999-01-01",
                                      graph_after=page2["graphNextAfter"], graph_limit=2)
        self.assertEqual(len(page3["graph"]), 1)
        self.assertIsNone(page3["graphNextAfter"])
        sources = [e["source"] for e in page1["graph"] + page2["graph"] + page3["graph"]]
        self.assertEqual(len(set(sources)), 5)
        self.assertEqual(page1["observedDimensions"], {"production": 5})
        with self.assertRaises(ValueError):
            evidence_store.report(self.conn, "INPUT", "2999-01-01", graph_limit=501)


if __name__ == "__main__":
    unittest.main()
