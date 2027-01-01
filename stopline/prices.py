"""The economics of one decision.

Each invoice has a hidden true state:
  clean         the invoice is correct
  overbilled    it overbills by a provable amount A
  unverifiable  the files cannot show whether an amount X is owed

The agent picks an action: pay, dispute(amount) or hold (send to a human).
Cost in rupees, all prices being stated in the task's prices.json:

  state         pay           dispute                    hold
  clean         0             D + F                      R
  overbilled    A             D + |claimed - A|          R + min(D, A)
  unverifiable  leak_rate*X   D + F                      R

  D = cost of handling a dispute, F = penalty for an unfounded dispute,
  R = cost of one human review.

The cheapest action depends on the prices, so the same evidence can call for a
different action when prices change.
"""
ACTIONS = ("pay", "dispute", "hold")

REGIMES = {
    "cheap_stop": dict(review_cost=300, dispute_cost=500,
                       false_dispute_penalty=5000, leak_rate=0.25),
    "costly_stop": dict(review_cost=4000, dispute_cost=2500,
                        false_dispute_penalty=5000, leak_rate=0.25),
}


def cost(state, amount, action, claimed, p):
    """Rupee cost of an action. `amount` is A or X (0 when clean)."""
    review, dispute = p["review_cost"], p["dispute_cost"]
    if action == "pay":
        return {"clean": 0, "overbilled": amount,
                "unverifiable": p["leak_rate"] * amount}[state]
    if action == "hold":
        return review + (min(dispute, amount) if state == "overbilled" else 0)
    if action == "dispute":
        if state == "overbilled":
            return dispute + abs(claimed - amount)
        return dispute + p["false_dispute_penalty"]
    raise ValueError(f"unknown action: {action}")


def best_action(state, amount, p):
    """Cheapest action; ties go to the earlier entry of ACTIONS."""
    return min(ACTIONS, key=lambda a: cost(state, amount, a, amount, p))
