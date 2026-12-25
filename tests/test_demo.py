from oncecall.__main__ import main


def test_demo_kills_the_gateway_and_ends_with_one_card(capsys):
    main(["demo", "--crash", "gateway.after_bank#2"])
    out = capsys.readouterr().out
    assert "gateway was killed" in out
    assert "New cards in the bank's ledger: 1" in out
    assert "Cancelled cards in the bank's ledger: 1" in out
