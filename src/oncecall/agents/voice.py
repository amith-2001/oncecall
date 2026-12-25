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
    going = {a.last4 for a in actions if a.tool == "cancel_card"}
    will = ["send you a new one" if a.tool == "issue_replacement" and a.last4 in going else _will(a) for a in actions]
    return f"{before}I'll {join(will)}. Is that right?"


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

GREETING = "Hi, Practice Bank card line, I'm an automated assistant. How can I help?"
WELCOME_BACK = "Welcome back. In case we got cut off earlier:"
LOST_YOU = "Sorry, I lost you for a moment."
SAY_AGAIN = "Could you say that again?"
MISSED = "And in case you missed it:"
ANYTHING_ELSE = "Is there anything else?"
ONE_MOMENT = "One moment."
ON_IT = "OK, one moment."
STILL_HERE = "This is taking longer than usual. I'm still here."
STOPPING = "OK, stopping."
LEFT_ALONE = "OK, I'll leave it as it is. Is there anything else?"
DIDNT_CATCH = "Sorry, I didn't catch that."
GOODBYE = "Thanks for calling. Goodbye."
TROUBLE = ("Sorry, I'm having trouble on my side. Nothing has been done about what you just said."
           " Could you say it again?")
ABILITIES = "I can cancel a card, send a new one, or tell you which cards you have."
NO_PERSON = "I can't put you through to a person."
CANT_HELP = "I don't have an answer for that."
DELIVERY = "I don't have a delivery date for new cards."
NOTHING_YET = "I haven't done anything for you in the last day."


def cards(known) -> str:
    states = {"issued": "is on its way", "active": "is active", "cancelled": "is cancelled"}
    if not known:
        return "I can't see any cards for you."
    return f"You have {join([f'a card ending {c['last4']}, which {states[c['status']]}' for c in known])}."
