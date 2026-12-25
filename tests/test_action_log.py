import pytest

from oncecall.gateway.log import ActionLog, KeyConflict, LogInUse


@pytest.fixture
def log(tmp_path):
    with ActionLog(tmp_path / "log.db") as log:
        yield log


def test_unused_key_has_no_entry(log):
    assert log.get("k1") is None


def test_start_is_saved_before_any_result(log):
    log.start("k1", "cancel_card", {"card_id": "card-1"})
    assert (log.get("k1").state, log.get("k1").result) == ("started", None)


def test_finish_saves_the_result(log):
    log.start("k1", "cancel_card", {"card_id": "card-1"})
    log.finish("k1", "done", {"last4": "1234"})
    assert (log.get("k1").state, log.get("k1").result) == ("done", {"last4": "1234"})


def test_a_finished_entry_never_changes(log):
    log.start("k1", "cancel_card", {"card_id": "card-1"})
    log.finish("k1", "done", {"last4": "1234"})
    with pytest.raises(ValueError, match="already done"):
        log.finish("k1", "unknown", None)


def test_unknown_can_still_be_settled(log):
    log.start("k1", "cancel_card", {"card_id": "card-1"})
    log.finish("k1", "unknown", None)
    log.finish("k1", "done", {"last4": "1234"})
    assert log.get("k1").state == "done"


@pytest.mark.parametrize("tool, args", [
    ("issue_replacement", {"card_id": "card-1"}),
    ("cancel_card", {"card_id": "card-2"}),
])
def test_same_key_with_different_details_is_a_conflict(log, tool, args):
    log.start("k1", "cancel_card", {"card_id": "card-1"})
    with pytest.raises(KeyConflict):
        log.start("k1", tool, args)


def test_only_one_gateway_can_hold_a_log(log, tmp_path):
    with pytest.raises(LogInUse):
        ActionLog(tmp_path / "log.db")


def test_closing_releases_the_log_and_keeps_entries(tmp_path):
    with ActionLog(tmp_path / "log.db") as first:
        first.start("k1", "cancel_card", {"card_id": "card-1"})
    with ActionLog(tmp_path / "log.db") as second:
        assert second.get("k1").state == "started"
