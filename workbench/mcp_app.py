"""Optional stdio MCP Apps adapter. Run: python run.py [--db PATH] mcp"""
from contextlib import closing
import json
import sys

from kaikou.scripts import interactions, learning_store as archive
from .server import ASSETS

URI = "ui://kaikou/activity-v4.html"
MIME = "text/html;profile=mcp-app"
READ = "read_activity"
WRITE = "submit_activity"
INPUT = {"type":"object","properties":{"task":{"type":"string"},"index":{"type":"integer"},
         "hintStatus":{"enum":["prepared","revealed"]},"preparedId":{"type":"string"},
         "raw":{"type":"string"},"requestId":{"type":"string"},"revision":{"type":"integer"}},
         "required":["task","index","raw","requestId","revision"],"additionalProperties":False}


def resource():
    css = (ASSETS/"desktop.css").read_text(encoding="utf8")
    scripts = [(ASSETS/name).read_text(encoding="utf8") for name in ("bridge.js","activities.js")]
    return ('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" '
            'content="width=device-width,initial-scale=1"><title>开口练习</title><style>'+css+
            '</style><main><section id="activity" aria-label="当前学习活动"></section></main>'+
            ''.join('<script>'+src+'</script>' for src in scripts)+'</html>')


def dispatch(db, method, params):
    if not isinstance(params, dict):
        raise ValueError("params must be an object")
    if method=="initialize":
        return {"protocolVersion":params["protocolVersion"] if params.get("protocolVersion") in
                ("2024-11-05","2025-03-26","2025-06-18","2025-11-25") else "2025-11-25",
                "capabilities":{"tools":{},"resources":{}},"serverInfo":{"name":"kaikou-workbench","version":"4.0.0-rc.1"}}
    if method=="ping":
        return {}
    if method=="tools/list":
        return {"tools":[{"name":READ,"description":"Read current lesson activity and open its optional interface.",
                "inputSchema":{"type":"object","properties":{},"additionalProperties":False},
                "_meta":{"ui":{"resourceUri":URI}},"annotations":{"readOnlyHint":True}},
                {"name":WRITE,"description":"Save a learner's explicitly submitted original. Reuse requestId on retry.",
                 "inputSchema":INPUT,"annotations":{"idempotentHint":True,"destructiveHint":False},
                 "_meta":{"ui":{"visibility":["app","model"]}}}]}
    if method=="resources/list":
        return {"resources":[{"uri":URI,"name":"KAIKOU activity","mimeType":MIME}]}
    if method=="resources/read" and params.get("uri")==URI:
        return {"contents":[{"uri":URI,"mimeType":MIME,"text":resource(),"_meta":{"ui":{"csp":{"connectDomains":[],"resourceDomains":[]}}}}]}
    if method=="tools/call":
        name = params.get("name")
        if name not in (READ,WRITE):
            raise ValueError("Unknown tool")
        try:
            with closing(archive.connect(db,writable=name==WRITE)) as conn:
                if name==READ:
                    conn.execute("BEGIN")
                    result = interactions.active(conn)
                else:
                    arguments = params.get("arguments")
                    if not isinstance(arguments, dict):
                        raise ValueError("arguments must be an object")
                    conn.execute("BEGIN IMMEDIATE")
                    result = interactions.submit(conn, arguments)
                    conn.commit()
            return {"structuredContent":result,"content":[{"type":"text","text":json.dumps(result,ensure_ascii=False)}]}
        except (ValueError,OSError,archive.sqlite3.DatabaseError) as error:
            return {"isError":True,"content":[{"type":"text","text":str(error)}]}
    raise LookupError("Unknown method or resource")


def main(db):
    archive.init(db)
    for line in sys.stdin.buffer:
        request = {}
        try:
            request = json.loads(line)
            if not isinstance(request,dict) or request.get("jsonrpc")!="2.0":
                raise ValueError("Invalid JSON-RPC request")
            if "id" not in request:
                continue
            result = {"result":dispatch(db,request["method"],request.get("params",{}))}
        except (ValueError,TypeError,LookupError) as error:
            result = {"error":{"code":-32601 if type(error) is LookupError else -32602,"message":str(error)}}
        response = {"jsonrpc":"2.0","id":request.get("id") if isinstance(request,dict) else None,**result}
        sys.stdout.buffer.write((archive.canonical(response)+"\n").encode("utf8"))
        sys.stdout.buffer.flush()
    return 0

