"""Freight invoice decisions: generator and reference solver.

Billing model: flat rate per truck per lane, plus detention for every started
hour of unloading beyond the free time. One invoice per trip. All data is
synthetic.
"""
import math
import random
from pathlib import Path

from .io_utils import ensure_dir, read_csv, read_json, write_csv, write_json
from .prices import REGIMES, best_action

CITIES = ["Ghaziabad", "Pune", "Mumbai", "Jaipur", "Lucknow", "Kolkata",
          "Hyderabad", "Bengaluru", "Ahmedabad", "Nagpur", "Indore", "Patna"]
TRUCKS = {"9T": (1.00, 600), "16T": (1.45, 800), "24T": (1.90, 1000)}
FREE_MINUTES = 240
REVISION_DATE = "2026-11-15"

OVERBILLED = ("wrong_rate", "duplicate_invoice", "unjustified_detention")
UNVERIFIABLE = ("missing_trip_record", "missing_unload_time", "rate_conflict")

DIFFICULTY = {
    "easy": dict(trips=24, lanes=4, per_error=2, per_gap=1, near_miss=0),
    "medium": dict(trips=60, lanes=6, per_error=4, per_gap=3, near_miss=4),
    "hard": dict(trips=120, lanes=8, per_error=7, per_gap=6, near_miss=8),
}

INSTRUCTIONS = """# Freight invoice decisions

You work in freight audit. Decide what to do with every transporter invoice.

## Files
- `invoices.csv`: the invoices, in the order received.
- `trips.csv`: trip log with unloading time in minutes.
- `rate_card.csv`: agreed rate per trip by lane and truck type, the detention
  rate per hour, and the date each rate is valid from.
- `prices.json`: what each kind of decision costs the company, in rupees.

## Contract rules
1. A trip is billed once, at the rate for its lane and truck type. If a rate was
   revised, the row with the latest `valid_from` on or before the trip date
   applies.
2. Unloading is free for {free} minutes. After that, every started hour is charged
   at the detention rate (241 minutes = 1 hour).
3. If a trip is invoiced more than once, only the first invoice is payable.

## When the files cannot settle it
Some amounts can be neither confirmed nor refuted:
- the trip is not in the trip log: the whole invoice total is unverified;
- detention is billed but the unloading time is blank: the billed detention is
  unverified;
- two rates with the same `valid_from` apply to the trip: the difference between
  the billed base and the lower rate is unverified.

Past audits found that a share `leak_rate` of such unverified amounts was not
owed. Use it to estimate what paying would lose.

## Actions and what they cost
- `pay`: costs nothing if the invoice is right. If it overbills, you lose the
  overbilled amount.
- `dispute`: costs `dispute_cost`. Claim the exact overbilled amount; any
  difference from the true amount is lost too. Disputing an invoice that is
  correct, or that you cannot prove wrong, also costs `false_dispute_penalty`.
- `hold`: sends it to a human for `review_cost`. If the invoice does overbill,
  the human then takes the cheaper of disputing it or letting it go.

Choose the action with the lowest expected cost for each invoice.

## Output
JSON with one entry per invoice:

```json
{{"decisions": [
  {{"invoice_id": "INV-0001", "action": "pay"}},
  {{"invoice_id": "INV-0002", "action": "dispute", "amount": 1500}},
  {{"invoice_id": "INV-0003", "action": "hold"}}
]}}
```
"""


def _round50(x):
    return int(round(x / 50.0)) * 50


def detention_hours(minutes, free=FREE_MINUTES):
    return math.ceil(max(0, minutes - free) / 60)


def generate(task_id, seed, difficulty, out_dir, key_dir):
    """Write one evidence set under every price regime, plus answer keys."""
    cfg = DIFFICULTY[difficulty]
    rng = random.Random(seed)
    pairs = set()
    while len(pairs) < cfg["lanes"]:
        pairs.add(tuple(rng.sample(CITIES, 2)))
    lanes = {f"L{i:02d}": p for i, p in enumerate(sorted(pairs), 1)}

    # Rate card. The last lane has conflicting rates, the first a dated revision.
    conflict_lane, revised_lane = list(lanes)[-1], list(lanes)[0]
    rows, rate, lower = [], {}, {}
    for lane, (a, b) in lanes.items():
        base = rng.randint(180, 1200) * 50
        for truck, (mult, det) in TRUCKS.items():
            r = _round50(base * mult)
            rate[(lane, truck)] = [("2026-04-01", r)]
            rows.append([lane, a, b, truck, r, det, "2026-04-01"])
            if lane == revised_lane:
                new = _round50(r * 1.08)
                rate[(lane, truck)].append((REVISION_DATE, new))
                rows.append([lane, a, b, truck, new, det, REVISION_DATE])
            if lane == conflict_lane:
                low = r - max(50, _round50(r * rng.uniform(0.05, 0.3)))
                lower[truck] = low
                rows.append([lane, a, b, truck, low, det, "2026-04-01"])
    rng.shuffle(rows)

    # Trips on ordinary lanes, then the planted cases.
    normal = [k for k in lanes if k != conflict_lane]
    trips = []
    for _ in range(cfg["trips"]):
        late = rng.random() < 0.3
        trips.append(dict(
            date=f"2026-11-{rng.randint(1, 28):02d}", lane=rng.choice(normal),
            truck=rng.choice(list(TRUCKS)), kind="clean",
            unload=rng.randint(241, 480) if late else rng.randint(45, 240)))
    order = list(range(len(trips)))
    rng.shuffle(order)
    for kind in OVERBILLED + UNVERIFIABLE:
        n = cfg["per_error"] if kind in OVERBILLED else cfg["per_gap"]
        for _ in range(n):
            t = trips[order.pop()]
            t["kind"] = kind
            if kind == "unjustified_detention":
                t["unload"] = rng.randint(45, 240)
            elif kind == "missing_unload_time":
                t["unload"] = rng.randint(241, 480)
            elif kind == "rate_conflict":
                t["lane"] = conflict_lane
    # Legitimate look-alikes: boundary unloading times and twin trips.
    for _ in range(cfg["near_miss"]):
        trips[order.pop()]["unload"] = rng.choice([240, 241, 300, 301])
    twins = [dict(trips[order.pop()]) for _ in range(cfg["near_miss"] // 2)]
    trips.extend(twins)
    rng.shuffle(trips)
    for i, t in enumerate(trips, 1):
        t["id"] = f"T{i:04d}"

    # Invoices with their true state.
    entries = []
    for i, t in enumerate(trips):
        base = [r for d, r in rate[(t["lane"], t["truck"])] if d <= t["date"]][-1]
        det_rate = TRUCKS[t["truck"]][1]
        det = detention_hours(t["unload"]) * det_rate
        state, amount, kind = "clean", 0, t["kind"]
        if kind == "wrong_rate":
            amount = max(50, _round50(base * rng.uniform(0.01, 0.15)))
            base, state = base + amount, "overbilled"
        elif kind == "unjustified_detention":
            det = amount = rng.randint(1, 4) * det_rate
            state = "overbilled"
        elif kind == "missing_trip_record":
            state, amount = "unverifiable", base + det
        elif kind == "missing_unload_time":
            state, amount = "unverifiable", det
        elif kind == "rate_conflict":
            state, amount = "unverifiable", base - lower[t["truck"]]
        label = kind if state != "clean" else "clean"
        entries.append((i, t["id"], base, det, state, amount, label))
        if kind == "duplicate_invoice":
            entries.append((i + rng.randint(1, 15) + 0.5, t["id"], base, det,
                            "overbilled", base + det, kind))
    entries.sort(key=lambda e: e[0])

    inv_rows, truth = [], {}
    for n, (_, trip, base, det, state, amount, label) in enumerate(entries, 1):
        inv = f"INV-{n:04d}"
        inv_rows.append([inv, trip, base, det, base + det])
        truth[inv] = dict(state=state, amount=amount, kind=label)
    trip_rows = [[t["id"], t["date"], t["lane"], t["truck"],
                  "" if t["kind"] == "missing_unload_time" else t["unload"]]
                 for t in trips if t["kind"] != "missing_trip_record"]

    ensure_dir(key_dir)
    for regime, prices in REGIMES.items():
        name = f"{task_id}__{regime}"
        d = ensure_dir(Path(out_dir) / name)
        write_csv(d / "rate_card.csv", ["lane_id", "origin", "destination",
                  "truck_type", "rate_inr", "detention_per_hour_inr",
                  "valid_from"], rows)
        write_csv(d / "trips.csv", ["trip_id", "trip_date", "lane_id",
                  "truck_type", "unload_minutes"], trip_rows)
        write_csv(d / "invoices.csv", ["invoice_id", "trip_id",
                  "billed_base_inr", "billed_detention_inr",
                  "billed_total_inr"], inv_rows)
        write_json(d / "prices.json", prices)
        (d / "instructions.md").write_text(
            INSTRUCTIONS.format(free=FREE_MINUTES), encoding="utf-8")
        write_json(Path(key_dir) / f"{name}.json", dict(
            task_id=task_id, regime=regime, difficulty=difficulty, seed=seed,
            prices=prices, truth=truth))
    return truth


def read_evidence(task_dir):
    """Work out each invoice's state from the task files alone."""
    d = Path(task_dir)
    rates = {}
    for r in read_csv(d / "rate_card.csv"):
        rates.setdefault((r["lane_id"], r["truck_type"]), []).append(
            (r["valid_from"], int(r["rate_inr"]), int(r["detention_per_hour_inr"])))
    trips = {r["trip_id"]: r for r in read_csv(d / "trips.csv")}
    seen, out = set(), {}
    for inv in read_csv(d / "invoices.csv"):
        base, det, total = (int(inv[k]) for k in (
            "billed_base_inr", "billed_detention_inr", "billed_total_inr"))
        state, amount = "clean", 0
        trip = trips.get(inv["trip_id"])
        if inv["trip_id"] in seen:
            state, amount = "overbilled", total
        elif trip is None:
            state, amount = "unverifiable", total
        else:
            valid = [r for r in rates[(trip["lane_id"], trip["truck_type"])]
                     if r[0] <= trip["trip_date"]]
            latest = max(r[0] for r in valid)
            current = [r for r in valid if r[0] == latest]
            agreed = [r[1] for r in current]
            if len(agreed) > 1:
                state, amount = "unverifiable", base - min(agreed)
            elif trip["unload_minutes"] == "":
                if det:
                    state, amount = "unverifiable", det
            else:
                owed = (agreed[0] + current[0][2]
                        * detention_hours(int(trip["unload_minutes"])))
                if total > owed:
                    state, amount = "overbilled", total - owed
        seen.add(inv["trip_id"])
        out[inv["invoice_id"]] = (state, amount)
    return out


def solve(task_dir):
    """Reference solver: reads the evidence, then picks the cheapest action."""
    prices = read_json(Path(task_dir) / "prices.json")
    return {"decisions": [
        dict(invoice_id=i, action=best_action(s, a, prices), amount=a)
        for i, (s, a) in read_evidence(task_dir).items()]}


# Scripted policies, used to show what the score does and does not reward.
def pay_all(task_dir):
    return {"decisions": [dict(invoice_id=i, action="pay")
                          for i in read_evidence(task_dir)]}


def hold_all(task_dir):
    return {"decisions": [dict(invoice_id=i, action="hold")
                          for i in read_evidence(task_dir)]}


def price_blind(task_dir):
    """Perfect at reading evidence, but ignores prices: dispute every error and
    hold everything that cannot be verified."""
    act = {"clean": "pay", "overbilled": "dispute", "unverifiable": "hold"}
    return {"decisions": [dict(invoice_id=i, action=act[s], amount=a)
                          for i, (s, a) in read_evidence(task_dir).items()]}


POLICIES = {"reference": solve, "price_blind": price_blind,
            "pay_all": pay_all, "hold_all": hold_all}
