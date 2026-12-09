"""Replay identical synthetic lesson content on v0.3.0 and candidate through real store APIs.
No model or host call. Test both databases with the exact same event stream.
"""
import hashlib
import json
from contextlib import closing
from pathlib import Path
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
import types

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from kaikou.scripts import learning_store as current

first="I usually compare prices before I buy a tool."
second="That said, a reliable tool can save me time."
passage=first+" "+second
analysis=[
    dict(original=first,translation="我买工具前通常会比较价格。",syntax="主句 I compare prices；before 引导时间从句。",
         chunks=["compare prices"],assembly=["I compare prices.",first],examples=["I compare prices before booking a flight.","We compare quotes before signing."]),
    dict(original=second,translation="话虽如此，可靠的工具可以帮我省时间。",syntax="That said 为让步状语；主句 tool can save me time。",
         chunks=["That said","save someone time"],assembly=["A tool saves time.",second],examples=["That said, renting may suit us.","A clear agenda can save everyone time."])]
prompt="How do you choose tools for a project?"
raw="  I compare the price 也看质量.\nI want something reliable."
upgrade="I compare prices and check quality before choosing a tool."
repair=[dict(original=upgrade,translation="选工具之前，我会比较价格、检查质量。",syntax="主语 I，compare 与 check 并列，before 引出时间。",chunks=["check quality"],assembly=["I compare prices.",upgrade],examples=["We check references before hiring.","I compare routes before driving."])]
steps=[
    ("lesson","EXPLAIN",{"passage":passage}),("close_reading","REVIEW",{"sentences":analysis}),
    ("review","READY",{"text":passage}),("question","OUTPUT",{"prompt":prompt}),
    ("answer","AWAITING_FEEDBACK",{"question_id":"e3","answer":raw}),
    ("feedback","REPAIR_EXPLAIN",{"answer_id":"e4","corrections":"compare prices; check quality","upgrade":upgrade,"illustrative":[]}),
    ("close_reading","REPAIR_REVIEW",{"sentences":repair}),("review","REPAIR_READY",{"text":upgrade}),
    ("question","RETEST",{"prompt":"How would you choose a supplier?"}),
    ("answer","AWAITING_FEEDBACK",{"question_id":"e8","answer":"I would compare quotes."}),
    ("complete","COMPLETE",{"text":"Compare quotes observed. Help unknown."})]


def replay(module, db):
    module.init(db)
    tic=time.perf_counter_ns()
    for i,(kind,stage,body) in enumerate(steps):
        with closing(module.connect(db,writable=True)) as conn:
            cursor={"lesson_id":"course","stage":stage}
            if kind=="question":cursor["question_id"]="e"+str(i)
            if kind=="answer":cursor.update(question_id=body["question_id"],answer_id="e"+str(i))
            req={"event":{"id":"e"+str(i),"kind":kind,"lesson_id":"course","day":"2026-01-01","body":body},
                 "expected_revision":i,"cursor":cursor}
            module.commit_event(conn,req)
        with closing(module.connect(db)) as conn:
            assert module.get_status(conn)["cursor"]==cursor
            rows=module.history(conn,types.SimpleNamespace(date=None,lesson="course",after=0,limit=100))["events"]
            assert [r["body"] for r in rows]==[s[2] for s in steps[:i+1]]
    return (time.perf_counter_ns()-tic)/1e6


if __name__=="__main__":
    base=types.ModuleType("baseline")
    exec(subprocess.check_output(["git","show","fbab722b46a1cb4d3caff55c279e107c4e317021:kaikou/scripts/learning_store.py"],cwd=ROOT),base.__dict__)
    samples={"baseline":[],"candidate":[]}
    with tempfile.TemporaryDirectory() as tmp:
        for r in range(3):
            for name in (list(samples) if r%2==0 else list(reversed(samples))):
                samples[name].append(replay(base if name=="baseline" else current,Path(tmp)/f"{name}{r}.db"))
        olddb=Path(tmp)/"baseline0.db"
        prior=Path(tmp)/"backup.db"
        with closing(base.connect(olddb)) as con:
            base.backup(con,prior)
        current.init(olddb)
        with closing(current.connect(olddb,writable=True)) as con:
            new={"expected_revision":11,"event":{"id":"new-answer","kind":"answer","lesson_id":"course",
                 "body":{"question_id":"e8","answer":"  Keep this exact 新原答."}},
                 "cursor":{"stage":"AWAITING_FEEDBACK","lesson_id":"course","question_id":"e8","answer_id":"new-answer"}}
            current.commit_event(con,new)
            snapshot=Path(tmp)/"candidate-backup.db"
            current.backup(con,snapshot)
        with closing(base.connect(snapshot)) as restored:
            assert base.get_status(restored)["cursor"]==new["cursor"]
            assert base.verify_event_reference(restored,"new-answer","answer","course")==new["event"]["body"]
        with closing(base.connect(prior,writable=True)) as con:
            base.commit_event(con,new)
            assert base.get_status(con)["revision"]==12
    print(json.dumps({"scope":"11 synthetic teaching stages, commit/reopen/history with fixed content",
      "samplesMs":samples,"p50Ratio":statistics.median(samples["baseline"])/statistics.median(samples["candidate"]),
      "oldBackupRestored":True,"newAnswerReplayed":True,"originalAndRevisionVerifiedEachStage":True}))

