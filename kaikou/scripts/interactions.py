"""Typed optional lesson activities, plus submission of the current open question."""
import json
import re
from . import adaptive
from . import learning_store as store

CHOICE = {"error_repair", "semantic_contrast"}
STUDY = {"passage_reader", "syntax_explorer", "flashcard", "dashboard"}
# revision is a concurrency token, not content. The store excludes it from its own
# fingerprint, so a retry that reuses requestId must not be judged by it either.
CONTENT = ("task", "index", "raw", "hintStatus", "preparedId")


def content(data):
    return {field: data.get(field) for field in CONTENT}


def validate_nodes(body):
    nodes = body.get("nodes")
    if not isinstance(nodes,list) or not 1 <= len(nodes) <= 12:
        raise ValueError("Expected 1–12 activity nodes")
    store.nonempty_string(body.get("textFallback"),"textFallback")
    for node in nodes:
        store.check_keys(node, {"kind","prompt","detail","options","correct"}, "node")
        kind = node.get("kind")
        if kind not in adaptive.COMPONENTS:
            raise ValueError("Unknown component")
        store.nonempty_string(node.get("prompt"),"prompt")
        if not isinstance(node.get("detail",""),str):
            raise ValueError("Invalid detail")
        if kind in CHOICE or kind == "sentence_builder":
            options = node.get("options")
            if not isinstance(options,list) or not 2<=len(options)<=24 or any(not isinstance(x,str) or not x for x in options):
                raise ValueError("Invalid alternatives")
        if kind in CHOICE and (type(node.get("correct")) is not int or not 0<=node["correct"]<len(options)):
            raise ValueError("Invalid answer key")
        if kind=="transfer_challenge" and set(node)!={"kind","prompt"}:
            raise ValueError("Open question only accepts the exact prompt")
    if any(n["kind"]=="transfer_challenge" for n in nodes) and len(nodes)!=1:
        raise ValueError("Open questions must be shown alone")
    if len(store.canonical(body))>64000:
        raise ValueError("Component budget exceeded")
    return nodes


def active(conn):
    state = store.get_status(conn)
    cursor = state["cursor"] or {}
    view = {"revision":state["revision"], "stage":cursor.get("stage"), "nodes":[]}
    lesson = cursor.get("lesson_id")
    if not lesson:
        return view
    if cursor.get("stage") in ("OUTPUT","RETEST","AWAITING_FEEDBACK"):
        if cursor.get("stage") != "AWAITING_FEEDBACK" and cursor.get("question_id"):
            question = store.verify_event_reference(conn,cursor["question_id"],"question",lesson)
            view.update(task=cursor["question_id"], formal=True, nodes=[{"kind":"transfer_challenge","prompt":question["prompt"]}])
        return view
    row = conn.execute("SELECT id,body FROM events WHERE lesson_id=? AND kind='interaction' ORDER BY revision DESC LIMIT 1",(lesson,)).fetchone()
    if row:
        body = json.loads(row["body"])
        if body.get("stage")!=cursor.get("stage"):
            return view
        try:
            nodes = validate_nodes(body)
        except (TypeError,ValueError):
            return {**view,"fallback":body.get("textFallback","请在聊天中继续本阶段。")}
        view.update(task=row["id"],formal=False,nodes=[{k:v for k,v in n.items() if k!="correct"} for n in nodes])
    return view


def submit(conn, data):
    store.check_keys(data,{"task","index","raw","requestId","revision","hintStatus","preparedId"},"submission")
    key = data.get("requestId")
    if not isinstance(key,str) or not re.fullmatch("[a-zA-Z0-9-]{8,80}",key):
        raise ValueError("Invalid request ID")
    raw = store.nonempty_string(data.get("raw"),"raw")
    if len(raw)>12000 or type(data.get("revision")) is not int or type(data.get("index")) is not int:
        raise ValueError("Invalid submission")
    body = {"submission":data}
    event_id = "ui-"+key
    existing = conn.execute("SELECT revision,body FROM events WHERE id=?",(event_id,)).fetchone()
    if existing:
        saved = json.loads(existing["body"])
        if content(saved.get("submission") or {}) != content(data):
            raise store.StoreError("event_conflict","请求编号已用于另一份作答。")
        return {"id":event_id,"revision":existing["revision"],"result":saved.get("result")}
    view = active(conn)
    if view.get("task")!=data.get("task") or view["revision"]!=data["revision"]:
        raise store.StoreError("revision_conflict","课程已更新，请核对当前题目。")
    if not 0<=data["index"]<len(view["nodes"]):
        raise ValueError("Invalid component")
    cursor = store.get_status(conn)["cursor"]
    lesson = cursor["lesson_id"]
    node = view["nodes"][data["index"]]
    kind = node["kind"]
    body.update(answer=raw, assistance="unknown",component=kind)
    hint_status = data.get("hintStatus")
    if hint_status is not None:
        if view["formal"] or hint_status not in ("prepared","revealed") or raw!=node.get("detail"):
            raise ValueError("Invalid hint")
        if hint_status=="revealed":
            prior = store.verify_event_reference(conn,data.get("preparedId"),"hint",lesson)
            prior_input = prior["submission"]
            if (prior_input["task"],prior_input["index"],prior_input["raw"],prior_input["hintStatus"]) != (data["task"],data["index"],raw,"prepared"):
                raise ValueError("Hint differs from preparation")
        body = {"submission":data,"exactHint":raw,"status":hint_status}
    elif view["formal"]:
        body.update(question_id=data["task"])
        cursor = {**cursor,"stage":"AWAITING_FEEDBACK","answer_id":event_id}
    else:
        body.update(sourceTask=data["task"], assistance="guided")
        if kind in CHOICE:
            task = store.verify_event_reference(conn,data["task"],"interaction",lesson)
            full = task["nodes"][data["index"]]
            if raw not in full["options"]:
                raise ValueError("Select an available option")
            body["result"] = "识别正确" if raw==full["options"][full["correct"]] else "需要再辨析"
    req = {"expected_revision":data["revision"],"cursor":cursor,"event":{"id":event_id,"lesson_id":lesson,
           "kind":"hint" if hint_status else ("answer" if view["formal"] else "activity_attempt"),"body":body}}
    receipt = store.commit_event(conn,req,locked=True)
    return {"id":event_id,"revision":receipt["event_revision"],"result":body.get("result")}

