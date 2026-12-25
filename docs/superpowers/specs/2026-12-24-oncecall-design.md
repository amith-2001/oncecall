# oncecall: design (tonight's slice)

Approved 2026-12-24. Visual version: the "Crash-proof voice agent" page.

## Intent
A caller says "cancel my card and send a new one". The agent crashes, the line drops or the
caller rings back. Today that can issue two cards, or none. The claim we want to earn:
**it never acts twice, and never tells the caller something false.**

## Goals
- Each confirmed action takes effect once in the bank's own ledger, for a crash at every named point.
- A reworded call back finds the earlier request instead of repeating it.
- A caller who really wants a second card gets one.
- What the agent says always agrees with the ledger, including "I don't know yet".

## Non-goals tonight
Audio, random fault injection, OpenTelemetry, the joint account, several gateway processes.

## Anti-goals
Claiming "exactly once" for a bank that cannot support it. Refusing real requests to look safe.

## Approaches
1. **Our own small gateway in Python (picked).** We control every crash point.
2. Reuse the Go gateway from github.com/abhishek-pandey7: it has no licence, so we can't use its code.
3. Temporal or DBOS: they resume workflows but still can't know if the bank acted. Can be swapped in later.

## Parts
Three processes talking MCP over local HTTP: the call worker (orchestrator + agents), the gateway, the bank.

- **Bank**: SQLite ledger. Runs in one of three modes: `native_key` (honours a key), `lookup`
  (records a reference and can be asked about it, but doesn't dedupe), `none` (neither).
- **Gateway**: MCP proxy. Writes `started` before sending, then `done`, `failed` or `unknown`.
  Refuses an action with no key, or a known key with different details. If the log can't be
  written, nothing is sent. Only one gateway may use a log at a time.
- **Checker**: read-only. Asks the bank whether a key landed.
- **Orchestrator**: saves the plan before acting, so a restart never asks the model again.
  Key = request id + action index.
- **Action agent**: turns words into a plan, checked against a strict shape. Scripted for tests, OpenAI for real.
- **Voice agent**: typed tonight. Outcome sentences are fixed templates filled from saved state.

## Retry rules
| Log says | Gateway does |
|---|---|
| nothing | write `started`, then send |
| `done` or `failed` | return the saved result |
| `started` or `unknown`, bank has it | save as `done`, return it |
| `started`, bank doesn't have it, `native_key` | send again with the same key |
| `started`, bank doesn't have it, `lookup` or `none` | `unknown`: the first send may still be in flight |

## Finding an earlier request
Match on customer, tool and **account**, not card number: after a replacement the card number
has changed. If an action matches one from the last 24 hours, ask before doing it again.
Unfinished requests are finished first.

## Limits
Exactly once needs a bank that honours a key. With `lookup` or `none` the promise is
"at most once, and we say when we're unsure".
