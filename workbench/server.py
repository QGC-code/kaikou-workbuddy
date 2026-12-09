"""Read a KAIKOU SQLite archive through a loopback-only workbench."""

import argparse
from contextlib import closing
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
import webbrowser

from kaikou.scripts import learning_store as archive


from kaikou.scripts import interactions


ASSETS = Path(__file__).resolve().parent / "assets"
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/desktop.css": ("desktop.css", "text/css; charset=utf-8"),
    "/activities.js": ("activities.js", "text/javascript; charset=utf-8"),
    "/desktop.js": ("desktop.js", "text/javascript; charset=utf-8"),
}
LABELS = {
    "material": "语料", "lesson": "课程", "close_reading": "精读", "review": "复习",
    "question": "练习题", "answer": "原答", "feedback": "纠错与升级", "complete": "结课",
    "onboarding": "水平摸底", "pause": "暂停",
}
CSP = "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"


def day_now():
    return datetime.now(archive.BEIJING).date().isoformat()


def _bounded_int(raw, maximum=2**63 - 1):
    if not isinstance(raw, str) or not raw.isascii() or not raw.isdigit():
        raise ValueError("Invalid integer parameter.")
    value = int(raw)
    if value > maximum:
        raise ValueError("Integer parameter out of range.")
    return value


def history_params(parameters):
    lesson = parameters.get("lesson", [None])[0]
    day = parameters.get("date", [None])[0]
    after = _bounded_int(parameters.get("after", ["0"])[0])
    return SimpleNamespace(lesson=lesson, date=day, after=after, limit=100)


def date_list(conn, before):
    rows = conn.execute(
        "SELECT day, COUNT(*) AS count FROM events WHERE (? IS NULL OR day < ?) "
        "GROUP BY day ORDER BY day DESC LIMIT 32", (before, before),
    ).fetchall()
    return {"days": [dict(row) for row in rows[:31]], "older": rows[30]["day"] if len(rows) > 31 else None}


def overview(conn):
    state = archive.get_status(conn)
    today = day_now()
    days = date_list(conn, None)
    due = conn.execute("SELECT COUNT(*) FROM review_items WHERE due <= ?", (today,)).fetchone()[0]
    lessons = conn.execute("SELECT COUNT(DISTINCT lesson_id) FROM events").fetchone()[0]
    today_count = conn.execute("SELECT COUNT(*) FROM events WHERE day = ?", (today,)).fetchone()[0]
    cursor = state["cursor"] or {}
    lesson_id = cursor.get("lesson_id")
    title = None
    if lesson_id:
        row = conn.execute(
            "SELECT body FROM events WHERE lesson_id = ? AND kind IN ('lesson','material') ORDER BY revision LIMIT 1",
            (lesson_id,),
        ).fetchone()
        if row:
            title = json.loads(row["body"]).get("title")
    return {**days, "today": today, "due": due, "lessons": lessons, "today_count": today_count,
            "cursor": state["cursor"], "lesson_title": title, "revision": state["revision"]}


def list_due(conn, offset):
    rows = conn.execute(
        "SELECT id, due, item FROM review_items WHERE due <= ? ORDER BY due, id LIMIT 101 OFFSET ?",
        (day_now(), offset),
    ).fetchall()
    return {"items": [archive.review_item_view(r["id"], r["due"], r["item"]) for r in rows[:100]],
            "next_offset": offset + 100 if len(rows) > 100 else None}


def markdown_export(conn, parameters):
    if not parameters.date and not parameters.lesson:
        raise ValueError("Choose a date or a lesson.")
    conn.execute("BEGIN")
    content = ["# 开口学习档案", "", f"范围：{parameters.date or '完整课程'}", ""]
    if parameters.lesson:
        content += [f"课程：{parameters.lesson}", ""]
    while True:
        page = archive.history(conn, parameters)
        for event in page["events"]:
            label = LABELS.get(event["kind"], event["kind"])
            content += [f"## {label} · {event['day']}", ""]
            for name, value in event["body"].items():
                text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)
                content += [f"**{name}**", "", text, ""]
        if page["next_after"] is None:
            break
        parameters.after = page["next_after"]
    return "\n".join(content).encode("utf-8")


class WorkbenchHTTPServer(ThreadingHTTPServer):
    def __init__(self, database, port):
        self.database = database
        super().__init__(("127.0.0.1", port), WorkbenchHandler)
        self.origin = f"http://127.0.0.1:{self.server_port}"


class WorkbenchHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def respond(self, status, payload, mime, filename=None):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(payload)

    def json(self, status, value):
        self.respond(status, archive.canonical(value).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        if self.headers.get("Host") != self.server.origin.removeprefix("http://"):
            self.json(403, {"error": "此页面仅供本机访问。"})
            return
        if self.headers.get("Origin") not in (None, self.server.origin):
            self.json(403, {"error": "请从工作台页面访问。"})
            return
        try:
            route = urlsplit(self.path)
        except ValueError:
            self.json(400, {"error": "无效的请求路径。"})
            return
        if route.path in STATIC:
            file, mime = STATIC[route.path]
            try:
                self.respond(200, (ASSETS / file).read_bytes(), mime)
            except OSError:
                self.json(404, {"error": "找不到此页面。"})
            return
        query = parse_qs(route.query)
        try:
            with closing(archive.connect(self.server.database)) as conn:
                self.route_data(conn, route.path, query)
        except archive.StoreError as error:
            status = 400 if error.code == "invalid_input" else 503
            self.json(status, {"error": "请求范围有误或档案暂时无法读取。"})
        except ValueError:
            self.json(400, {"error": "请求的日期或记录范围有误。"})
        except (sqlite3.DatabaseError, OSError):
            self.json(503, {"error": "暂时无法读取本地档案，请刷新或重启工作台。"})

    def do_POST(self):
        if self.headers.get("Host") != self.server.origin.removeprefix("http://") or self.headers.get("Origin") != self.server.origin:
            self.json(403, {"error":"请从本机工作台提交。"})
            return
        if self.path != "/api/attempt" or self.headers.get_content_type() != "application/json":
            self.json(400, {"error":"未知的提交方式。"})
            return
        try:
            length = int(self.headers.get("Content-Length","0"))
            if not 0 < length <= 100000:
                raise ValueError("Invalid request length")
            data = archive.parse_document(self.rfile.read(length).decode("utf-8"))
            with closing(archive.connect(self.server.database,writable=True)) as conn:
                conn.execute("BEGIN IMMEDIATE")
                result = interactions.submit(conn,data)
                conn.commit()
            self.json(200,result)
        except archive.StoreError as exc:
            self.json(409 if exc.code in {"revision_conflict","event_conflict"} else 400, {"error":str(exc)})
        except (ValueError,TypeError):
            self.json(400, {"error":"提交内容格式有误。"})
        except (sqlite3.DatabaseError,OSError):
            self.json(503, {"error":"暂时无法确认保存。请用原请求重试。"})

    def route_data(self, conn, path, query):
        if path == "/api/activity":
            conn.execute("BEGIN")
            self.json(200, interactions.active(conn))
        elif path == "/api/insights":
            from kaikou.scripts.evidence_store import report
            conn.execute("BEGIN")
            state = archive.get_status(conn)
            graph_after = _bounded_int(query.get("graph_after", ["0"])[0])
            graph_limit = _bounded_int(query.get("graph_limit", ["500"])[0], 500)
            if not 1 <= graph_limit:
                raise ValueError("Invalid graph pagination.")
            self.json(200,report(conn,(state["cursor"] or {}).get("stage","INPUT"),day_now(),
                                 graph_after=graph_after, graph_limit=graph_limit))
        elif path == "/api/overview":
            conn.execute("BEGIN")
            self.json(200, overview(conn))
        elif path == "/api/dates":
            before = archive.iso_day(query.get("before", [""])[0])
            self.json(200, date_list(conn, before))
        elif path == "/api/history":
            self.json(200, archive.history(conn, history_params(query)))
        elif path == "/api/review":
            offset = _bounded_int(query.get("offset", ["0"])[0])
            self.json(200, list_due(conn, offset))
        elif path == "/export":
            parameters = history_params(query)
            parameters.after = 0
            payload = markdown_export(conn, parameters)
            label = parameters.date if parameters.date and not parameters.lesson else "lesson"
            self.respond(200, payload, "text/markdown; charset=utf-8", f"KAIKOU-{label}.md")
        else:
            self.json(404, {"error": "找不到此页面。"})


def main(database, arguments):
    parser = argparse.ArgumentParser(description=__doc__)
    def port(value):
        if not value.isdigit() or int(value) > 65535:
            raise argparse.ArgumentTypeError("port must be 0-65535")
        return int(value)
    parser.add_argument("--port", type=port, default=8765, help="Use 0 for an available port.")
    parser.add_argument("--no-browser", action="store_true")
    options = parser.parse_args(arguments)
    try:
        archive.init(database)
        try:
            server = WorkbenchHTTPServer(database, options.port)
        except OSError as error:
            if error.errno not in (48, 98, 10048) and getattr(error, "winerror", None) != 10048:
                raise
            server = WorkbenchHTTPServer(database, 0)
    except (ValueError, OSError, sqlite3.DatabaseError) as error:
        print(f"KAIKOU could not start: {error}", flush=True)
        return 1
    with server:
        print(f"KAIKOU {server.origin}/", flush=True)
        if not options.no_browser:
            webbrowser.open(server.origin + "/")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0
