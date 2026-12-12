import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture(autouse=True)
def _isolate_plugin_state(tmp_path, monkeypatch):
    """Tests never touch the real machine-wide plugin state dir.

    daemon.run_once()/organizer.organize() default their lock to
    state_dir()/organize.lock. Without this fixture, parallel pytest runs
    (several workers on one machine) contend on the machine-wide lock:
    test_daemon_skips_cleanly_when_lock_held failed about 1 run in 2 with
    3 parallel runs, and a test run could collide with a real organize
    job. Point the state dir at the test's tmp_path; a test that sets
    HERDR_PLUGIN_STATE_DIR itself still overrides this afterwards.
    """
    monkeypatch.setenv("HERDR_PLUGIN_STATE_DIR", str(tmp_path / "plugin-state"))
