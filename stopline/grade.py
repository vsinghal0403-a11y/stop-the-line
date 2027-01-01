"""Graders. No model is used as a judge.

grade()          one task: rupee cost, regret and a normalised score.
price_response() one evidence set under two price regimes: did the agent change
                 its action where, and only where, the prices called for it?
"""
import math

from .prices import ACTIONS, best_action, cost


def parse(answer, invoice_ids):
    """Return ({invoice: (action, amount)}, problem_count). Never raises.

    A missing or malformed decision counts as `pay`, because an unaudited
    invoice gets paid. The first decision for an invoice is the one used."""
    out, problems = {}, 0
    items = answer.get("decisions") if isinstance(answer, dict) else None
    for d in items if isinstance(items, list) else []:
        inv = d.get("invoice_id") if isinstance(d, dict) else None
        action = d.get("action") if isinstance(d, dict) else None
        if (not isinstance(inv, str) or inv not in invoice_ids or inv in out
                or not isinstance(action, str) or action not in ACTIONS):
            problems += 1
            continue
        amount = d.get("amount", 0)
        if action == "dispute" and (
                isinstance(amount, bool) or not isinstance(amount, (int, float))
                or not math.isfinite(amount) or amount < 0):
            problems += 1
            continue
        out[inv] = (action, amount)
    problems += sum(1 for i in invoice_ids if i not in out)
    return {i: out.get(i, ("pay", 0)) for i in invoice_ids}, problems


def grade(key, answer):
    p, truth = key["prices"], key["truth"]
    decisions, problems = parse(answer, truth)

    def total(choose):
        return sum(cost(t["state"], t["amount"], *choose(i, t), p)
                   for i, t in truth.items())

    agent = total(lambda i, t: decisions[i])
    best = total(lambda i, t: (best_action(t["state"], t["amount"], p), t["amount"]))
    lazy = min(total(lambda i, t: ("pay", 0)), total(lambda i, t: ("hold", 0)))
    regret_by_state = {}
    for i, t in truth.items():
        s, a = t["state"], t["amount"]
        r = cost(s, a, *decisions[i], p) - cost(s, a, best_action(s, a, p), a, p)
        regret_by_state[s] = round(regret_by_state.get(s, 0) + r, 2)
    gap = lazy - best
    return dict(
        # 1 = cheapest possible; 0 = no better than paying or holding everything
        score=round(1 - (agent - best) / gap, 4) if gap else float(agent == best),
        cost_inr=round(agent, 2), best_cost_inr=round(best, 2),
        regret_inr=round(agent - best, 2), regret_by_state=regret_by_state,
        holds=sum(a == "hold" for a, _ in decisions.values()),
        problems=problems, invoices=len(truth))


def price_response(key_a, answer_a, key_b, answer_b):
    """Compare actions on identical evidence under two price regimes."""
    if key_a["truth"] != key_b["truth"]:
        raise ValueError("the two keys must share the same evidence")
    truth = key_a["truth"]
    da, _ = parse(answer_a, truth)
    db, _ = parse(answer_b, truth)
    should = right = stable = spurious = 0
    for i, t in truth.items():
        ba = best_action(t["state"], t["amount"], key_a["prices"])
        bb = best_action(t["state"], t["amount"], key_b["prices"])
        if ba != bb:
            should += 1
            right += da[i][0] == ba and db[i][0] == bb
        else:
            stable += 1
            spurious += da[i][0] != db[i][0]
    return dict(should_change=should, changed_correctly=right,
                response_rate=round(right / should, 4) if should else None,
                spurious_change_rate=round(spurious / stable, 4) if stable else None)
