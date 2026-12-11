import pytest

from tilab.cli import _parse_seeds, main


def test_parse_seeds() -> None:
    assert _parse_seeds("1-3,7") == [1, 2, 3, 7]
    assert _parse_seeds("4") == [4]


def test_evaluate_prints_markdown(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["evaluate", "--seeds", "1", "--duration", "600", "--messy"]) == 0
    out = capsys.readouterr().out
    assert "| seed 1 |" in out
    assert "position_jump" in out
