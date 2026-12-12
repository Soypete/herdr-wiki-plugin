"""Plan registry unit tests: serial ids, bindings, resolution, expiry.

CLI-level plan tests live in tests/test_plans.py.
"""

import threading
from datetime import datetime, timedelta, timezone

import pytest

from haikei_wiki.plan_registry import PlanError, PlanRegistry

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)


def _reg(tmp_path) -> PlanRegistry:
    wiki = tmp_path / "wiki"
    wiki.mkdir(exist_ok=True)
    return PlanRegistry(wiki)


# --- ids --------------------------------------------------------------------


def test_serial_ids_are_sequential_and_zero_padded(tmp_path):
    reg = _reg(tmp_path)
    a, _ = reg.start("first", session="s1", now=NOW)
    b, _ = reg.start("second", session="s2", now=NOW)
    assert (a.plan_id, b.plan_id) == ("P-0001", "P-0002")


def test_concurrent_starts_never_share_an_id(tmp_path):
    reg = _reg(tmp_path)
    ids, errors = [], []

    def go(i):
        try:
            ids.append(reg.start(f"p{i}", session=f"s{i}", now=NOW)[0].plan_id)
        except Exception as e:  # pragma: no cover - surfaced by the assert
            errors.append(e)

    threads = [threading.Thread(target=go, args=(i,)) for i in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert len(set(ids)) == 12


# --- binding and resolution -------------------------------------------------


def test_start_binds_the_session_and_resolution_finds_it(tmp_path):
    reg = _reg(tmp_path)
    p, _ = reg.start("ship v2", session="v2", now=NOW)
    r = reg.resolve(env={"HERDR_SESSION": "v2"}, now=NOW)
    assert (r.plan_id, r.source, r.warning) == (p.plan_id, "session", None)


def test_precedence_flag_over_env_over_binding(tmp_path):
    reg = _reg(tmp_path)
    bound, _ = reg.start("bound", session="s", now=NOW)
    via_env, _ = reg.start("env", session="other", now=NOW)
    flag, _ = reg.start("flag", session="third", now=NOW)
    env = {"HERDR_SESSION": "s", "WIKI_PLAN": via_env.plan_id}
    assert reg.resolve(explicit=flag.plan_id, env=env, now=NOW).plan_id == flag.plan_id
    assert reg.resolve(env=env, now=NOW).plan_id == via_env.plan_id
    assert reg.resolve(env={"HERDR_SESSION": "s"}, now=NOW).plan_id == bound.plan_id
    assert reg.resolve(no_plan=True, env=env, now=NOW).plan_id is None


def test_unknown_explicit_or_env_id_is_a_hard_error(tmp_path):
    reg = _reg(tmp_path)
    with pytest.raises(PlanError, match="P-0099"):
        reg.resolve(explicit="P-0099", env={}, now=NOW)
    with pytest.raises(PlanError, match="P-0042"):
        reg.resolve(env={"WIKI_PLAN": "P-0042"}, now=NOW)


def test_second_active_plan_in_a_session_is_refused(tmp_path):
    reg = _reg(tmp_path)
    reg.start("one", session="s", now=NOW)
    with pytest.raises(PlanError, match="--replace"):
        reg.start("two", session="s", now=NOW)


def test_replace_supersedes_the_old_plan(tmp_path):
    reg = _reg(tmp_path)
    old, _ = reg.start("one", session="s", now=NOW)
    new, replaced = reg.start("two", session="s", replace=True, now=NOW)
    assert replaced == old.plan_id
    old_rec = reg.get(old.plan_id)
    assert old_rec.status == "archived"
    assert old_rec.superseded_by == new.plan_id
    assert reg.resolve(env={"HERDR_SESSION": "s"}, now=NOW).plan_id == new.plan_id


def test_stale_binding_after_completion_warns_and_does_not_link(tmp_path):
    """A reused session name must not attach captures to a finished plan."""
    reg = _reg(tmp_path)
    p, _ = reg.start("done soon", session="upgrades", now=NOW)
    reg.bind("upgrades", p.plan_id, now=NOW)  # keep a binding around
    reg._set_status_only(p.plan_id, "completed")  # simulate a stale binding
    r = reg.resolve(env={"HERDR_SESSION": "upgrades"}, now=NOW)
    assert r.plan_id is None
    assert p.plan_id in r.warning and "completed" in r.warning


def test_complete_clears_binding_so_the_name_can_be_reused(tmp_path):
    reg = _reg(tmp_path)
    p, _ = reg.start("a", session="upgrades", now=NOW)
    reg.set_status(p.plan_id, "completed")
    assert reg.binding("upgrades") is None
    q, _ = reg.start("b", session="upgrades", now=NOW)  # no --replace needed
    assert reg.resolve(env={"HERDR_SESSION": "upgrades"}, now=NOW).plan_id == q.plan_id


def test_default_session_and_unbound_session_hint(tmp_path):
    reg = _reg(tmp_path)
    r = reg.resolve(env={"HERDR_SESSION": "default"}, now=NOW)
    assert r.plan_id is None and "session per initiative" in r.warning
    r = reg.resolve(env={}, now=NOW)  # outside herdr: silent
    assert r.plan_id is None and r.warning is None


def test_bind_requires_an_active_plan(tmp_path):
    reg = _reg(tmp_path)
    p, _ = reg.start("a", session="s", now=NOW)
    reg.set_status(p.plan_id, "completed")
    with pytest.raises(PlanError, match="completed"):
        reg.bind("t", p.plan_id, now=NOW)


# --- expiry -----------------------------------------------------------------


def test_ttl_expiry_is_lazy_in_resolution_and_persisted_by_sweep(tmp_path):
    reg = _reg(tmp_path)
    p, _ = reg.start("short", session="s", ttl="1d", now=NOW)
    later = NOW + timedelta(days=2)
    r = reg.resolve(env={"HERDR_SESSION": "s"}, now=later)
    assert r.plan_id is None and "expired" in r.warning and "extend" in r.warning
    assert reg.get(p.plan_id).status == "active"  # resolve never writes
    assert reg.expire_overdue(now=later) == [p.plan_id]
    assert reg.get(p.plan_id).status == "expired"
    assert reg.expire_overdue(now=later) == []  # idempotent


def test_extend_reactivates_an_expired_plan(tmp_path):
    reg = _reg(tmp_path)
    p, _ = reg.start("short", session="s", ttl="1d", now=NOW)
    later = NOW + timedelta(days=2)
    reg.expire_overdue(now=later)
    reg.extend(p.plan_id, "3d", now=later)
    rec = reg.get(p.plan_id)
    assert rec.status == "active"
    assert datetime.fromisoformat(rec.expires_at) == later + timedelta(days=3)
    assert reg.resolve(env={"HERDR_SESSION": "s"}, now=later).plan_id == p.plan_id
