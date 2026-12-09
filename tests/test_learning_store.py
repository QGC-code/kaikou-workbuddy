from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import json
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "kaikou" / "scripts" / "learning_store.py"


class LearningStoreCLI(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix="开口 test ")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.db = self.base / "学员 甲" / "learning.sqlite"

    def run_cli(self, *args, request=None, db=None):
        process = subprocess.run(
            [sys.executable, str(SCRIPT), "--db", str(db or self.db), *args],
            input=None if request is None else json.dumps(request, ensure_ascii=False).encode("utf-8"),
            capture_output=True,
            timeout=15,
        )
        self.assertFalse(process.stderr, process.stderr.decode("utf-8", errors="replace"))
        response = json.loads(process.stdout)
        self.assertEqual(process.returncode, 0 if response["ok"] else 1, response)
        return response

    def start(self):
        state = self.run_cli("init")
        self.assertEqual((state["revision"], state["profile"], state["cursor"]), (0, {}, None))

    def question(self, revision=0, *, event_id="lesson1:q1", lesson="lesson1"):
        return {
            "expected_revision": revision,
            "event": {"id": event_id, "lesson_id": lesson, "kind": "question",
                      "body": {"prompt": "What helps you unwind? 😊"}},
            "cursor": {"stage": "OUTPUT", "lesson_id": lesson, "question_id": event_id},
        }

    def answer(self, text="I find walking 很放松.\nAnd it clears my head.  "):
        return {
            "expected_revision": 1,
            "event": {"id": "lesson1:a1", "lesson_id": "lesson1", "kind": "answer",
                      "body": {"answer": text, "question_id": "lesson1:q1"}},
            "cursor": {"stage": "AWAITING_FEEDBACK", "lesson_id": "lesson1",
                       "question_id": "lesson1:q1", "answer_id": "lesson1:a1"},
        }

    def test_exact_question_and_answer_restore_across_processes(self):
        self.start()
        question = self.question()
        self.assertEqual(self.run_cli("commit", request=question)["revision"], 1)
        cursor = self.run_cli("status")["cursor"]
        original = self.run_cli("event", "--id", cursor["question_id"])["event"]["body"]
        self.assertEqual(original, question["event"]["body"])
        answer = self.answer()
        file = self.base / "作答 utf8.json"
        file.write_text(json.dumps(answer, ensure_ascii=False), encoding="utf-8-sig")
        self.assertEqual(self.run_cli("commit", "--input", str(file))["revision"], 2)
        cursor = self.run_cli("status")["cursor"]
        self.assertEqual(cursor["stage"], "AWAITING_FEEDBACK")
        original = self.run_cli("event", "--id", cursor["answer_id"])["event"]["body"]
        self.assertEqual(original, answer["event"]["body"])

    def test_retry_keeps_event_id_and_cursor(self):
        self.start()
        question = self.question()
        self.run_cli("commit", request=question)
        self.run_cli("commit", request=self.answer())
        retry = self.run_cli("commit", request=question)
        self.assertEqual((retry["revision"], retry["event_revision"], retry["reused"]), (2, 1, True))
        self.assertEqual(len(self.run_cli("history")["events"]), 2)
        self.assertEqual(self.run_cli("status")["cursor"]["stage"], "AWAITING_FEEDBACK")
        changed = self.answer("This is a different answer.")
        self.assertEqual(self.run_cli("commit", request=changed)["code"], "event_conflict")

    def test_competing_writers_and_no_partial_insert(self):
        self.start()
        candidates = [self.question(event_id=f"lesson1:q{i}") for i in range(1, 3)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda request: self.run_cli("commit", request=request), candidates))
        self.assertEqual(sum(result["ok"] for result in outcomes), 1)
        rejected = next(result for result in outcomes if not result["ok"])
        self.assertEqual((rejected["code"], rejected["revision"]), ("revision_conflict", 1))
        self.assertEqual(len(self.run_cli("history")["events"]), 1)

    def test_invalid_cursor_rolls_back_event_and_profile(self):
        self.start()
        bad = self.question()
        bad["profile"] = {"goal": "IELTS"}
        bad["cursor"]["question_id"] = "missing"
        self.assertEqual(self.run_cli("commit", request=bad)["code"], "invalid_reference")
        self.assertEqual(self.run_cli("status")["profile"], {})
        self.assertEqual(self.run_cli("status")["revision"], 0)
        self.assertEqual(self.run_cli("history")["events"], [])

    def test_answer_must_point_to_question_from_same_lesson(self):
        self.start()
        self.run_cli("commit", request=self.question(lesson="lesson2"))
        self.assertEqual(self.run_cli("commit", request=self.answer())["code"], "invalid_reference")
        self.assertEqual(len(self.run_cli("history")["events"]), 1)

    def test_independent_databases_and_read_only_never_initializes(self):
        self.start()
        other = self.base / "学员 乙" / "learning.sqlite"
        self.assertEqual(self.run_cli("status", db=other)["code"], "missing_archive")
        self.assertFalse(other.exists())
        self.run_cli("init", db=other)
        self.run_cli("commit", request=self.question())
        self.assertEqual(self.run_cli("history", db=other)["events"], [])
        self.assertEqual(self.run_cli("init")["revision"], 1)

    def test_review_and_date_paging(self):
        self.start()
        q = self.question()
        q["event"]["day"] = "2026-01-01"
        self.run_cli("commit", request=q)
        a = self.answer()
        a["event"]["day"] = "2026-01-01"
        self.run_cli("commit", request=a)
        self.run_cli("commit", request={
            "expected_revision": 2,
            "event": {"id": "lesson1:feedback", "lesson_id": "lesson1", "kind": "feedback",
                      "body": {"upgrade": "Going for a walk helps me unwind."}},
            "cursor": {"stage": "REPAIR_EXPLAIN", "lesson_id": "lesson1"},
            "profile": {"goal": "daily conversation"},
            "review_updates": [
                {"id": "phrase:unwind", "due": "2026-01-02", "level": "S1"},
                {"id": "phrase:clear-my-head", "due": "2026-01-04", "level": "S1"},
            ],
        })
        first = self.run_cli("history", "--date", "2026-01-01", "--lesson", "lesson1", "--limit", "1")
        second = self.run_cli("history", "--date", "2026-01-01", "--after", str(first["next_after"]))
        self.assertEqual([event["kind"] for event in first["events"] + second["events"]], ["question", "answer"])
        self.assertIsNone(second["next_after"])
        due = self.run_cli("due", "--date", "2026-01-02")["items"]
        self.assertEqual([item["id"] for item in due], ["phrase:unwind"])

    def test_backup_is_independent_and_never_overwrites(self):
        self.start()
        self.run_cli("commit", request=self.question())
        destination = self.base / "backup" / "state.sqlite"
        self.assertTrue(self.run_cli("backup", "--to", str(destination))["ok"])
        before = destination.read_bytes()
        self.run_cli("commit", request=self.answer())
        self.assertEqual(self.run_cli("status", db=destination)["cursor"]["stage"], "OUTPUT")
        self.assertEqual(self.run_cli("backup", "--to", str(destination))["code"], "already_exists")
        self.assertEqual(destination.read_bytes(), before)
        self.assertEqual(self.run_cli("backup", "--to", str(self.db))["code"], "already_exists")

    def test_does_not_initialize_a_foreign_database(self):
        self.db.parent.mkdir()
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("CREATE TABLE unrelated_data (name TEXT)")
            conn.commit()
        before = self.db.read_bytes()
        self.assertEqual(self.run_cli("init")["code"], "wrong_archive")
        self.assertEqual(self.db.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
