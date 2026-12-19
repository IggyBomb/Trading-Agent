"""pipeline/auto_update.py (data kept fresh on a Mac) and the lock in run_pipeline.sh."""
import json
import os
import plistlib
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import repo_paths  # noqa: F401,E402

import auto_update as au  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
utc = lambda *a: datetime(*a, tzinfo=timezone.utc)  # noqa: E731


@pytest.mark.parametrize("now, expected", [
    (utc(2026, 12, 21, 15, 59), utc(2026, 12, 18, 21, 30)),   # Monday before 16:00 -> Friday's US close
    (utc(2026, 12, 21, 16, 0), utc(2026, 12, 21, 16, 0)),     # Monday 16:00
    (utc(2026, 12, 21, 23, 0), utc(2026, 12, 21, 21, 30)),    # Monday night
    (utc(2026, 12, 20, 12, 0), utc(2026, 12, 18, 21, 30)),    # Sunday
    (utc(2026, 10, 28, 20, 40), utc(2026, 10, 28, 20, 30)),   # clocks changed in Europe, not yet in the US
])
def test_last_checkpoint(now, expected):
    assert au.last_checkpoint(now) == expected


@pytest.fixture
def mac(monkeypatch, tmp_path):
    """A fake Mac: files in tmp_path, the pipeline replaced by m.pipeline (a function)."""
    m = SimpleNamespace(runs=0, notes=[], code=0, writes=True, internet=True)
    files = [tmp_path / n for n in ("a.json", "b.json")]

    def age(ts):
        for f in files:
            f.write_text("{}")
            os.utime(f, (ts.timestamp(),) * 2)

    def run(cmd, **_):
        assert cmd == ["bash", "run_pipeline.sh"]
        m.runs += 1
        if m.writes:
            age(m.now)
        return SimpleNamespace(returncode=m.code)

    monkeypatch.setattr(au, "FILES", files)
    monkeypatch.setattr(au, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(au, "online", lambda: m.internet)
    monkeypatch.setattr(au, "notify", m.notes.append)
    monkeypatch.setattr(au.subprocess, "run", run)
    m.age, m.now, m.files = age, utc(2026, 12, 21, 16, 20), files
    return m


def test_fresh_data_does_nothing(mac):
    mac.age(utc(2026, 12, 21, 16, 10))
    assert au.check_and_run(mac.now) == 0 and mac.runs == 0


def test_old_data_runs_once(mac):
    mac.age(utc(2026, 12, 19, 14, 0))
    assert au.check_and_run(mac.now) == 0 and au.check_and_run(mac.now) == 0
    assert mac.runs == 1 and "updated" in mac.notes[0]


def test_one_old_file_is_enough(mac):
    mac.age(utc(2026, 12, 21, 16, 10))
    os.utime(mac.files[1], (utc(2026, 12, 19, 14, 0).timestamp(),) * 2)
    au.check_and_run(mac.now)
    assert mac.runs == 1


def test_missing_file_runs(mac):
    au.check_and_run(mac.now)
    assert mac.runs == 1


def test_broken_run_stops_after_three_tries_then_restarts_at_next_checkpoint(mac):
    mac.age(utc(2026, 12, 19, 14, 0))
    mac.writes = False
    for _ in range(6):
        au.check_and_run(mac.now)
    assert mac.runs == au.MAX_TRIES
    au.check_and_run(utc(2026, 12, 21, 21, 45))
    assert mac.runs == au.MAX_TRIES + 1


def test_no_internet_or_already_running_is_not_a_failed_try(mac):
    mac.age(utc(2026, 12, 19, 14, 0))
    mac.internet = False
    au.check_and_run(mac.now)
    assert mac.runs == 0
    mac.internet, mac.code, mac.writes = True, 3, False
    au.check_and_run(mac.now)
    assert not au.STATE.exists() and not mac.notes


def test_run_now_ignores_freshness_once(mac):
    mac.age(utc(2026, 12, 21, 16, 10))
    au.STATE.write_text(json.dumps({"run_now": True}))
    real_now = datetime.now(timezone.utc)          # files are written a moment after `now`, clock ticks included
    mac.now = real_now.replace(microsecond=0)
    au.check_and_run(real_now)
    au.check_and_run(mac.now)
    assert mac.runs == 1 and "updated" in mac.notes[0]


def test_plist_is_valid_and_uses_this_python_first():
    d = plistlib.loads(plistlib.dumps(au.plist()))
    assert d["ProgramArguments"][0] == sys.executable
    assert d["EnvironmentVariables"]["PATH"].startswith(str(Path(sys.executable).parent))
    assert d["StartInterval"] == 1800 and d["RunAtLoad"] is True


@pytest.mark.skipif(not shutil.which("bash") or sys.platform == "win32", reason="needs a Unix bash")
def test_second_pipeline_stops_and_dead_lock_is_ignored(tmp_path):
    shutil.copy(ROOT / "run_pipeline.sh", tmp_path)
    (tmp_path / "data").mkdir()
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "python3"      # every step "works"; sleep is replaced by a short one
    fake.write_text("#!/bin/sh\nexit 0\n")
    (tmp_path / "bin" / "sleep").write_text("#!/bin/sh\n/bin/sleep 0.5\n")
    for f in (tmp_path / "bin").iterdir():
        f.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}"}
    lock = tmp_path / "data" / ".pipeline.lock"
    first = subprocess.Popen(["bash", "run_pipeline.sh"], cwd=tmp_path, env=env, stdout=subprocess.DEVNULL)
    for _ in range(50):
        if (lock / "pid").exists():
            break
        time.sleep(0.02)
    second = subprocess.run(["bash", "run_pipeline.sh"], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert second.returncode == 3 and "already running" in second.stdout and lock.exists()
    assert first.wait(20) == 0 and not lock.exists()
    lock.mkdir()
    (lock / "pid").write_text("999999")     # left behind by a crash
    assert subprocess.run(["bash", "run_pipeline.sh"], cwd=tmp_path, env=env, stdout=subprocess.DEVNULL).returncode == 0
    assert not lock.exists()
