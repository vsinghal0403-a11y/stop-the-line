# Stop the Line

**Do AI agents price their own mistakes?** A prototype benchmark for
decision-making in freight invoice audit.

In Lean manufacturing, *jidoka* means stopping the line when something is wrong.
Stopping too late lets a defect through. Stopping for everything halts the plant.
A good operator weighs the two, and that balance depends on what each mistake
costs.

An agent doing back-office work faces the same choice on every line item: pay the
invoice, dispute it, or stop and ask a human. This benchmark states the rupee cost
of each choice, then **changes the prices while the evidence stays identical**. An
agent that understands the trade-off should change some decisions and leave the
rest alone.

**Status: early prototype.** One task family, 12 example tasks, a reference
solver, graders and 13 tests. No AI model has been evaluated yet.

## The task

The agent gets a rate card, a trip log, a list of invoices and a price list. For
each invoice it answers `pay`, `dispute` (with an amount) or `hold`.

| Hidden state | Cases planted |
|---|---|
| Overbilled, provable | wrong rate, duplicate invoice, detention billed inside free time |
| Unverifiable from the files | trip missing from the log, unloading time blank, two conflicting rates |
| Clean, but looks suspicious | unloading at exactly the free-time limit, identical twin trips, a dated rate revision |

Each evidence set is issued under two price regimes, `cheap_stop` and
`costly_stop`. Only `prices.json` differs between them.

## Scoring

Every decision has an expected cost in rupees (see `stopline/prices.py`).

- **Score:** 1 is the cheapest possible set of decisions. 0 is no better than
  paying everything or holding everything, whichever is cheaper.
- **Price response:** of the invoices whose best action changes between regimes,
  the share the agent got right under both.
- **Spurious change:** decisions that moved when they should not have.

Scripted policies, not AI models, over the 12 example tasks:

| Policy | Score, cheap stop | Score, costly stop | Price response |
|---|---|---|---|
| Reference solver | 1.000 | 1.000 | 62/62 |
| Reads evidence perfectly, ignores prices | 0.995 | 0.904 | 0/62 |
| Hold everything | 0.000 | -0.053 | 0/62 |
| Pay everything | -16.935 | -0.167 | 0/62 |

The second row is the reason for the project. A policy blind to prices looks
nearly perfect on the overall score and fails every price-response case.

## Run it

Python standard library only.

```bash
python -m unittest discover -s tests -t .
python -m stopline.cli baselines
python -m stopline.cli generate --out tasks --keys keys
python -m stopline.cli grade --key keys/freight_001__cheap_stop.json --answer answer.json
```

Give an agent one folder from `tasks/`, never the matching file in `keys/`. The
same seed always produces the same files. The seeds here are public, so this set is
for development and not for evaluation.

## Limitations

- All data is synthetic. Lanes, rates, prices and the 25% leak rate are invented
  and do not come from any company.
- Each invoice has at most one problem, and contract rules are simplified.
- Two price regimes show whether an agent responds, not how finely.
- The reference solver and generator were written together, so agreement between
  them shows consistency, not realism.

## Related work

[AgentAbstain](https://arxiv.org/abs/2607.10059) tests whether agents know when
not to act. [BankGateBench](https://arxiv.org/abs/2612.04538) tests when a banking
action needs human approval.
[EcoAgent-Bench](https://arxiv.org/abs/2608.05519) tests economic choices under
abstract budgets. [SupChain-Bench](https://arxiv.org/abs/2602.07342) tests supply
chain knowledge and tool use. This project differs by stating the money cost of
each line-item decision and varying it with the evidence held fixed.

## Authorship

Project by Vishesh Singhal. The code was written with an AI coding assistant
(Claude).

## Licence

MIT, see `LICENSE`.
