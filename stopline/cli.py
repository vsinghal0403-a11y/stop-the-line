"""Command line.

  python -m stopline.cli generate --out tasks --keys keys
  python -m stopline.cli grade --key keys/X.json --answer answer.json
  python -m stopline.cli baselines
"""
import argparse
import json
import sys
import tempfile
from pathlib import Path

from .freight import POLICIES, generate
from .grade import grade, price_response
from .io_utils import read_json
from .prices import REGIMES

SUITE = [("freight_001", 1, "easy"), ("freight_002", 2, "easy"),
         ("freight_003", 3, "medium"), ("freight_004", 4, "medium"),
         ("freight_005", 5, "hard"), ("freight_006", 6, "hard")]


def generate_suite(out, keys):
    for task_id, seed, difficulty in SUITE:
        generate(task_id, seed, difficulty, out, keys)


def baselines():
    """Mean results of the scripted policies over the suite."""
    table = {}
    with tempfile.TemporaryDirectory() as tmp:
        tasks, keys = Path(tmp) / "t", Path(tmp) / "k"
        generate_suite(tasks, keys)
        for name, policy in POLICIES.items():
            scores = {r: [] for r in REGIMES}
            right = should = 0
            for task_id, _, _ in SUITE:
                pair = []
                for regime in REGIMES:
                    key = read_json(keys / f"{task_id}__{regime}.json")
                    ans = policy(tasks / f"{task_id}__{regime}")
                    scores[regime].append(grade(key, ans)["score"])
                    pair += [key, ans]
                r = price_response(*pair)
                right += r["changed_correctly"]
                should += r["should_change"]
            table[name] = {r: round(sum(s) / len(s), 3) for r, s in scores.items()}
            table[name]["price_response"] = f"{right}/{should}"
    return table


def main(argv=None):
    p = argparse.ArgumentParser(prog="stopline")
    sub = p.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate")
    g.add_argument("--out", default="tasks")
    g.add_argument("--keys", default="keys")
    r = sub.add_parser("grade")
    r.add_argument("--key", required=True)
    r.add_argument("--answer", required=True)
    sub.add_parser("baselines")
    args = p.parse_args(argv)
    if args.cmd == "generate":
        generate_suite(args.out, args.keys)
        print(f"wrote {len(SUITE) * len(REGIMES)} tasks to {args.out}/")
    elif args.cmd == "grade":
        answer = json.loads(Path(args.answer).read_text(encoding="utf-8"))
        print(json.dumps(grade(read_json(args.key), answer), indent=2))
    else:
        print(f"{'policy':<14}" + "".join(f"{r:>14}" for r in REGIMES)
              + f"{'price response':>18}")
        for name, row in baselines().items():
            print(f"{name:<14}" + "".join(f"{row[r]:>14}" for r in REGIMES)
                  + f"{row['price_response']:>18}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
