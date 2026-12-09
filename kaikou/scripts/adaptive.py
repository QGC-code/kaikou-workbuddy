"""Replay already attributed, validated observations for one learner.
No audio inference and no changes to a live learning archive.
"""
from datetime import date, datetime, timedelta, timezone


POLICY = "kaikou-4.0.0"
CALENDAR = timezone(timedelta(hours=8))
INTERVALS = (1, 3, 7, 14, 30)
STAGES = {"输入":"EXPLAIN", "听读":"EXPLAIN", "原文精读":"REVIEW", "原文复习":"READY",
          "脱稿作答":"OUTPUT", "迁移待答":"RETEST", "待反馈":"AWAITING_FEEDBACK",
          "纠错":"REPAIR_EXPLAIN", "语料升级":"REPAIR_EXPLAIN", "升级稿精读":"REPAIR_REVIEW",
          "升级稿复习":"REPAIR_READY", "结课":"COMPLETE"}
COMPONENTS = {"flashcard", "syntax_explorer", "error_repair", "sentence_builder",
              "semantic_contrast", "active_recall", "passage_reader", "transfer_challenge", "dashboard"}
# Difficulty axes the planner adjusts (词汇/语法/话题/输出).
AXES = ("lexical", "grammar", "topic", "output")
# contract.schema.json pins evidence.dimension to this vocabulary. Observations are
# recorded against the contract, so the planner has to translate before matching;
# without this map only "grammar" could ever reach an axis.
DIMENSION_AXES = {"vocabulary": "lexical", "grammar": "grammar", "comprehension": "lexical",
                  "production": "output", "transfer": "output", "organization": "output"}


def axis_of(observation):
    """Difficulty axis an observation speaks to, or None when it carries none."""
    dimension = observation.get("dimension")
    return DIMENSION_AXES.get(dimension, dimension if dimension in AXES else None)
KINDS = {"exposure", "recognition", "scaffolded_structure", "guided_production",
         "production_observed", "independent_production", "transfer", "retention",
         "not_observed", "self_report", "retrieval_failure"}
VERDICTS = {"correct", "incorrect", "not_observed", "unscored"}
ASSISTANCE = {"unknown", "guided", "self_reported_unassisted", "verified_unassisted"}
ACTIONS = {"INPUT", "EXPLAIN", "REVIEW", "READY", "OUTPUT", "RETEST",
           "AWAITING_FEEDBACK", "REPAIR_EXPLAIN", "REPAIR_REVIEW", "REPAIR_READY", "COMPLETE"}
# Contract evidence dimensions -> difficulty axes (legacy axis names also accepted).
AXIS_DIMENSIONS = {"lexical": {"lexical", "vocabulary", "comprehension"}, "grammar": {"grammar"},
                   "topic": {"topic"},
                   "output": {"output", "production", "transfer", "organization"}}
_SCORED_KINDS = {"recognition", "scaffolded_structure", "guided_production",
                 "production_observed", "independent_production", "transfer", "retention"}


def _text(event, field):
    value = event.get(field) if isinstance(event, dict) else None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"observation {field} must be a nonempty string")
    return value


def _iso_day(value, field="today"):
    if not isinstance(value, str):
        raise ValueError(f"{field} must use YYYY-MM-DD")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field} must use YYYY-MM-DD") from None
    if parsed.isoformat() != value:
        raise ValueError(f"{field} must use YYYY-MM-DD")
    return value


def study_day(event):
    raw = _text(event, "observedAt")
    try:
        moment = datetime.fromisoformat(raw[:-1] + "+00:00" if raw.endswith(("Z", "z")) else raw)
    except ValueError:
        raise ValueError("observedAt must be an ISO timestamp") from None
    if moment.tzinfo is None:
        raise ValueError("offset required")
    return moment.astimezone(CALENDAR).date()


def _validate_event(event):
    if not isinstance(event, dict):
        raise ValueError("observation must be an object")
    for field in ("evidenceId", "targetId", "kind", "verdict", "assistance", "dimension"):
        _text(event, field)
    kind, verdict = event["kind"], event["verdict"]
    if kind not in KINDS or verdict not in VERDICTS or event["assistance"] not in ASSISTANCE:
        raise ValueError("unsupported observation kind/verdict/assistance")
    if kind == "exposure" and verdict != "unscored":
        raise ValueError("exposure evidence must be unscored")
    if kind == "self_report" and verdict not in ("unscored", "not_observed"):
        raise ValueError("self_report evidence must be unscored")
    if kind == "retrieval_failure" and verdict != "incorrect":
        raise ValueError("retrieval_failure requires an incorrect verdict")
    if kind in _SCORED_KINDS and verdict not in ("correct", "incorrect"):
        raise ValueError(f"{kind} evidence must be scored correct or incorrect")
    if kind in _SCORED_KINDS or kind == "retrieval_failure":
        _text(event, "sourceAttemptId"); _text(event, "contextId")
    elif not (isinstance(event.get("sourceAttemptId"), str) and event["sourceAttemptId"].strip()) \
            and not (isinstance(event.get("sourceRef"), str) and event["sourceRef"].strip()):
        raise ValueError("observation requires sourceAttemptId or sourceRef")
    study_day(event)


def profile(events):
    """Full replay oracle. Caller supplies source-checked events.

    Replay is chronological (observedAt, then evidenceId) so a late-arriving
    older event cannot pull a due date backwards or fabricate an interval.
    """
    seen = {}
    for event in events:
        _validate_event(event)
        key = event["evidenceId"]
        if key in seen:
            if seen[key] != event:
                raise ValueError("conflicting evidence ID")
            continue
        seen[key] = event
    ordered = sorted(seen.values(), key=lambda e: (study_day(e), e["evidenceId"]))
    targets, failed_since_success = {}, set()
    for event in ordered:
        key, kind, day = event["evidenceId"], event["kind"], study_day(event)
        target = targets.setdefault(event["targetId"], {"level": 0, "independent": [],
                                                        "sources": [], "step": 0, "due": None})
        target["sources"].append(key)
        if kind == "not_observed" or event["verdict"] == "not_observed":
            continue
        if kind == "self_report":
            # A self-report only brings the review candidate forward; it
            # never raises a level (contract decision table).
            candidate = (day + timedelta(days=1)).isoformat()
            target["due"] = min(target["due"], candidate) if target["due"] else candidate
            continue
        level = target["level"]
        if kind == "retrieval_failure" or event["verdict"] == "incorrect":
            target["step"] = 0
            failed_since_success.add(event["targetId"])
            target["due"] = (day + timedelta(days=INTERVALS[0])).isoformat()
            continue
        if kind == "exposure":
            target["level"] = max(1, level)
            if not target["due"]:
                target["due"] = (day + timedelta(days=INTERVALS[target["step"]])).isoformat()
            continue
        if kind in ("independent_production", "retention", "transfer") \
                and event["assistance"] == "verified_unassisted":
            independent = target["independent"]
            observation = (day.isoformat(), event["contextId"], event["sourceAttemptId"])
            if any(o[2] == observation[2] for o in independent):
                continue
            previous_days = {o[0] for o in independent}
            independent.append(observation)
            level = max(4, level)
            for left in independent[:-1]:
                if left[1] != observation[1]:
                    level = max(level, 5)
                    if (day - date.fromisoformat(left[0])).days >= 7:
                        level = 6
            if previous_days and observation[0] not in previous_days:
                if event["targetId"] in failed_since_success:
                    failed_since_success.discard(event["targetId"])  # re-earn the 1-day step first
                else:
                    target["step"] = min(4, target["step"] + 1)
        elif kind == "guided_production":
            level = max(3, level)
        elif kind in ("recognition", "scaffolded_structure"):
            level = max(2, level)
        else:
            continue  # production_observed / unverified production: record only
        target["level"] = level
        target["due"] = (day + timedelta(days=INTERVALS[target["step"]])).isoformat()
    return {"policyVersion":POLICY,"targets":targets,"evidenceCount":len(seen)}


def plan(snapshot, stage, today, topic_history=(), observations=(), difficulty=None):
    """Select an optional teaching aid without advancing the lesson."""
    due = sorted((t["due"],k) for k,t in snapshot["targets"].items() if t["due"] and t["due"]<=today)
    component = {"EXPLAIN":"syntax_explorer","REVIEW":"flashcard","READY":"transfer_challenge",
                 "AWAITING_FEEDBACK":"error_repair","REPAIR_EXPLAIN":"sentence_builder",
                 "REPAIR_REVIEW":"active_recall","REPAIR_READY":"transfer_challenge","RETEST":"transfer_challenge",
                 "OUTPUT":"transfer_challenge","COMPLETE":"dashboard"}.get(stage,"passage_reader")
    levels = {axis:2 for axis in AXES}
    for axis,level in (difficulty or {}).items():
        if axis in levels and type(level) is int and 1<=level<=5:
            levels[axis]=level
    change = None
    support = []
    # Change a single dimension for planning a new lesson only.
    if stage == "INPUT":
        for axis in levels:
            relevant = [e for e in observations if axis_of(e)==axis and
                        e.get("kind") in ("independent_production","transfer","retention","retrieval_failure")]
        candidate = (day + timedelta(days=INTERVALS[target["step"]])).isoformat()
        # Success never moves an existing due date earlier.
        target["due"] = max(target["due"], candidate) if target["due"] else candidate
    return {"policyVersion": POLICY, "targets": targets, "evidenceCount": len(seen)}


def plan(snapshot, stage, today, topic_history=(), observations=(), difficulty=None,
         extra_review=(), topic_counts=None):
    """Select an optional teaching aid without advancing the lesson.

    extra_review: iterable of (due, id) pairs from a legacy review schedule;
    merged with adaptive due targets, earliest due per id wins.
    topic_counts: optional {"daily": n, "work": n} aggregate replacing a
    materialised topic_history list for large histories (missing key = 0).
    """
    if stage not in ACTIONS:
        raise ValueError(f"unknown next action: {stage!r}")
    _iso_day(today)
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("targets"), dict) \
            or type(snapshot.get("evidenceCount")) is not int:
        raise ValueError("invalid profile snapshot")
    earliest = {}
    for item_id, target in snapshot["targets"].items():
        if not isinstance(target, dict):
            raise ValueError("invalid profile snapshot")
        due = target.get("due")
        if due:
            _iso_day(due, "due")
            if due <= today:
                earliest[item_id] = min(due, earliest.get(item_id, due))
    for pair in extra_review:
        try:
            due_day, item_id = pair
        except (TypeError, ValueError):
            raise ValueError("extra_review entries must be (due, id) pairs") from None
        if not isinstance(item_id, str) or not item_id:
            raise ValueError("extra_review id must be a nonempty string")
        if due_day:
            _iso_day(due_day, "due")
            if due_day <= today:
                earliest[item_id] = min(due_day, earliest.get(item_id, due_day))
    due = sorted((due_day, item_id) for item_id, due_day in earliest.items())
    component = {"EXPLAIN": "syntax_explorer", "REVIEW": "flashcard", "READY": "transfer_challenge",
                 "AWAITING_FEEDBACK": "error_repair", "REPAIR_EXPLAIN": "sentence_builder",
                 "REPAIR_REVIEW": "active_recall", "REPAIR_READY": "transfer_challenge",
                 "RETEST": "transfer_challenge", "OUTPUT": "transfer_challenge",
                 "COMPLETE": "dashboard"}.get(stage, "passage_reader")
    levels = {axis: 2 for axis in AXIS_DIMENSIONS}
    for axis, level in (difficulty or {}).items():
        if axis in levels and type(level) is int and 1 <= level <= 5:
            levels[axis] = level
    observations = list(observations)
    change, support = None, []
    # Change a single dimension for planning a new lesson only.
    if stage == "INPUT":
        for axis, dimensions in AXIS_DIMENSIONS.items():
            relevant = [e for e in observations if isinstance(e, dict)
                        and e.get("dimension") in dimensions
                        and e.get("kind") in ("independent_production", "transfer",
                                              "retention", "retrieval_failure")]
            recent = relevant[-3:]
            if len(recent) < 3 or len({e.get("sourceAttemptId") for e in recent}) < 3:
                continue
            if all(e["kind"] == "retrieval_failure" for e in recent) and levels[axis] > 1:
                levels[axis] -= 1
            elif (levels[axis] < 5 and len({study_day(e) for e in recent}) >= 2 and
                  all(e.get("assistance") == "verified_unassisted"
                      and e.get("verdict") == "correct" for e in recent)):
                levels[axis] += 1
            else:
                continue
            change = axis
            support = [e["evidenceId"] for e in recent]
            break
    if topic_counts is None:
        history = list(topic_history)
        counts = {"daily": history.count("daily"), "work": history.count("work")}
    else:
        if not isinstance(topic_counts, dict) or set(topic_counts) - {"daily", "work"} \
                or any(type(v) is not int or v < 0 for v in topic_counts.values()):
            raise ValueError("topic_counts must map daily/work to nonnegative integers")
        counts = {"daily": topic_counts.get("daily", 0), "work": topic_counts.get("work", 0)}
    return {"policyVersion": POLICY, "nextAction": stage, "component": component,
            "reviewTargets": [k for _, k in due[:6]], "reason": "earliest due first",
            "nextTheme": "work" if counts["daily"] > counts["work"] else "daily",
            "difficultyChange": change, "difficulty": levels, "evidenceIds": support,
            "watermark": snapshot["evidenceCount"]}



if __name__=="__main__":
    import json
    import sys
    request = json.load(sys.stdin)
    snapshot = profile(request["observations"])
    decision = plan(snapshot,request["nextAction"],request["today"],request.get("topicHistory",[]),
                    request["observations"],request.get("difficulty"),
                    extra_review=[tuple(x) for x in request.get("extraReview",[])],
                    topic_counts=request.get("topicCounts"))
    json.dump({"profile":snapshot,"decision":decision},sys.stdout,ensure_ascii=True)
