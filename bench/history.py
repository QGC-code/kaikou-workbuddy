"""Compare the released and current history() on identical v1 archives.
From repository root: python bench/history.py OUTPUT_DIRECTORY
"""
import hashlib
import json
import math
import platform
import random
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from kaikou.scripts import learning_store as current

BASE = "fbab722b46a1cb4d3caff55c279e107c4e317021"
SOURCE = "kaikou/scripts/learning_store.py"
old = {}
if len(sys.argv)>1 and sys.argv[1]=="sample":
    if sys.argv[4]=="baseline":
        exec(Path(sys.argv[6]).read_bytes(),old)
else:
    base_source = subprocess.check_output(["git", "show", BASE + ":" + SOURCE], cwd=ROOT)
    exec(base_source,old)
versions = {"baseline": old.get("history"), "candidate": current.history}


def measure(conn, size, version, iteration):
    # Uniform random course; each course has ten chronological entries.
    lesson = random.Random(42040 + iteration).randrange(size // 10)
    args = SimpleNamespace(lesson=str(lesson), date=None, after=0, limit=100)
    before = time.perf_counter_ns()
    result = versions[version](conn, args)
    elapsed = time.perf_counter_ns() - before
    assert len(result["events"]) == 10 and result["next_after"] is None
    return elapsed / 1e6, hashlib.sha256(current.canonical(result).encode()).hexdigest()


def run(out):
    out.mkdir(exist_ok=True, parents=True)
    summary = []
    with (out / "raw.jsonl").open("w") as log, tempfile.TemporaryDirectory() as temp:
        baseline_file = Path(temp)/"baseline.py"
        baseline_file.write_bytes(base_source)
        for size in (1000, 10000, 100000, 1000000):
            db = Path(temp) / str(size)
            current.init(db)
            with closing(sqlite3.connect(db)) as writer, writer:
                writer.executemany("INSERT INTO events VALUES(?,?,?,?,?,?,?,?)", (
                    (str(i), i+1, str(i//10), ("lesson","question","answer","feedback","review")[i%5],
                     "2026-01-01", "2026-01-01T10:00:00+08:00", json.dumps({"text":"Example " + str(i)}), "{}")
                    for i in range(size)))
            digest = hashlib.sha256()
            with db.open("rb") as stream:
                while block := stream.read(1048576):
                    digest.update(block)
            for profile in ("warm", "cold"):
                samples = {v: [] for v in versions}
                oracle = {}
                for r in range(3):
                    for version in (list(versions) if r%2==0 else list(reversed(versions))):
                        with closing(current.connect(db)) as conn:
                            if profile == "warm":
                                measure(conn,size,version,0)
                            for j in range(12 if profile=="warm" else 3):
                                i = r*12+j
                                if profile=="cold":
                                    start = time.perf_counter_ns()
                                    child = subprocess.check_output([sys.executable,__file__,"sample",str(db),str(size),version,str(i),str(baseline_file)])
                                    ms = (time.perf_counter_ns()-start)/1e6
                                    _, h = json.loads(child)
                                else:
                                    ms,h = measure(conn,size,version,i)
                                assert oracle.setdefault(i,h)==h
                                samples[version].append(ms)
                                print(json.dumps(dict(size=size,profile=profile,round=r,version=version,iteration=i,ms=ms,result=h,status="ok")),file=log)
                line = dict(size=size,profile=profile,fixture=digest.hexdigest(),n=len(samples["baseline"]))
                for version,vals in samples.items():
                    line[version]=[statistics.median(vals),sorted(vals)[math.ceil(.95*len(vals))-1]]
                line["p50_speedup"]=line["baseline"][0]/line["candidate"][0]
                summary.append(line)
                print(line,flush=True)
            db.unlink()
    (out/"summary.json").write_text(json.dumps(dict(os=platform.platform(),cpu=platform.processor(),python=sys.version,sqlite=sqlite3.sqlite_version,baseline=BASE,candidateSource=hashlib.sha256((ROOT/SOURCE).read_bytes()).hexdigest(),seed=42040,results=summary),indent=2))


if __name__=="__main__":
    if sys.argv[1]=="sample":
        with closing(current.connect(Path(sys.argv[2]))) as conn:
            print(json.dumps(measure(conn,int(sys.argv[3]),sys.argv[4],int(sys.argv[5]))))
    else:
        run(Path(sys.argv[1]))
