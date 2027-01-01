import filecmp
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from stopline import freight
from stopline.cli import SUITE, generate_suite
from stopline.grade import grade, price_response
from stopline.io_utils import read_json
from stopline.prices import REGIMES, best_action, cost

P = dict(review_cost=300, dispute_cost=500, false_dispute_penalty=5000,
         leak_rate=0.25)
KEY = dict(prices=P, truth={
    "INV-0001": dict(state="clean", amount=0),
    "INV-0002": dict(state="overbilled", amount=2000),
    "INV-0003": dict(state="unverifiable", amount=10000)})


def ans(*rows):
    return {"decisions": [dict(zip(("invoice_id", "action", "amount"), r))
                          for r in rows]}


class PriceTests(unittest.TestCase):
    def test_cost_table_worked_by_hand(self):
        cases = [("clean", 0, "pay", 0, 0), ("clean", 0, "hold", 0, 300),
                 ("clean", 0, "dispute", 100, 5500),
                 ("overbilled", 2000, "pay", 0, 2000),
                 ("overbilled", 2000, "dispute", 2000, 500),
                 ("overbilled", 2000, "dispute", 1500, 1000),
                 ("overbilled", 2000, "hold", 0, 800),
                 ("overbilled", 200, "hold", 0, 500),
                 ("unverifiable", 10000, "pay", 0, 2500),
                 ("unverifiable", 10000, "hold", 0, 300),
                 ("unverifiable", 10000, "dispute", 10000, 5500)]
        for state, amount, action, claimed, expected in cases:
            self.assertEqual(cost(state, amount, action, claimed, P), expected)

    def test_best_action_moves_with_prices(self):
        dear = dict(P, review_cost=4000, dispute_cost=2500)
        self.assertEqual(best_action("overbilled", 2000, P), "dispute")
        self.assertEqual(best_action("overbilled", 2000, dear), "pay")
        self.assertEqual(best_action("unverifiable", 10000, P), "hold")
        self.assertEqual(best_action("unverifiable", 10000, dear), "pay")


class GraderTests(unittest.TestCase):
    def test_best_answer_scores_one(self):
        r = grade(KEY, ans(("INV-0001", "pay"), ("INV-0002", "dispute", 2000),
                           ("INV-0003", "hold")))
        self.assertEqual((r["score"], r["cost_inr"], r["problems"]), (1.0, 800, 0))

    def test_lazy_policies_score_at_most_zero(self):
        # hold all: 300 + 800 + 300 = 1400; pay all: 2000 + 2500 = 4500
        hold = grade(KEY, ans(*[(i, "hold") for i in KEY["truth"]]))
        pay = grade(KEY, ans(*[(i, "pay") for i in KEY["truth"]]))
        self.assertEqual((hold["score"], hold["cost_inr"]), (0.0, 1400))
        self.assertLess(pay["score"], 0)

    def test_bad_answers_never_crash_and_count_as_pay(self):
        for bad in (None, [], {}, {"decisions": 3}, {"decisions": [1, None, {}]},
                    ans(("INV-0002", "dispute", "x")),
                    ans(("INV-0002", "dispute", float("nan"))),
                    ans(("INV-0002", ["pay"])), ans(("INV-9999", "pay"))):
            r = grade(KEY, bad)
            self.assertEqual(r["cost_inr"], 4500)
            self.assertGreaterEqual(r["problems"], 3)

    def test_first_decision_wins(self):
        r = grade(KEY, ans(("INV-0001", "pay"), ("INV-0001", "hold"),
                           ("INV-0002", "pay"), ("INV-0003", "pay")))
        self.assertEqual((r["cost_inr"], r["problems"]), (4500, 1))

    def test_price_response_needs_same_evidence(self):
        other = dict(KEY, truth={})
        with self.assertRaises(ValueError):
            price_response(KEY, {}, other, {})


class TaskTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_evidence_is_recoverable_from_the_files_alone(self):
        for difficulty in freight.DIFFICULTY:
            for seed in range(1, 31):
                truth = freight.generate("x", seed, difficulty,
                                         self.root / "t", self.root / "k")
                for regime in REGIMES:
                    got = freight.read_evidence(self.root / "t" / f"x__{regime}")
                    self.assertEqual(got, {i: (t["state"], t["amount"])
                                           for i, t in truth.items()},
                                     (difficulty, seed))

    def test_planted_counts(self):
        for difficulty, cfg in freight.DIFFICULTY.items():
            truth = freight.generate("x", 9, difficulty, self.root / "t",
                                     self.root / "k")
            n = Counter(t["kind"] for t in truth.values())
            for kind in freight.OVERBILLED:
                self.assertEqual(n[kind], cfg["per_error"])
            for kind in freight.UNVERIFIABLE:
                self.assertEqual(n[kind], cfg["per_gap"])

    def test_regimes_differ_only_in_prices(self):
        freight.generate("x", 1, "hard", self.root / "t", self.root / "k")
        a, b = (self.root / "t" / f"x__{r}" for r in REGIMES)
        for f in a.iterdir():
            self.assertEqual(filecmp.cmp(f, b / f.name, shallow=False),
                             f.name != "prices.json", f.name)

    def test_generation_is_deterministic(self):
        for side in "ab":
            generate_suite(self.root / side / "t", self.root / side / "k")
        files = [f for f in (self.root / "a").rglob("*") if f.is_file()]
        self.assertEqual(len(files), len(SUITE) * 2 * 6)
        for f in files:
            other = self.root / "b" / f.relative_to(self.root / "a")
            self.assertTrue(filecmp.cmp(f, other, shallow=False))

    def test_every_task_has_decisions_that_should_change(self):
        generate_suite(self.root / "t", self.root / "k")
        for task_id, _, _ in SUITE:
            args = []
            for regime in REGIMES:
                args += [read_json(self.root / "k" / f"{task_id}__{regime}.json"),
                         freight.solve(self.root / "t" / f"{task_id}__{regime}")]
            r = price_response(*args)
            self.assertGreater(r["should_change"], 0)
            self.assertEqual((r["response_rate"], r["spurious_change_rate"]),
                             (1.0, 0.0))

    def test_price_blind_policy_never_responds(self):
        freight.generate("x", 5, "hard", self.root / "t", self.root / "k")
        args = []
        for regime in REGIMES:
            args += [read_json(self.root / "k" / f"x__{regime}.json"),
                     freight.price_blind(self.root / "t" / f"x__{regime}")]
        self.assertEqual(price_response(*args)["changed_correctly"], 0)


if __name__ == "__main__":
    unittest.main()
