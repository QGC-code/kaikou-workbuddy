#!/usr/bin/env python3
"""KAIKOU 网页版本地服务：托管 index.html，并代理 /api/chat 到用户配置的 OpenAI 兼容接口。

零依赖，仅 Python 标准库。用法：python server.py [端口]（默认 8765）
Key 由浏览器随请求发来，仅转发到请求中配置的 baseUrl，不落盘、不记录。
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
INDEX = ROOT / "index.html"
# 与对话框 skill / 工作台共用同一档案：仓库根 data/learning.sqlite（与 run.py 同路径逻辑）。
# 单独拷走 web/ 静态发布时仓库代码不存在，档案端点自动禁用，页面降级 localStorage。
DB = Path(os.environ.get("KAIKOU_DB", REPO / "data" / "learning.sqlite"))
sys.path.insert(0, str(REPO))
try:
    from kaikou.scripts import learning_store as archive
    from kaikou.scripts.evidence_store import report as evidence_report
except Exception:  # noqa: BLE001 - 静态发布无仓库代码时降级
    archive = None


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # 不记录请求内容，避免 Key 进日志
        sys.stderr.write("%s %s\n" % (self.command, self.path))

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _archive_ok(self):
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        return host.split(":")[0] in ("127.0.0.1", "localhost") and (
            origin is None or origin.split("//")[-1].split(":")[0] in ("127.0.0.1", "localhost"))

    def _archive_get(self):
        if archive is None:
            self._send(404, json.dumps({"error": "archive unavailable"})); return
        if not self._archive_ok():
            self._send(403, json.dumps({"error": "archive is loopback only"})); return
        try:
            archive.init(DB)
            from contextlib import closing
            from datetime import datetime
            with closing(archive.connect(DB)) as conn:
                conn.execute("BEGIN")
                state = archive.get_status(conn)
                today = datetime.now(archive.BEIJING).date().isoformat()
                due = [archive.review_item_view(r[0], r[1], r[2]) for r in conn.execute(
                    "SELECT id, due, item FROM review_items WHERE due <= ? ORDER BY due, id LIMIT 100", (today,))]
                stage = (state["cursor"] or {}).get("stage", "INPUT")
                try:
                    insights = evidence_report(conn, stage, today)
                except Exception:  # noqa: BLE001
                    insights = None
                recent = [archive.public_event(r) for r in conn.execute(
                    "SELECT id, revision, lesson_id, kind, day, occurred_at, body FROM events "
                    "ORDER BY revision DESC LIMIT 20")]
            self._send(200, json.dumps({"revision": state["revision"], "cursor": state["cursor"],
                "profile": state["profile"], "today": today, "due": due,
                "insights": insights, "recentEvents": recent}, ensure_ascii=False))
        except Exception as e:  # noqa: BLE001
            self._send(503, json.dumps({"error": "档案读取失败：" + str(e)}, ensure_ascii=False))

    def _archive_commit(self):
        if archive is None:
            self._send(404, json.dumps({"error": "archive unavailable"})); return
        if not self._archive_ok():
            self._send(403, json.dumps({"error": "archive is loopback only"})); return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 < length <= 2_000_000:
                raise ValueError("请求体大小不合法")
            payload = archive.parse_document(self.rfile.read(length).decode("utf-8"))
            if "apiKey" in json.dumps(payload):
                raise ValueError("档案不得包含 API Key")
            archive.init(DB)
            from contextlib import closing
            with closing(archive.connect(DB, writable=True)) as conn:
                receipt = archive.commit_event(conn, payload)
                state = archive.get_status(conn)
            self._send(200, json.dumps({"receipt": receipt, "revision": state["revision"],
                "cursor": state["cursor"], "profile": state["profile"]}, ensure_ascii=False))
        except archive.StoreError as e:
            code = 409 if e.code in ("revision_conflict", "event_conflict") else 400
            self._send(code, json.dumps({"error": str(e), "code": e.code, **e.details}, ensure_ascii=False))
        except Exception as e:  # noqa: BLE001
            self._send(400, json.dumps({"error": "档案写入失败：" + str(e)}, ensure_ascii=False))

    def do_GET(self):
        if self.path == "/api/archive":
            self._archive_get()
        elif self.path in ("/", "/index.html"):
            self._send(200, INDEX.read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/healthz":
            self._send(200, json.dumps({"ok": True}))
        else:
            self._send(404, json.dumps({"error": "not found"}))

    def do_POST(self):
        if self.path == "/api/archive/commit":
            self._archive_commit(); return
        if self.path == "/api/test":
            try:
                length = int(self.headers.get("Content-Length") or 0)
                payload = json.loads(self.rfile.read(length) or b"{}")
                base = str(payload["baseUrl"]).rstrip("/")
                if not base.startswith(("http://", "https://")):
                    raise ValueError("baseUrl 必须以 http:// 或 https:// 开头")
                # 最小对话请求验证 Key+模型（部分兼容接口无 /models 或返回 405）
                req = urllib.request.Request(
                    base + "/chat/completions",
                    data=json.dumps({
                        "model": payload["model"],
                        "messages": [{"role": "user", "content": "ping"}],
                        "max_tokens": 1,
                        "stream": False,
                    }).encode("utf-8"),
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": "Bearer " + str(payload["apiKey"]),
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=30) as resp:
                    self._send(resp.status, resp.read())
            except urllib.error.HTTPError as e:
                self._send(e.code, e.read() or json.dumps({"error": str(e)}))
            except Exception as e:  # noqa: BLE001
                self._send(502, json.dumps({"error": "代理转发失败：" + str(e)}, ensure_ascii=False))
            return
        if self.path != "/api/chat":
            self._send(404, json.dumps({"error": "not found"}))
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(length) or b"{}")
            base = str(payload["baseUrl"]).rstrip("/")
            if not base.startswith(("http://", "https://")):
                raise ValueError("baseUrl 必须以 http:// 或 https:// 开头")
            upstream = urllib.request.Request(
                base + "/chat/completions",
                data=json.dumps({
                    "model": payload["model"],
                    "messages": payload["messages"],
                    "temperature": 0.7,
                    "stream": bool(payload.get("stream")),
                }).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": "Bearer " + str(payload["apiKey"]),
                },
                method="POST",
            )
            with urllib.request.urlopen(upstream, timeout=120) as resp:
                ctype = resp.headers.get("Content-Type", "application/json; charset=utf-8")
                if "text/event-stream" in ctype:
                    self.send_response(resp.status)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    while True:
                        chunk = resp.read(4096)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        self.wfile.flush()
                else:
                    self._send(resp.status, resp.read(), ctype)
        except urllib.error.HTTPError as e:
            self._send(e.code, e.read() or json.dumps({"error": str(e)}))
        except Exception as e:  # noqa: BLE001 - 把错误如实回给页面
            self._send(502, json.dumps({"error": "代理转发失败：" + str(e)}, ensure_ascii=False))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="KAIKOU 网页版（与对话框共用 data/learning.sqlite）")
    ap.add_argument("port", nargs="?", type=int, default=8765)
    ap.add_argument("--db", type=Path, default=None, help="档案路径，默认仓库根 data/learning.sqlite")
    args = ap.parse_args()
    if args.db:
        DB = args.db.resolve()
    print(f"KAIKOU 网页版：http://127.0.0.1:{args.port}  档案：{DB if archive else '不可用（纯本地记录）'}（Ctrl+C 退出）")
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
