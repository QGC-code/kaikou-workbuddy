import json
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from kaikou.scripts import learning_store as archive, interactions, evidence_store
from workbench.mcp_app import dispatch, URI


class ActivityTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db=Path(folder.name)/"test.sqlite"
        archive.init(self.db)
        self.conn=archive.connect(self.db,writable=True)
        self.addCleanup(self.conn.close)

    def commit(self,kind,key,body,cursor=None):
        data={"event":{"id":key,"kind":kind,"lesson_id":"lesson","body":body},
              "expected_revision":archive.get_status(self.conn)["revision"]}
        if cursor is not None:
            data["cursor"]=cursor
        return archive.commit_event(self.conn,data)

    def command(self,data):
        result=dispatch(self.db,"tools/call",{"name":"submit_activity","arguments":data})
        if result.get("isError"):
            raise ValueError(result["content"][0]["text"])
        return result["structuredContent"]

    def test_exact_answer_receipt_and_replay(self):
        self.commit("question","q",{"prompt":"How would you decide?","target":"secret"},
                    {"stage":"OUTPUT","question_id":"q","lesson_id":"lesson"})
        view=interactions.active(self.conn)
        self.assertNotIn("secret",str(view))
        attempt=dict(task="q",index=0,raw="  I 觉得 so.\nReally. ",revision=1,requestId="answer-001")
        receipt=self.command(attempt)
        self.assertEqual(self.command(attempt),receipt)
        with self.assertRaises(ValueError):
            self.command({**attempt,"raw":"replacement"})
        self.assertEqual(archive.get_status(self.conn)["cursor"]["stage"],"AWAITING_FEEDBACK")
        obs=dict(sourceAttemptId=receipt["id"],targetId="really",dimension="production",kind="production_observed",
                 verdict="correct",assistance="unknown",contextId="daily",evidenceQuote="Really")
        with self.assertRaises(ValueError):
            self.commit("learning_evidence","invalid",{**obs,"kind":"transfer"})
        self.commit("learning_evidence","ev1",obs)
        report=evidence_store.report(self.conn,"AWAITING_FEEDBACK","2026-01-01")
        self.assertEqual(report["graph"][0]["source"],"ev1")
        self.assertEqual(report["targets"]["really"]["level"],0)
        with self.assertRaisesRegex(ValueError,"duplicate evidence"):
            self.commit("learning_evidence","duplicate",obs)
        dest=self.db.with_suffix(".backup")
        archive.backup(self.conn,dest)
        with closing(archive.connect(dest)) as backup:
            self.assertEqual(archive.get_status(backup),archive.get_status(self.conn))
            saved=archive.verify_event_reference(backup,receipt["id"],"answer","lesson")
            self.assertEqual(saved["answer"],attempt["raw"])
        self.assertEqual(receipt,self.command(attempt))

    def test_component_budget_hint_reveal_and_retry(self):
        cursor={"stage":"REVIEW","lesson_id":"lesson"}
        body={"stage":"REVIEW","textFallback":"whole lesson","nodes":[{"kind":"flashcard","prompt":"recall","detail":"chunk"},
              {"kind":"semantic_contrast","prompt":"choose","options":["in","on"],"correct":0}]}
        self.commit("interaction","task",body,cursor)
        self.assertNotIn("correct",interactions.active(self.conn)["nodes"][1])
        data=dict(task="task",index=0,raw="chunk",requestId="prepare-1",revision=1,hintStatus="prepared")
        prepared=self.command(data)
        row=self.conn.execute("SELECT body FROM events WHERE kind='hint'").fetchone()
        self.assertEqual(json.loads(row[0])["status"],"prepared")
        self.command({**data,"requestId":"reveal-01","revision":2,"hintStatus":"revealed","preparedId":prepared["id"]})
        choice=dict(task="task",index=1,raw="on",requestId="attempt-1",revision=3)
        self.assertEqual(self.command(choice)["result"],"需要再辨析")
        self.assertEqual(self.command({**choice,"raw":"in","requestId":"attempt-2","revision":4})["result"],"识别正确")
        self.assertEqual(archive.get_status(self.conn)["cursor"],cursor)
        self.commit("interaction","bad",{**body,"nodes":body["nodes"]*7})
        self.assertEqual(interactions.active(self.conn)["fallback"],"whole lesson")
        self.assertEqual(interactions.active(self.conn)["nodes"],[])
        self.assertEqual(dispatch(self.db,"resources/read",{"uri":URI})["contents"][0]["mimeType"],"text/html;profile=mcp-app")

    def test_replay_survives_a_moved_revision(self):
        """A lost receipt must reconcile by requestId alone, never by revision."""
        self.commit("question","q",{"prompt":"How would you decide?"},
                    {"stage":"OUTPUT","question_id":"q","lesson_id":"lesson"})
        attempt=dict(task="q",index=0,raw="  I 觉得 so.\nReally. ",revision=1,requestId="answer-001")
        receipt=self.command(attempt)
        # The archive moves on while the receipt is still in flight.
        self.commit("interaction","task",{"stage":"AWAITING_FEEDBACK","textFallback":"fb",
                  "nodes":[{"kind":"flashcard","prompt":"recall","detail":"chunk"}]})
        for revision in (1,2,99):
            with self.subTest(revision=revision):
                replay=dict(attempt,revision=revision)
                self.assertEqual(self.command(replay),receipt)
        # A genuinely different answer under the same requestId is still a conflict.
        with self.assertRaises(ValueError):
            self.command(dict(attempt,revision=99,raw="a different answer"))
        self.assertEqual(len(self.conn.execute("SELECT 1 FROM events WHERE kind='answer'").fetchall()),1)

    def test_hint_replay_survives_a_moved_revision(self):
        cursor={"stage":"REVIEW","lesson_id":"lesson"}
        body={"stage":"REVIEW","textFallback":"whole lesson",
              "nodes":[{"kind":"flashcard","prompt":"recall","detail":"chunk"}]}
        self.commit("interaction","task",body,cursor)
        data=dict(task="task",index=0,raw="chunk",requestId="prepare-1",revision=1,hintStatus="prepared")
        prepared=self.command(data)
        reveal=dict(data,requestId="reveal-01",revision=2,hintStatus="revealed",preparedId=prepared["id"])
        confirmed=self.command(reveal)
        for revision in (2,7,99):
            with self.subTest(revision=revision):
                self.assertEqual(self.command(dict(reveal,revision=revision)),confirmed)
        with self.assertRaises(ValueError):
            self.command(dict(reveal,revision=99,raw="other"))
        self.assertEqual(len(self.conn.execute("SELECT 1 FROM events WHERE kind='hint'").fetchall()),2)

