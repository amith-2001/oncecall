"""What the caller hears. Every sentence about an action is filled in from saved state."""


def join(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def ago(seconds: float) -> str:
    minutes = int(seconds // 60)
    if minutes < 1:
        return "just now"
    if minutes < 60:
        return f"{minutes} minute{'s' * (minutes != 1)} ago"
    hours = minutes // 60
    return f"{hours} hour{'s' * (hours != 1)} ago"


def _will(action) -> str:
    if action.tool == "cancel_card":
        return f"cancel your card ending {action.last4}"
    return f"send a new card to replace the one ending {action.last4}"


def _did(action) -> str:
    if action.tool == "cancel_card":
        return f"cancelled your card ending {action.last4}"
    return f"sent you a new card ending {action.result['last4']}"


def read_back(actions, already_done=()) -> str:
    before = f"I've already {join([_did(a) for a in already_done])}. " if already_done else ""
    return f"{before}I'll {join([_will(a) for a in actions])}. Is that right?"


def already(done, when: str, again) -> str:
    text = f"I already {join([_did(a) for a in done])}, {when}."
    if not again:
        return f"{text} There's nothing more to do."
    return f"{text} If you say yes, I'll also {join([_will(a) for a in again])}. Do you want that?"


def outcome(actions) -> str:
    return " ".join(_outcome(a) for a in actions)


def _outcome(a) -> str:
    cancel = a.tool == "cancel_card"
    if a.state == "done":
        return f"I've {_did(a)}."
    if a.state == "failed":
        return f"I couldn't {_will(a)}: {a.result['reason']}."
    if a.state == "withdrawn":
        return f"I didn't {_will(a)}, as you asked."
    what = f"your card ending {a.last4} was cancelled" if cancel else "your new card was sent"
    return f"I don't know yet whether {what}. I won't send it a second time while that's unclear."


def afterwards(actions) -> str:
    return "That was already under way. " + outcome(actions)


NOTHING_DONE = "OK, I haven't done anything."
CLARIFY = "I can cancel a card or send a new one. Which would you like?"
UNAVAILABLE = "I can't reach the bank right now. Nothing has been done. Please try again shortly."
