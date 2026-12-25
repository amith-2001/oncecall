"""Fast decisions about words, made while the caller is still talking. No model involved."""

import re
from difflib import SequenceMatcher

YES = r"yes|yeah|yep|yup|correct|sure|ok|okay|right|that's right|that is right|go ahead|please do|do it|absolutely|definitely"
NO = r"no|nope|nah|stop|don't|do not|never mind|nevermind|cancel that|forget it"
POLITE = r"please|thanks|thank you|um|uh|well|oh|wait|that's|it's|great|fine"
MURMURS = {"mm", "mhm", "hmm", "uh", "um", "ah", "oh", "huh", "ok", "okay", "right"}


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower().replace("’", "'"))


def quick(text: str) -> str | None:
    """A plain "yes" or "no". Anything longer or mixed goes to the model."""
    said = " ".join(words(text))
    for meaning, core in (("yes", YES), ("no", NO)):
        if re.fullmatch(rf"(?:(?:{core}|{POLITE})(?: |$))+", said) and re.search(rf"\b(?:{core})\b", said):
            return meaning
    return None


def wants_to_stop(text: str) -> bool:
    return bool(re.match(r"(?:(?:oh|um|uh|ok|please) )*(?:no|stop|wait|hold on|hang on|don't|do not|cancel that)\b",
                         " ".join(words(text))))


def is_murmur(text: str) -> bool:
    """"Mm-hm" means "carry on", not "let me speak"."""
    return set(words(text)) <= MURMURS


def is_echo(text: str, saying: str) -> bool:
    """Whether these words are most likely the agent's own voice, picked up by the microphone."""
    heard, spoken = words(text), words(saying)
    if not heard:
        return False
    matched = sum(m.size for m in SequenceMatcher(None, heard, spoken, autojunk=False).get_matching_blocks())
    return matched / len(heard) >= 0.75
