# oncecall

A phone agent for a (made-up) bank whose actions happen once, even when the bank, the gateway or
the agent itself is killed halfway, or the caller hangs up and rings back.

## Talk to it

You need Python 3.12, Chrome, a microphone, and [Claude Code](https://code.claude.com) signed in.

```bash
python -m venv .venv
.venv/Scripts/activate        # macOS and Linux: source .venv/bin/activate
pip install -e ".[dev]"
oncecall start
```

A page opens in Chrome. Press **Call** and say "I lost my card, cancel it and send me a new one."
Then press one of the "Break something" buttons and try again, or hang up halfway and ring back.
Headphones work best. `oncecall start --fresh` starts with an empty bank and keeps the old records.

### With Docker

You need only Docker 25 or newer, and Chrome.

```bash
docker compose up --build
```

Open <http://localhost:8790> in Chrome and press **Call**. The bank, the gateway and the phone agent
each run in their own container. Docker starts them again when they die, so the "Break something"
buttons work here too. The agent has no network route to the bank except through the gateway.

It starts with simple keyword rules, so it works without an account. To use Claude, sign in once and
follow the link it prints:

```bash
docker compose run --rm --no-deps --entrypoint claude agent auth login
```

Then copy `.env.example` to `.env`, set `ONCECALL_MODEL=sonnet`, and run `docker compose up` again.

| To | Run |
|---|---|
| Stop, and keep the records | `docker compose down` |
| Start again with an empty bank (deletes the records) | `docker compose down`, then `docker volume rm oncecall_records` |
| Run every test | `docker compose run --rm --build tests` |
| Reproduce the results table | `docker compose run --rm --build tests python -m oncecall.bench.compare` |

### What does what

| Part | What does it |
|---|---|
| Hearing and speaking | Chrome. It sends your voice to Google to turn it into text |
| Understanding | Claude Sonnet, through your own Claude Code sign-in |
| Deciding whether to act or retry | Plain code. No model |
| What it says about your cards | Fixed sentences filled in from saved records |

Your Claude sign-in is for your own use on your own computer. To let other people call, use an API key.
No microphone? Type in the box on the page. No Claude? `oncecall start --model keywords`.

`oncecall demo` plays one typed call with a crash in it, with no browser or model.

## Results

Same faults, three designs, counting new cards in the bank's own ledger. Bold is wrong.

| New cards issued | Correct | Retry only | Key per call and step | Key per request |
|---|---|---|---|---|
| Nothing goes wrong | 1 | 1 | 1 | 1 |
| Bank crashes before issuing | 1 | 1 | 1 | 1 |
| Bank crashes after issuing | 1 | **2** | 1 | 1 |
| Call worker crashes after issuing | 1 | **2** | 1 | 1 |
| Call worker is started twice | 1 | **2** | 1 | 1 |
| Line drops, caller rings back, reworded | 1 | **2** | **2** | 1 |
| Caller really wants a second card | 2 | 2 | 2 | 2 |

- **Retry only**: calls the bank directly and retries on failure. No key, no saved state.
- **Key per call and step**: our gateway and saved steps, but a call back is unrelated to the first call.
- **Key per request**: this project.

Each cell is one run of a scripted, repeatable fault, so this shows which failures each design
handles. It is not a failure rate. On the call back we assume the caller says yes when a design
doesn't remember the first call, because they never heard that it worked.

Reproduce it with `python -m oncecall.bench.compare`.

## How it works

```
caller -> phone agent -> gateway (MCP proxy) -> bank (MCP server)
          calls.db       log.db                  bank.db
```

The gateway writes "started" to its log before it sends anything. On a retry:

| The log says | The gateway |
|---|---|
| nothing | writes "started", then sends |
| done or failed | returns the saved result |
| started, and the bank has it | saves and returns the bank's result |
| started, the bank doesn't have it, and the bank honours keys | sends again with the same key |
| started, and it can't be sure | says "unknown" and doesn't send again |

Each part is its own process. `oncecall start`, or Docker, restarts any that dies.

Four other rules matter as much:

- **The key belongs to the request, not the call.** A call back is matched on customer, action and
  account. It can't use the card number, because a replacement changes it.
- **The plan is saved before anything is sent**, so a restart never asks the model again.
- **What the agent says is filled in from saved state**, never written freely by a model.
- **A "yes" only counts once the question has been read out in full**, so the agent can't hear its
  own voice and agree with itself.

## What it can't promise

| The bank | The promise |
|---|---|
| honours a key (`native_key`) | once |
| can only be asked about a key (`lookup`) | at most once; sometimes "I don't know yet" |
| does neither (`none`) | at most once; more often "I don't know yet" |

Also not done yet:

- No phone number. You call from a page on the same computer.
- No identity check: every caller is the same made-up customer.
- The spoken calls were tested with a computer voice, not with many people, accents or noisy rooms.
- The tests and the results table use keyword rules, so they are free and repeatable. The OpenAI
  action agent has only been tested offline.
- One gateway process per log.
- Nobody is alerted when an action stays unknown.

## Tests

```bash
pytest                                  # includes killing real processes at every crash point
python -m oncecall.bench.planted_bugs   # breaks the code five ways; the crash tests must notice
python -m oncecall.bench.understanding  # asks the real Claude what 20 made-up callers meant
```

`tests/test_crash_matrix.py` kills the gateway or bank at 6 points, on either action, in all three
bank modes, and the call worker at 7 points. `tests/test_phone_line.py` does the same to a live call. A crash is the operating system ending the process,
not an exception.

## Related work

[Crash-Safe Tool-Call Gateway](https://github.com/abhishek-pandey7/Crash-Safe-Tool-Call-Gateway-for-AI-Agents)
is a general gateway in Go with a durable log, published earlier. No code is shared. This project
adds the parts specific to a phone call: call backs, rewording, changes of mind, and what the
caller is told.

## License

[MIT](LICENSE)
