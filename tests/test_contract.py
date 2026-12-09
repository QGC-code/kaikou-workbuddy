import hashlib
import json
from pathlib import Path
import sys
import unittest

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from kaikou.scripts.adaptive import profile, plan, STAGES, AXES, DIMENSION_AXES, axis_of

CONTRACTS = ROOT/"kaikou/contracts"
def read(name):
    return json.loads((CONTRACTS/name).read_text(encoding="utf8"))


class SharedContract(unittest.TestCase):
    def test_pinned_schema_and_fixtures(self):
        schema = read("contract.schema.json")
        self.assertEqual(hashlib.sha256((CONTRACTS/"contract.schema.json").read_bytes()).hexdigest(),read("manifest.json")["schemaSha256"])
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema,format_checker=FormatChecker())
        for case in read("fixtures.json")["cases"]:
            with self.subTest(case=case["id"]):
                self.assertEqual(validator.is_valid(case["record"]),case["expectedValid"])

    def test_replay(self):
        events = {c["id"]:c["record"] for c in read("fixtures.json")["cases"]}
        base = events["verified-production"]
        def at(n, day, context):
            return dict(base, evidenceId=str(n),sourceAttemptId="attempt"+str(n),contextId=context,observedAt=day+"T03:00:00Z")
        first = at(1,"2026-01-01","work")
        second = at(2,"2026-01-07","shopping")
        third = at(3,"2026-01-08","travel")
        def target(seq):
            return profile(seq)["targets"]["lie-in"]
        self.assertEqual(target([first,first])["level"],4)
        self.assertEqual(target([first,second])["level"],5)
        self.assertEqual(target([first,third])["level"],6)
        self.assertEqual(target([first,dict(third,contextId="work")])["level"],4)
        self.assertEqual(target([events["observed"]])["level"],0)
        self.assertEqual(target([first,dict(third,kind="not_observed")])["due"],target([first])["due"])
        for stage,expected in [("输入","EXPLAIN"),("原文精读","REVIEW"),("升级稿精读","REPAIR_REVIEW"),("待反馈","AWAITING_FEEDBACK")]:
            self.assertEqual(STAGES[stage],expected)
        snap = profile([first,second])
        result = plan(snap,"READY","2026-02-01",["daily"])
        self.assertEqual((result["reviewTargets"],result["nextTheme"],result["component"]),(["lie-in"],"work","transfer_challenge"))
        self.assertEqual(result,plan(snap,"READY","2026-02-01",["daily"]))

    def test_every_contract_dimension_reaches_a_difficulty_axis(self):
        """A dimension the contract allows must never be silently ignored."""
        schema = read("contract.schema.json")
        allowed = schema["$defs"]["evidence"]["properties"]["dimension"]["enum"]
        self.assertTrue(allowed)
        for dimension in allowed:
            with self.subTest(dimension=dimension):
                self.assertIn(axis_of({"dimension":dimension}), AXES,
                              f"{dimension} cannot move any difficulty axis")
        # The contract vocabulary has no topic dimension, so topic is driven by the
        # profile rather than by evidence; only require that no dimension is dropped.
        self.assertEqual({axis_of({"dimension":d}) for d in allowed} & set(AXES),
                         set(AXES) - {"topic"})

    def test_contract_dimension_evidence_changes_difficulty(self):
        base = {"targetId":"chunk","kind":"independent_production","verdict":"correct",
                "assistance":"verified_unassisted","evidenceQuote":"x"}
        def at(n,day,dimension):
            return dict(base,evidenceId=str(n),sourceAttemptId="a"+str(n),contextId="c"+str(n),
                        dimension=dimension,observedAt=day+"T03:00:00+08:00")
        for dimension,axis in DIMENSION_AXES.items():
            with self.subTest(dimension=dimension):
                observations=[at(1,"2026-01-01",dimension),at(2,"2026-01-02",dimension),
                              at(3,"2026-01-03",dimension)]
                snapshot=profile(observations)
                decision=plan(snapshot,"INPUT","2026-01-10",[],observations,{axis:2})
                self.assertEqual(decision["difficultyChange"],axis)
                self.assertEqual(decision["difficulty"][axis],3)
                self.assertEqual(len(decision["evidenceIds"]),3)
        # Only the planning stage adjusts difficulty; other stages must stay put.
        observations=[at(1,"2026-01-01","vocabulary"),at(2,"2026-01-02","vocabulary"),
                      at(3,"2026-01-03","vocabulary")]
        snapshot=profile(observations)
        self.assertIsNone(plan(snapshot,"READY","2026-01-10",[],observations,{"lexical":2})["difficultyChange"])

