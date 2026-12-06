"""Unit tests for common_utils.save_daily_copy (dated history copies, added 2026-12-06)."""
from common_utils import save_daily_copy


def test_first_copy_is_named_by_day(tmp_path):
    src = tmp_path / "market_data.json"
    src.write_text('{"a": 1}')
    dest = save_daily_copy(src, tmp_path / "hist", day="2026-12-07")
    assert dest.name == "market_data_2026-12-07.json"
    assert dest.read_text() == '{"a": 1}'


def test_identical_content_is_not_saved_twice(tmp_path):
    src = tmp_path / "scan_test_group.json"
    src.write_text("x")
    first = save_daily_copy(src, tmp_path / "hist", day="2026-12-07")
    again = save_daily_copy(src, tmp_path / "hist", day="2026-12-07")
    assert again == first
    assert len(list((tmp_path / "hist").iterdir())) == 1


def test_second_run_same_day_never_overwrites(tmp_path):
    src = tmp_path / "fundamental_data.json"
    hist = tmp_path / "hist"
    src.write_text("run 1")
    first = save_daily_copy(src, hist, day="2026-12-07")
    src.write_text("run 2")
    second = save_daily_copy(src, hist, day="2026-12-07")
    src.write_text("run 3")
    third = save_daily_copy(src, hist, day="2026-12-07")
    assert first.read_text() == "run 1"                       # untouched
    assert second.name.startswith("fundamental_data_2026-12-07_") and second.read_text() == "run 2"
    assert third.read_text() == "run 3" and len({first, second, third}) == 3


def test_problems_never_stop_the_caller(tmp_path):
    assert save_daily_copy(tmp_path / "missing.json", tmp_path / "hist") is None
    src = tmp_path / "market_data.json"
    src.write_text("x")
    blocker = tmp_path / "not_a_folder"
    blocker.write_text("file in the way")
    assert save_daily_copy(src, blocker) is None             # mkdir fails -> warning, no raise
