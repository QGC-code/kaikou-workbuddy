from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest


ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "run.py"
sys.path.insert(0, str(ROOT))
from workbench.server import WorkbenchHandler, WorkbenchHTTPServer


class MemoryRequest:
    def __init__(self, request):
        self.input = BytesIO(request)
        self.output = BytesIO()

    def makefile(self, mode, *_args):
        return self.input if mode == "rb" else self.output

    def sendall(self, data):
        self.output.write(data)


class WorkbenchTest(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory(prefix="开口 workbench ")
        self.addCleanup(self.folder.cleanup)
        self.db = Path(self.folder.name) / "data" / "learning.sqlite"
        self.store("init")
        self.server = SimpleNamespace(database=self.db, origin="http://127.0.0.1:8765")

    def request(self, path, host="127.0.0.1:8765", origin=None):
        headers = [f"GET {path} HTTP/1.0", f"Host: {host}"]
        if origin:
            headers.append(f"Origin: {origin}")
        raw = MemoryRequest(("\r\n".join(headers) + "\r\n\r\n").encode("ascii"))
        WorkbenchHandler(raw, ("127.0.0.1", 1), self.server)
        head, body = raw.output.getvalue().split(b"\r\n\r\n", 1)
        lines = head.decode("utf-8").split("\r\n")
        return int(lines[0].split()[1]), dict(line.split(": ", 1) for line in lines[1:]), body

    def get(self, path):
        status, headers, body = self.request(path)
        self.assertEqual(status, 200, body)
        return headers, body

    def data(self, path):
        return json.loads(self.get(path)[1])

    def store(self, action, request=None):
        result = subprocess.run(
            [sys.executable, "-B", str(RUN), "--db", str(self.db), "store", action],
            input=json.dumps(request, ensure_ascii=False).encode("utf-8") if request is not None else None,
            capture_output=True, check=True, timeout=10,
        )
        return json.loads(result.stdout)

    def commit(self, revision, kind, body, cursor=None, reviews=None, lesson="lesson-one"):
        entry = {"expected_revision": revision,
                 "event": {"id": f"event:{revision}", "lesson_id": lesson, "kind": kind, "body": body}}
        if cursor is not None:
            entry["cursor"] = cursor
        if reviews:
            entry["review_updates"] = reviews
        return self.store("commit", entry)

    def test_ui_assets_and_empty_database(self):
        headers, page = self.get("/")
        self.assertIn("学习工作台", page.decode("utf-8"))
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        for path in ("/desktop.css", "/desktop.js"):
            self.assertTrue(self.get(path)[1])
        overview = self.data("/api/overview")
        self.assertEqual((overview["lessons"], overview["due"], overview["revision"]), (0, 0, 0))
        self.assertEqual(self.data("/api/history")["events"], [])
        self.assertEqual(self.store("status")["revision"], 0)

    def test_agent_write_is_visible_and_exportable(self):
        raw = "I go walking 放松. <script>alert('example')</script>"
        self.commit(0, "material", {"title": "Taking a break", "passage": "Walking helps me relax."})
        self.commit(1, "question", {"prompt": "How do you relax?"}, {
            "stage": "OUTPUT", "lesson_id": "lesson-one", "question_id": "event:1",
        })
        self.commit(2, "answer", {"answer": raw, "question_id": "event:1"}, {
            "stage": "AWAITING_FEEDBACK", "lesson_id": "lesson-one",
            "question_id": "event:1", "answer_id": "event:2",
        })
        answer_overview = self.data("/api/overview")
        self.assertEqual(answer_overview["cursor"]["answer_id"], "event:2")
        self.assertEqual(answer_overview["lesson_title"], "Taking a break")
        self.commit(3, "feedback", {"upgrade": "Going for a walk helps me unwind.", "answer_id": "event:2"}, {
            "stage": "REPAIR_EXPLAIN", "lesson_id": "lesson-one",
        }, [{"id": "unwind", "expression": "unwind", "meaning": "放松", "due": "2000-01-01"}])
        overview = self.data("/api/overview")
        self.assertEqual((overview["today_count"], overview["lessons"], overview["due"]), (4, 1, 1))
        events = self.data("/api/history?lesson=lesson-one")["events"]
        self.assertEqual(events[2]["body"]["answer"], raw)
        self.assertIn("unwind", events[3]["body"]["upgrade"])
        self.assertEqual(self.data("/api/review")["items"][0]["expression"], "unwind")
        headers, exported = self.get("/export?lesson=lesson-one")
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertIn(raw, exported.decode("utf-8"))
        self.assertEqual(self.store("status")["cursor"]["stage"], "REPAIR_EXPLAIN")

    def test_workbench_data_stays_on_loopback_and_validates_routes(self):
        with WorkbenchHTTPServer(self.db, 0) as listener:
            self.assertEqual(listener.server_address[0], "127.0.0.1")
            self.assertGreater(listener.server_port, 0)
        self.assertEqual(self.request("/api/overview", host="example.invalid")[0], 403)
        self.assertEqual(self.request("/api/overview", origin="https://example.invalid")[0], 403)
        for path, status in [("/api/history?date=invalid", 400),
                             ("/export", 400), ("/%2e%2e/data/learning.sqlite", 404)]:
            self.assertEqual(self.request(path)[0], status)

    def test_default_path_uses_project_not_invocation_directory(self):
        project = Path(self.folder.name) / "开口 项目"
        project.mkdir()
        for folder in ("kaikou", "workbench"):
            shutil.copytree(ROOT / folder, project / folder, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(RUN, project / "run.py")
        cmd = [sys.executable, "-B", str(project / "run.py"), "store", "init"]
        subprocess.run(cmd, cwd=self.folder.name, capture_output=True, check=True, timeout=10)
        self.assertTrue((project / "data" / "learning.sqlite").is_file())
        self.assertEqual(self.store("status")["revision"], 0)


if __name__ == "__main__":
    unittest.main()
