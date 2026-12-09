"""Replay already attributed, validated observations for one learner.
No audio inference and no changes to a live learning archive.
"""
from datetime import datetime, timedelta, timezone


POLICY = "kaikou-4.0.0"
CALENDAR = timezone(timedelta(hours=8))
INTERVALS = (1, 3, 7, 14, 30)
STAGES = {"输入":"EXPLAIN", "听读":"EXPLAIN", "原文精读":"REVIEW", "原文复习":"READY",
          "脱稿作答":"OUTPUT", "迁移待答":"RETEST", "待反馈":"AWAITING_FEEDBACK",
          "纠错":"AWAITING_FEEDBACK", "语料升级":"REPAIR_EXPLAIN", "升级稿精读":"REPAIR_REVIEW",
          "升级稿复习":"REPAIR_READY", "结课":"INPUT"}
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


def study_day(event):
    moment = datetime.fromisoformat(event["observedAt"].replace("Z", "+00:00"))
    if moment.tzinfo is None:
        raise ValueError("offset required")
    return moment.astimezone(CALENDAR).date()


def profile(events):
    """Full replay oracle. Caller supplies source-checked events in commit order."""
    targets, seen = {}, {}
    for event in events:
        key = event["evidenceId"]
        if key in seen:
            if seen[key] != event:
                raise ValueError("conflicting evidence ID")
            continue
        seen[key] = event
        target = targets.setdefault(event["targetId"], {"level":0, "independent":[], "sources":[],
                                                        "step":0, "due":None})
        kind = event["kind"]
        day = study_day(event)
        target["sources"].append(key)
        if kind in ("not_observed","self_report") or event["verdict"] == "not_observed":
            continue
        level = target["level"]
        if kind == "retrieval_failure":
            target["step"] = 0
        elif kind == "exposure":
            level = max(1, level)
            if target["due"]:
                target["level"] = level
                continue
        elif event["verdict"] != "correct":
            continue
        elif kind in ("independent_production","retention","transfer") and event["assistance"] == "verified_unassisted":
            independent = target["independent"]
            observation = (day.isoformat(), event["contextId"], event["sourceAttemptId"])
            if any(o[2] == observation[2] for o in independent):
                continue
            previous_days = {o[0] for o in independent}
            independent.append(observation)
            level = max(4,level)
            right = observation
            for left in independent[:-1]:
                if left[1] != right[1]:
                    level = max(level,5)
                    if abs((datetime.fromisoformat(right[0])-datetime.fromisoformat(left[0])).days)>=7:
                        level = 6
            if previous_days and observation[0] not in previous_days:
                target["step"] = min(4,target["step"]+1)
        elif kind == "guided_production":
            level = max(3,level)
        elif kind in ("recognition","scaffolded_structure"):
            level = max(2,level)
        else:
            continue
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
            recent = relevant[-3:]
            if len(recent)<3 or len({e["sourceAttemptId"] for e in recent})<3:
                continue
            if all(e["kind"]=="retrieval_failure" for e in recent) and levels[axis]>1:
                levels[axis]-=1
            elif (levels[axis]<5 and len({study_day(e) for e in recent})>=2 and
                  all(e["assistance"]=="verified_unassisted" and e["verdict"]=="correct" for e in recent)):
                levels[axis]+=1
            else:
                continue
            change=axis
            support=[e["evidenceId"] for e in recent]
            break
    return {"policyVersion":POLICY,"nextAction":stage,"component":component,
            "reviewTargets":[k for _,k in due[:6]],"reason":"earliest due first",
            "nextTheme":"work" if list(topic_history).count("daily")>list(topic_history).count("work") else "daily",
            "difficultyChange":change,"difficulty":levels,"evidenceIds":support,"watermark":snapshot["evidenceCount"]}


if __name__=="__main__":
    import json
    import sys
    request = json.load(sys.stdin)
    snapshot = profile(request["observations"])
    decision = plan(snapshot,request["nextAction"],request["today"],request.get("topicHistory",[]),
                    request["observations"],request.get("difficulty"))
    json.dump({"profile":snapshot,"decision":decision},sys.stdout,ensure_ascii=True)
