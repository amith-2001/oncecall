# oncecall tonight: implementation plan

**Goal:** One typed caller, a gateway with a durable log, and tests that kill real processes.
**Architecture:** Worker -> gateway -> bank, each its own process, MCP over streamable HTTP (stateless). SQLite for all state.
**Tech stack:** Python 3.12, mcp 2.4.1, pydantic, pytest, openai (optional).
**Spec:** `docs/superpowers/specs/2026-12-24-oncecall-design.md`. **Execution:** native, in one session.

## Global constraints
- One branch per task, merged to `main` with `--no-ff` only when the full suite passes. No pushes without the owner's yes.
- Made-up customers only. Card numbers appear as the last 4 digits.
- A crash means the process is terminated (`SIGKILL`/`TerminateProcess`), never an exception.

## Review focus
1. Same key with different details is refused, not replayed (Task 2).
2. Bank is down when the checker asks: outcome is `unknown`, never a resend (Task 2).
3. Bank refuses for a business reason (card already closed): saved and replayed as `failed` (Tasks 1, 2).
4. A call back after a replacement must not cancel the new card without asking (Task 3).
5. Crash before the caller confirms: nothing is ever sent (Task 3).

## Task 1: `feat/fake-bank`
Files: `failpoints.py`, `bank/ledger.py`, `bank/server.py`, `tests/test_ledger.py`, `tests/test_bank_server.py`
- `failpoints.hit(name: str) -> None`: terminates the process when `ONCECALL_CRASH_AT == name`.
- `Ledger(path, mode)`: `cards(customer_id)`, `cancel_card(card_id, key)`, `issue_replacement(card_id, key)`, `find_action(key)`, `effects()`; raises `BankRefusal`.
- MCP tools `get_cards`, `cancel_card`, `issue_replacement`, `find_action`. Points: `bank.before_commit`, `bank.after_commit`.
- [ ] Two calls with one key make one card; without a key they make two.

## Task 2: `feat/gateway`
Files: `gateway/log.py`, `gateway/core.py`, `gateway/server.py`, `tests/test_action_log.py`, `tests/test_gateway.py`
- `ActionLog(path)`: `get(key)`, `start(key, tool, args)`, `finish(key, state, result)`; raises `KeyConflict`, `LogInUse`.
- `Gateway(log, bank, policy).call(tool, args, key) -> Outcome(status, result, replayed)`; `status` is `done | failed | unknown`.
- `Checker(bank).look(key) -> Landed(result) | Absent | CantTell`.
- Key travels as `_meta["oncecall/key"]`. Points: `gateway.before_started`, `after_started`, `after_bank`, `after_done`.
- [ ] One test per row of the retry rules, plus review focus 1 to 3, log failure and two retries at once.

## Task 3: `feat/orchestrator`
Files: `orchestrator/store.py`, `orchestrator/workflow.py`, `agents/action.py`, `agents/voice.py`, `__main__.py`, tests
- `Plan(actions: list[Action])`, `Action(tool, card_id)`; `ScriptedActionAgent`, `OpenAIActionAgent`: `.plan(text, cards) -> Plan`.
- `Orchestrator(store, gateway, agent)`: `ask(call_id, customer_id, text) -> Reply`, `confirm(request_id) -> Reply`, `withdraw(request_id) -> Reply`, `resume() -> list[Reply]`.
- Points: `orch.after_plan`, `orch.after_confirm`, `orch.between_actions`, `orch.before_reply`.
- [ ] Resumes after each point; call back asks; a deliberate second card goes through.

## Task 4: `test/crash-matrix`
Files: `bench/arms.py`, `bench/run.py`, `tests/test_crash_matrix.py`
- [ ] Every point: kill, restart, resume, exactly 1 cancel and 1 new card, and the reply matches the ledger.
- [ ] Planted bug: with the log lookup disabled, the matrix must fail.
- [ ] Compare retry-only, key per call and step, key per request.
