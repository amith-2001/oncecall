import pytest

from oncecall.voice.listening import is_echo, quick


@pytest.mark.parametrize("text, meaning", [
    ("Yes.", "yes"), ("yeah, go ahead", "yes"), ("Yes please", "yes"), ("that's right", "yes"),
    ("No", "no"), ("no thanks", "no"), ("Wait, stop!", "no"),
    ("Yes but don't send a new one", None), ("no, send a new one instead", None),
    ("cancel my card", None), ("", None), ("right card", None),
])
def test_only_a_plain_yes_or_no_skips_the_model(text, meaning):
    assert quick(text) == meaning


SAYING = "I'll cancel your card ending 1234 and send a new card. Is that right?"


@pytest.mark.parametrize("text, echo", [
    ("cancel your card ending 1234", True), ("is that right", True), ("that right", True),
    ("wait how long will it take", False), ("no", False), ("yes that's fine", False),
])
def test_recognises_its_own_voice(text, echo):
    assert is_echo(text, SAYING) is echo
