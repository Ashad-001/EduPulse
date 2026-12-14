from datetime import date, timedelta
from decimal import Decimal

from django.test import SimpleTestCase

from .services import award_goal_math, teacher_academics as academic, v3_mixed_intelligence as mixed


def result(identifier, score, category="laboratory", series="lab", maximum=100):
    return {"id": identifier, "definition_id": identifier, "category": category, "series": series,
            "assessed_on": date(2026, 10, 1) + timedelta(days=identifier), "score": Decimal(score),
            "maximum": Decimal(maximum), "title": f"Assessment {identifier}", "required_trend_ids": [1, 2, 3]}


class MixedIntelligenceTests(SimpleTestCase):
    def test_simultaneous_strength_and_concern_and_strict_threshold(self):
        rows = [result(1, 55), result(2, 50), result(3, 50), result(4, 59, "midterm", None)]
        rows += [result(key, 90, "project", "project") | {"required_trend_ids": [5, 6, 7]} for key in (5, 6, 7)]
        decision = mixed.evaluate(rows, policy=mixed.DEMO_POLICY)
        self.assertEqual({(signal["kind"], signal["polarity"]) for signal in decision["signals"]},
                         {("sustained_below_benchmark", "concern"), ("midterm_below_benchmark", "concern"),
                          ("consistent_strength", "positive")})
        rows[0]["score"] = rows[3]["score"] = Decimal(60)
        self.assertFalse(any("benchmark" in row["kind"] for row in mixed.evaluate(rows, policy=mixed.DEMO_POLICY)["signals"]))
        self.assertEqual(mixed.evaluate(rows, policy=None)["outcomes"]["midterm_below_benchmark"], "insufficient_evidence")

    def test_relative_midterm_is_descriptive(self):
        row = result(4, 60, "midterm", None)
        peers = [row] + [result(4, 85, "midterm", None) for _ in range(7)]
        signals = mixed.evaluate([row], policy=mixed.DEMO_POLICY, cohort={4: peers})["signals"]
        self.assertEqual([(signal["kind"], signal["polarity"]) for signal in signals],
                         [("midterm_relative", "descriptive")])

    def test_missing_late_and_unknown_are_independent_of_grades(self):
        submissions = [{"id": n, "definition_id": n, "title": f"Task {n}", "category": "assignment",
                        "state": state, "due": date(2026, 10, n)}
                       for n, state in enumerate(("late", "on_time", "late", "missing", "unknown"), 1)]
        decision = mixed.evaluate([], submissions=submissions)
        self.assertEqual({signal["kind"] for signal in decision["signals"]}, {"confirmed_missing", "repeated_lateness"})
        self.assertEqual(decision["outcomes"]["decline"], "insufficient_evidence")
        facts = {row["kind"]: row for row in decision["signals"]}
        self.assertEqual(facts["confirmed_missing"]["values"], {"submission_state": "missing"})
        self.assertEqual(facts["repeated_lateness"]["values"], {"late_count": 2, "observed_count": 3})
        self.assertEqual([row["id"] for row in facts["repeated_lateness"]["assessments"]], [1, 2, 3])
        coverage = academic.rule_coverage((decision, mixed.evaluate([])))
        self.assertEqual(coverage["decline"], {"eligible": 0, "signal": 0, "no_signal": 0, "insufficient": 2})
        self.assertEqual(coverage["confirmed_missing"], {"eligible": 1, "signal": 1, "no_signal": 0, "insufficient": 1})
        self.assertEqual(coverage["repeated_lateness"], {"eligible": 1, "signal": 1, "no_signal": 0, "insufficient": 1})

    def test_multiple_comparable_series_remain_separate(self):
        rows = [result(i, 80) for i in range(1, 4)]
        rows += [result(i, 75, "project", "project") | {"required_trend_ids": [4, 5, 6]} for i in range(4, 7)]
        projected = academic.assessment_series([row | {"percent": mixed.percent(row)} for row in rows])
        self.assertEqual([(item["category"], [point["id"] for point in item["points"]]) for item in projected],
                         [("project", [4, 5, 6]), ("laboratory", [1, 2, 3])])

    def test_incomplete_series_and_group_marks_do_not_establish_an_individual_pattern(self):
        rows = [result(1, 95), result(2, 80), result(3, 60) | {"grading_scope": "group"}]
        decision = mixed.evaluate(rows, policy=mixed.DEMO_POLICY)
        self.assertEqual(decision["signals"], [])
        self.assertEqual(decision["outcomes"]["decline"], "insufficient_evidence")
        self.assertEqual(mixed.category_performance(rows)[0]["sample"], 3)
        rows[2]["grading_scope"] = "individual"
        decision = mixed.evaluate(rows, policy=mixed.DEMO_POLICY)
        self.assertEqual([(item["kind"], item["change_pp"]) for item in decision["signals"]], [("decline", 35)])
        self.assertEqual(decision["outcomes"]["consistent_strength"], "evaluated_no_signal")

    def test_mixed_maxima_and_independent_assumptions(self):
        marks = [(18, 20, 10), (32, 40, 15), (21, 35, 20), (54, 75, 20)]
        rows = [{"title": f"Past {i}", "score": score, "maximum": scale, "weight": weight, "state": "released"}
                for i, (score, scale, weight) in enumerate(marks)]
        rows += [{"id": key, "title": title, "planning_maximum": scale, "weight": weight,
                  "due": date(2026, 12, 10), "state": "not_yet_due", "submission": "unknown"}
                 for key, title, scale, weight in ((101, "Project", 50, 15), (102, "Final examination", 100, 20))]
        rows.append({"title": "Formative practice", "weight": 0, "state": "submitted_ungraded"})
        plan = award_goal_math.course_plan({"assessments": rows}, 80, {"101": 45, "102": 96})
        self.assertEqual((plan["earned"], plan["graded_weight"], plan["required"], plan["maximum"], plan["projected"]),
                         (47.4, 65, 93.14, 82.4, 80.1))
        self.assertEqual((plan["state"], plan["excluded"]), ("reachable", {}))
