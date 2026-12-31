"""Project quota publication uses a trusted adjacent registry, never the global roster."""

import json

import pytest

from madk_core.global_registry import GlobalRegistry, main
from madk_core.leader_status import _attach_quota_snapshot
from madk_core.quota_scheduling import suggest_schedule


def agent(index, account, status="enabled"):
    row = {
        "agent_id": f"w{index}",
        "github_user_id": index,
        "status": status,
        "account_id": account,
    }
    if status != "pending":
        row["credential_sha256"] = f"{index:064x}"
    return row


def members(folder, agents, suffix="json"):
    folder.mkdir(exist_ok=True)
    registry = {"schema_version": "1.0", "agents": agents}
    file = folder / f"agents.{suffix}"
    text = (
        json.dumps(registry)
        if suffix == "json"
        else pytest.importorskip("yaml").safe_dump(registry)
    )
    file.write_text(text, encoding="utf-8")
    return file


@pytest.fixture
def store(tmp_path):
    registry = GlobalRegistry(tmp_path / "global")
    for name in ("alpha", "beta", "shared", "blocked"):
        registry.register(
            "account",
            {
                "schema_version": "1.0",
                "account_id": name,
                "platform": "codex",
                "username": "example",
                "platform_account_id": "example-" + name,
                "status": "suspending" if name == "blocked" else "active",
            },
        )
    return registry


def observe(store, project, value, hour, key):
    stamp = f"2026-01-01T{hour:02d}:00:00Z"
    store.register(
        "quota",
        {
            "schema_version": "1.0",
            "account_id": "shared",
            "project_id": project,
            "session_id": "hidden",
            "observation_id": key,
            "observed_at": stamp,
            "received_at": stamp,
            "unit": "percent",
            "value": value,
            "confidence": "reported",
            "source": "private",
            "reset_at": "2099-01-01T00:00:00Z",
        },
    )


def export(store, project):
    main([str(store.root), "export-quota", str(project / "quota")])


@pytest.mark.parametrize("ext", ["json", "yaml", "yml"])
def test_project_scope_shared_alias_replay_and_conflict(store, tmp_path, capsys, ext):
    observe(store, "alpha", 80, 1, "first")
    observe(store, "beta", 7, 2, "second")
    for name, other in (("alpha", "beta"), ("beta", "alpha")):
        project = tmp_path / name
        agents = [
            agent(1, "shared"),
            agent(2, "shared"),
            agent(3, name),
            agent(4, other, "pending"),
            agent(5, other, "disabled"),
            agent(6, "blocked"),
        ]
        members(project, agents, ext)
        export(store, project)
        names = sorted([name, "shared"])
        assert json.loads(capsys.readouterr().out) == {"written": names, "unchanged": []}
        folder = project / "quota"
        assert sorted(p.stem for p in folder.iterdir()) == names
        shared = (folder / "shared.json").read_text()
        assert not any(x in shared for x in ["hidden", "private", other, "second"])
        assert json.loads(shared)["remaining_percent"] == 7
        assert json.loads((folder / f"{name}.json").read_text())["state"] == "unknown"
        export(store, project)
        assert json.loads(capsys.readouterr().out) == {"written": [], "unchanged": names}
        rows = [{"worker": a["agent_id"], "registration": a["status"]} for a in agents]
        _attach_quota_snapshot(rows, agents, folder)
        plan = suggest_schedule(rows, accounts={a["agent_id"]: a["account_id"] for a in agents})
        assert {item["worker"] for item in plan["pause"]} == {"w1", "w2"}
        assert not plan["available"] and not plan["execution_authorized"]
    observe(store, "alpha", 90, 2, "third")
    export(store, project)
    assert json.loads((folder / "shared.json").read_text())["state"] == "conflict"


@pytest.mark.parametrize("bad", ["missing", "invalid", "multiple", "duplicate", "yaml-duplicate"])
def test_ambiguous_membership_never_defaults_to_global(store, tmp_path, capsys, bad):
    project = tmp_path / "project"
    file = members(project, [agent(1, "alpha")])
    if bad == "missing":
        file.unlink()
    elif bad == "invalid":
        members(project, [agent(1, "alpha"), agent(1, "beta")])
    elif bad == "multiple":
        file.with_suffix(".yml").write_bytes(file.read_bytes())
    elif bad == "duplicate":
        file.write_text(
            file.read_text().replace('"account_id":', '"account_id":"beta","account_id":')
        )
    else:
        file.unlink()
        file.with_suffix(".yaml").write_text('schema_version: "1.0"\nagents: []\nagents: []\n')
    with pytest.raises(SystemExit) as exc:
        export(store, project)
    assert exc.value.code == 2
    log = capsys.readouterr()
    assert not log.out and "beta" not in log.err and "agents" in log.err
    assert not (project / "quota").exists()


def test_stale_file_requires_review_before_any_update(store, tmp_path, capsys):
    project = tmp_path / "project"
    members(project, [agent(1, "shared"), agent(2, "beta")])
    export(store, project)
    capsys.readouterr()
    folder = project / "quota"
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    observe(store, "alpha", 81, 1, "first")
    members(project, [agent(1, "shared"), agent(2, "beta", "disabled")])
    with pytest.raises(SystemExit):
        export(store, project)
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == before
    assert "beta" not in capsys.readouterr().err
    (folder / "beta.json").rename(tmp_path / "archive")
    export(store, project)
    assert json.loads((folder / "shared.json").read_text())["remaining_percent"] == 81
    assert not (folder / "beta.json").exists()


def test_scope_is_rechecked_before_replace(store, tmp_path, monkeypatch):
    import os

    project = tmp_path / "project"
    members(project, [agent(1, "shared")])
    original = os.fsync

    def revoke(fd):
        members(project, [])
        original(fd)

    monkeypatch.setattr(os, "fsync", revoke)
    with pytest.raises(SystemExit):
        export(store, project)
    assert not list((project / "quota").iterdir())
    export(store, project)
    assert not list((project / "quota").iterdir())


def test_existing_summary_cannot_select_last_account_id(store, tmp_path, capsys):
    project = tmp_path / "project"
    members(project, [agent(1, "alpha")])
    export(store, project)
    capsys.readouterr()
    summary = project / "quota/alpha.json"
    summary.write_text(
        summary.read_text().replace('"account_id":', '"account_id":"beta","account_id":')
    )
    before = summary.read_bytes()
    with pytest.raises(SystemExit):
        export(store, project)
    assert not capsys.readouterr().out
    assert summary.read_bytes() == before


def test_ambiguous_global_account_never_exports(store, tmp_path):
    project = tmp_path / "project"
    members(project, [agent(1, "blocked")])
    for path in (store.root / "accounts").glob("*.json"):
        if json.loads(path.read_bytes())["account_id"] == "blocked":
            path.write_text(
                path.read_text().replace('"suspending"', '"suspending","status":"active"')
            )
    with pytest.raises(SystemExit):
        export(store, project)
    assert not (project / "quota").exists()


def test_removed_membership_after_first_file_is_reported_and_can_recover(
    store, tmp_path, monkeypatch, capsys
):
    import os

    project = tmp_path / "project"
    members(project, [agent(1, "alpha"), agent(2, "shared")])
    original = os.replace

    def change(source, target):
        original(source, target)
        members(project, [agent(1, "alpha")])

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", change)
        with pytest.raises(SystemExit):
            export(store, project)
    assert not capsys.readouterr().out
    assert [f.name for f in (project / "quota").iterdir()] == ["alpha.json"]
    export(store, project)
    assert json.loads(capsys.readouterr().out) == {"unchanged": ["alpha"], "written": []}


@pytest.mark.parametrize("which", ["registry", "destination"])
def test_export_rejects_link_to_a_different_project(store, tmp_path, which):
    project = tmp_path / "project"
    foreign = tmp_path / "other"
    local = members(project, [agent(1, "alpha")])
    other = members(foreign, [agent(2, "beta")])
    try:
        if which == "registry":
            local.unlink()
            local.symlink_to(other)
        else:
            (project / "quota").symlink_to(foreign, target_is_directory=True)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("Windows symlink privilege unavailable")
        raise
    with pytest.raises(SystemExit):
        export(store, project)
    assert list(foreign.iterdir()) == [other]
    assert not (project / "quota/alpha.json").exists()


@pytest.mark.parametrize("name", ["tmp12345678.tmp", "partial.TMP"])
def test_interrupted_export_requires_review_before_publishing(store, tmp_path, capsys, name):
    project = tmp_path / "project"
    members(project, [agent(1, "alpha")])
    export(store, project)
    capsys.readouterr()
    quota = project / "quota"
    pending = quota / name
    (quota / "alpha.json").rename(pending)
    before = pending.read_bytes()
    members(project, [agent(2, "beta")])

    with pytest.raises(SystemExit) as stopped:
        export(store, project)
    assert stopped.value.code == 2
    result = capsys.readouterr()
    assert not result.out and ".tmp" in result.err and "alpha" not in result.err
    assert list(quota.iterdir()) == [pending] and pending.read_bytes() == before

    pending.rename(tmp_path / "private-copy")
    export(store, project)
    assert json.loads(capsys.readouterr().out) == {"written": ["beta"], "unchanged": []}
    assert list(quota.iterdir()) == [quota / "beta.json"]
