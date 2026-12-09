"""Source-linked evidence from the local coaching CLI. Web clients cannot grade themselves.

Review linkage: every applied observation replays its target and, in the same
transaction, upserts one namespaced row (``adaptive:<targetId>``) into the
legacy ``review_items`` schedule so ``store due``, the workbench overview and
the planner all see one merged schedule. ``not_observed``/``self_report``
never move an existing due date (the replay oracle already guarantees this);
a target that has never been scheduled gets no row. Legacy rows written by
older versions keep their own ids and are merged, never overwritten.
"""
import json
from . import adaptive

KINDS = {"recognition","scaffolded_structure","guided_production","production_observed",
         "independent_production","transfer","retention","not_observed","retrieval_failure"}
HELP = {"unknown","guided","self_reported_unassisted","verified_unassisted"}
REVIEW_PREFIX = "adaptive:"
GRAPH_LIMIT_MAX = 500
DIMENSIONS = {"vocabulary", "grammar", "comprehension", "production", "transfer", "organization"}
LEGACY_DUE_MAX = 500


def initialize(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS adaptive_observations (
        revision INTEGER PRIMARY KEY, evidence_id TEXT UNIQUE NOT NULL, target TEXT NOT NULL,
        attempt TEXT NOT NULL, dimension TEXT NOT NULL, observation TEXT NOT NULL,
        UNIQUE(attempt,target,dimension))""")
    conn.execute("CREATE INDEX IF NOT EXISTS observations_target ON adaptive_observations(target,revision)")
    conn.execute("""CREATE TABLE IF NOT EXISTS adaptive_targets (
        target TEXT PRIMARY KEY, revision INTEGER NOT NULL, snapshot TEXT NOT NULL)""")


def review_item_id(target_id):
    return REVIEW_PREFIX + target_id


def _sync_review_row(conn, target_id, target, revision):
    """Mirror one adaptive target into review_items (same transaction)."""
    item_id = review_item_id(target_id)
    if not target.get("due"):
        conn.execute("DELETE FROM review_items WHERE id=?", (item_id,))
        return None
    item = {"id": item_id, "targetId": target_id, "due": target["due"],
            "level": target["level"], "step": target["step"],
            "source": "adaptive", "policyVersion": adaptive.POLICY,
            "evidenceCount": len(target["sources"]), "revision": revision}
    conn.execute(
        "INSERT INTO review_items VALUES (?, ?, ?) "
        "ON CONFLICT (id) DO UPDATE SET due = excluded.due, item = excluded.item",
        (item_id, target["due"], json.dumps(item, ensure_ascii=False, sort_keys=True)))
    return item


def sync_review_schedule(conn):
    """Backfill review_items from existing adaptive targets (upgrade path).

    Idempotent; touches only ``adaptive:`` rows. Caller owns the transaction.
    Returns the number of adaptive rows present after syncing.
    """
    tables = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name IN "
        "('adaptive_targets', 'adaptive_observations', 'review_items')")}
    if "adaptive_targets" not in tables:
        return 0
    if "review_items" not in tables:
        raise ValueError("corrupt archive: review_items table is missing")
    count = 0
    for target_id, revision, snapshot in conn.execute(
            "SELECT target, revision, snapshot FROM adaptive_targets ORDER BY target"):
        try:
            target = json.loads(snapshot)
        except ValueError:
            raise ValueError(f"corrupt adaptive snapshot for target {target_id!r}") from None
        if not isinstance(target, dict) or not isinstance(target.get("sources"), list) \
                or type(target.get("level")) is not int or type(target.get("step")) is not int:
            raise ValueError(f"corrupt adaptive snapshot for target {target_id!r}")
        if _sync_review_row(conn, target_id, target, revision):
            count += 1
    return count


def apply(conn, event, revision):
    body = event["body"]
    required = {"sourceAttemptId","targetId","dimension","kind","verdict","assistance","contextId","evidenceQuote"}
    if not required <= body.keys() or body.keys() - (required|{"verification"}):
        raise ValueError("Invalid observation fields")
    if not all(isinstance(body[k],str) and body[k].strip() for k in required):
        raise ValueError("Missing observation details")
    if body["kind"] not in KINDS or body["assistance"] not in HELP or body["verdict"] not in {"correct","incorrect","not_observed"}:
        raise ValueError("Unsupported observation")
    if body["dimension"] not in DIMENSIONS:
        raise ValueError("Unsupported observation dimension")
    if body["kind"] == "not_observed" and body["verdict"] != "not_observed":
        raise ValueError("not_observed evidence requires a not_observed verdict")
    if body["kind"] != "not_observed" and body["verdict"] == "not_observed":
        raise ValueError("Scored evidence requires a correct or incorrect verdict")
    if body["kind"]=="retrieval_failure" and body["verdict"]!="incorrect":
        raise ValueError("A retrieval failure requires an incorrect attempt")
    row = conn.execute("SELECT lesson_id,kind,body,occurred_at FROM events WHERE id=?",(body["sourceAttemptId"],)).fetchone()
    if not row or row["lesson_id"]!=event["lesson_id"] or row["kind"] not in ("answer","activity_attempt"):
        raise ValueError("Evidence requires a learner attempt in the same lesson")
    source = json.loads(row["body"])
    if not isinstance(source, dict) or not isinstance(source.get("answer"), str):
        raise ValueError("Evidence source attempt has no original answer")
    if source.get("component") in {"flashcard", "syntax_explorer", "passage_reader", "dashboard"} \
            and body["kind"] in {"guided_production", "independent_production", "transfer", "retention"}:
        raise ValueError("Learning-component attempts cannot create production evidence")
    if source.get("assistance") == "guided" and body["assistance"] == "unknown":
        raise ValueError("Evidence assistance cannot hide recorded guidance")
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
    duplicate = conn.execute(
        "SELECT evidence_id FROM adaptive_observations WHERE attempt=? AND target=? AND dimension=?",
        (body["sourceAttemptId"], body["targetId"], body["dimension"])).fetchone()
    if duplicate:
        raise ValueError("duplicate evidence for this attempt, target and dimension")
    conn.execute("INSERT INTO adaptive_observations VALUES(?,?,?,?,?,?)",
                 (revision,event["id"],body["targetId"],body["sourceAttemptId"],body["dimension"],json.dumps(observation)))
    rows = conn.execute("SELECT observation FROM adaptive_observations WHERE target=? ORDER BY revision",(body["targetId"],))
    target = adaptive.profile(json.loads(r[0]) for r in rows)["targets"][body["targetId"]]
    conn.execute("INSERT OR REPLACE INTO adaptive_targets VALUES(?,?,?)",(body["targetId"],revision,json.dumps(target)))
    _sync_review_row(conn, body["targetId"], target, revision)


def _recent_observations(conn):
    """Latest 3 difficulty-relevant observations per axis (planner input).

    Bounded regardless of history size; preserves commit order.
    """
    picked = []
    for axis in ("lexical", "grammar", "topic", "output"):
        rows = conn.execute(
            "SELECT revision, observation FROM adaptive_observations WHERE dimension=? "
            "AND json_extract(observation,'$.kind') IN "
            "('independent_production','transfer','retention','retrieval_failure') "
            "ORDER BY revision DESC LIMIT 3", (axis,)).fetchall()
        picked.extend((r[0], json.loads(r[1])) for r in rows)
    return [obs for _, obs in sorted(picked)]


def report(conn, stage, today, graph_after=0, graph_limit=500):
    """Profile + one page of the knowledge graph + merged review plan.

    Graph edges are keyed by evidence revision: pass ``graph_after`` =
    previous page's ``graphNextAfter`` until it is None. Aggregates
    (dimensions, themes, totals) are computed in SQL, never by loading the
    full history.
    """
    if type(graph_after) is not int or not 0 <= graph_after <= 2**63 - 1:
        raise ValueError("graph_after must be a nonnegative integer")
    if type(graph_limit) is not int or not 1 <= graph_limit <= GRAPH_LIMIT_MAX:
        raise ValueError(f"graph_limit must be between 1 and {GRAPH_LIMIT_MAX}")
    tables = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name IN "
        "('adaptive_targets', 'adaptive_observations')")}
    exists = "adaptive_targets" in tables
    if exists and "adaptive_observations" not in tables:
        raise ValueError("corrupt archive: adaptive_observations table is missing")
    rows = conn.execute("SELECT target,revision,snapshot FROM adaptive_targets ORDER BY target").fetchall() if exists else []
    targets = {}
    for r in rows:
        try:
            target = json.loads(r[2])
        except ValueError:
            raise ValueError(f"corrupt adaptive snapshot for target {r[0]!r}") from None
        if not isinstance(target, dict) or not isinstance(target.get("sources"), list):
            raise ValueError(f"corrupt adaptive snapshot for target {r[0]!r}")
        targets[r[0]] = target
    snapshot = {"targets":targets,"evidenceCount":sum(len(t["sources"]) for t in targets.values())}
    edges, dimensions, observations, graph_total = [], {}, [], 0
    if exists:
        graph_total = conn.execute("SELECT COUNT(*) FROM adaptive_observations").fetchone()[0]
        page = conn.execute(
            "SELECT revision,target,attempt,dimension,evidence_id FROM adaptive_observations "
            "WHERE revision > ? ORDER BY revision LIMIT ?", (graph_after, graph_limit + 1)).fetchall()
        edges = [{"from":r[2],"to":r[1],"dimension":r[3],"source":r[4],"revision":r[0]}
                 for r in page[:graph_limit]]
        graph_next = page[graph_limit - 1][0] if len(page) > graph_limit else None
        dimensions = {r[0]: r[1] for r in conn.execute(
            "SELECT dimension, COUNT(*) FROM adaptive_observations GROUP BY dimension")}
        observations = _recent_observations(conn)
    else:
        graph_next = None
    theme_counts = {r[0]: r[1] for r in conn.execute(
        "SELECT json_extract(body,'$.theme'), COUNT(*) FROM events "
        "WHERE kind='lesson' AND json_extract(body,'$.theme') IN ('daily','work') "
        "GROUP BY 1")}
    from .learning_store import review_item_view
    legacy_total = conn.execute(
        "SELECT COUNT(*) FROM review_items WHERE due <= ? AND id NOT LIKE 'adaptive:%'",
        (today,)).fetchone()[0]
    legacy_due = [review_item_view(item_id, due, item) for item_id, due, item in conn.execute(
        "SELECT id, due, item FROM review_items WHERE due <= ? AND id NOT LIKE 'adaptive:%' "
        "ORDER BY due, id LIMIT ?", (today, LEGACY_DUE_MAX))]
    extra_review = [(item["due"], item["id"]) for item in legacy_due]
    state = json.loads(conn.execute("SELECT profile FROM state WHERE id=1").fetchone()[0])
    difficulty = state.get("difficulty") if isinstance(state.get("difficulty"),dict) else None
    decision = adaptive.plan(snapshot, stage, today, (), observations, difficulty,
                             extra_review=extra_review, topic_counts=theme_counts)
    adaptive_due = sorted(
        ({"targetId": k, "due": t["due"], "level": t["level"], "step": t["step"]}
         for k, t in targets.items() if t.get("due") and t["due"] <= today),
        key=lambda x: (x["due"], x["targetId"]))
    return {**snapshot,"observedDimensions":dimensions,"unobserved":"unknown","graph":edges,
            "graphTotal":graph_total,"graphNextAfter":graph_next,
            "latestEvidenceRevision":max((r[1] for r in rows),default=0),
            "reviewSchedule":{"adaptiveDue":adaptive_due,"legacyDue":legacy_due,"legacyDueTotal":legacy_total,
                              "mergedTargets":decision["reviewTargets"]},
            "plan":decision}
