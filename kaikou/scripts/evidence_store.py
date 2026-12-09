"""Source-linked evidence from the local coaching CLI. Web clients cannot grade themselves."""
import json
from . import adaptive

KINDS = {"recognition","scaffolded_structure","guided_production","production_observed",
         "independent_production","transfer","retention","not_observed","retrieval_failure"}
HELP = {"unknown","guided","self_reported_unassisted","verified_unassisted"}


def initialize(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS adaptive_observations (
        revision INTEGER PRIMARY KEY, evidence_id TEXT UNIQUE NOT NULL, target TEXT NOT NULL,
        attempt TEXT NOT NULL, dimension TEXT NOT NULL, observation TEXT NOT NULL,
        UNIQUE(attempt,target,dimension))""")
    conn.execute("CREATE INDEX IF NOT EXISTS observations_target ON adaptive_observations(target,revision)")
    conn.execute("""CREATE TABLE IF NOT EXISTS adaptive_targets (
        target TEXT PRIMARY KEY, revision INTEGER NOT NULL, snapshot TEXT NOT NULL)""")


def apply(conn, event, revision):
    body = event["body"]
    required = {"sourceAttemptId","targetId","dimension","kind","verdict","assistance","contextId","evidenceQuote"}
    if not required <= body.keys() or body.keys() - (required|{"verification"}):
        raise ValueError("Invalid observation fields")
    if not all(isinstance(body[k],str) and body[k].strip() for k in required):
        raise ValueError("Missing observation details")
    if body["kind"] not in KINDS or body["assistance"] not in HELP or body["verdict"] not in {"correct","incorrect","not_observed"}:
        raise ValueError("Unsupported observation")
    if body["kind"]=="retrieval_failure" and body["verdict"]!="incorrect":
        raise ValueError("A retrieval failure requires an incorrect attempt")
    row = conn.execute("SELECT lesson_id,kind,body,occurred_at FROM events WHERE id=?",(body["sourceAttemptId"],)).fetchone()
    if not row or row["lesson_id"]!=event["lesson_id"] or row["kind"] not in ("answer","activity_attempt"):
        raise ValueError("Evidence requires a learner attempt in the same lesson")
    source = json.loads(row["body"])
    if body["evidenceQuote"] not in source["answer"]:
        raise ValueError("Quote must occur in the original answer")
    if body["assistance"]=="verified_unassisted" and (
        row["kind"]!="answer" or source.get("assistance")=="guided" or not isinstance(body.get("verification"),str)
        or not body["verification"].strip()):
        raise ValueError("Independent evidence needs verification of the original response")
    if body["kind"] in ("independent_production","retention","transfer") and body["assistance"]!="verified_unassisted":
        raise ValueError("Assistance is not verified")
    if source.get("component") in ("semantic_contrast","error_repair","sentence_builder") and body["kind"] not in (
        "recognition","scaffolded_structure","not_observed"):
        raise ValueError("Recognition and assembly cannot establish production")
    observation = {**body,"evidenceId":event["id"],"observedAt":row["occurred_at"]}
    initialize(conn)
    conn.execute("INSERT INTO adaptive_observations VALUES(?,?,?,?,?,?)",
                 (revision,event["id"],body["targetId"],body["sourceAttemptId"],body["dimension"],json.dumps(observation)))
    rows = conn.execute("SELECT observation FROM adaptive_observations WHERE target=? ORDER BY revision",(body["targetId"],))
    target = adaptive.profile(json.loads(r[0]) for r in rows)["targets"][body["targetId"]]
    conn.execute("INSERT OR REPLACE INTO adaptive_targets VALUES(?,?,?)",(body["targetId"],revision,json.dumps(target)))


def report(conn, stage, today):
    exists = conn.execute("SELECT 1 FROM sqlite_master WHERE name='adaptive_targets'").fetchone()
    rows = conn.execute("SELECT target,revision,snapshot FROM adaptive_targets ORDER BY target").fetchall() if exists else []
    targets = {r[0]:json.loads(r[2]) for r in rows}
    snapshot = {"targets":targets,"evidenceCount":sum(len(t["sources"]) for t in targets.values())}
    edges, dimensions, observations = [], {}, []
    if exists:
        for row in conn.execute("SELECT target,attempt,dimension,evidence_id,observation FROM adaptive_observations ORDER BY revision"):
            observations.append(json.loads(row[4]))
            edges.append({"from":row[1],"to":row[0],"dimension":row[2],"source":row[3]})
            dimensions[row[2]]=dimensions.get(row[2],0)+1
    themes = [json.loads(r[0]).get("theme") for r in conn.execute("SELECT body FROM events WHERE kind='lesson' ORDER BY revision")]
    state = json.loads(conn.execute("SELECT profile FROM state WHERE id=1").fetchone()[0])
    difficulty = state.get("difficulty") if isinstance(state.get("difficulty"),dict) else None
    return {**snapshot,"observedDimensions":dimensions,"unobserved":"unknown","graph":edges,
            "latestEvidenceRevision":max((r[1] for r in rows),default=0),
            "plan":adaptive.plan(snapshot,stage,today,themes,observations,difficulty)}

