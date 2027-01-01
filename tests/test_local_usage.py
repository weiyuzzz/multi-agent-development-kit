import json
import os

import pytest
from test_global_registry import ACCOUNT, QUOTA, schema

from madk_core.global_registry import GlobalRegistry, main
from madk_core.quota_sync import build_quota_summaries

SESSION = "00000000-0000-4000-8000-000000000001"
META = {"type": "session_meta", "payload": {"id": SESSION}}


def count(value, minute=0):
    return {
        "type": "event_msg",
        "timestamp": f"2026-01-01T08:{minute:02}:00+08:00",
        "payload": {
            "type": "token_count",
            "info": {
                "total_token_usage": {"total_tokens": value, "cached_input_tokens": 12},
                "last_token_usage": {"total_tokens": 30},
            },
        },
    }


def write(path, *rows):
    path.write_bytes(b"".join(json.dumps(row).encode() + b"\n" for row in rows))


@pytest.fixture
def rollout(tmp_path, monkeypatch):
    home = tmp_path / "test codex"
    monkeypatch.setenv("CODEX_HOME", str(home))
    folder = home / "sessions/2026/01/01"
    folder.mkdir(parents=True)
    return folder / f"rollout-2026-01-01T08-00-00-{SESSION}.jsonl"


def args(root, path):
    return [
        str(root),
        "estimate-usage",
        "--account-id",
        ACCOUNT["account_id"],
        "--project-id",
        "demo",
        "--session-id",
        "s1",
        "--rollout",
        str(path),
    ]


def test_preview_and_record(rollout, tmp_path, capsys):
    root = tmp_path / "registry"
    registry = GlobalRegistry(root)
    other = {"type": "response_item", "payload": {"text": "private-data"}}
    write(rollout, META, other, count(80), count(110, 1), count(110, 2))
    with rollout.open("ab") as stream:
        stream.write(b'{"type":"event_msg","payload":{"type":"token_count",')
    original = rollout.read_bytes()
    main(args(root, rollout))
    out = capsys.readouterr().out
    assert "private-data" not in out and str(rollout) not in out and SESSION not in out
    preview = json.loads(out)
    assert not root.exists() and not preview["created"]
    assert preview["uncertainty"] and preview["samples"] == 3 and preview["skipped"] == 1
    row = preview["observation"]
    schema("quota-observation").validate(row)
    assert row["source"] == "local-estimate" and row["confidence"] == "estimated"
    assert row["unit"] == "tokens" and row["value"] == 110
    assert row["observed_at"] == "2026-01-01T00:01:00.000000Z"
    assert "remaining_percent" not in row and "reset_at" not in row
    registry.register("account", ACCOUNT)
    registry.register("quota", dict(QUOTA, reset_at="2026-01-02T00:00:00Z"))
    for created in (True, False):
        main([*args(root, rollout), "--record"])
        result = json.loads(capsys.readouterr().out)
        assert result["created"] is created
        assert result["observation"] == registry.read("quota")[row["observation_id"]]
    assert rollout.read_bytes() == original
    assert len(registry.read("quota")) == 2
    percent, tokens = registry.latest(ACCOUNT["account_id"])
    assert tokens["value"] == 110 and percent["value"] == QUOTA["value"]
    (summary,) = build_quota_summaries(
        registry.read("quota").values(), registry.read("account"), now="2026-01-01T10:02:00Z"
    )
    assert summary["remaining_percent"] == QUOTA["value"]


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [count(1)],
        [META],
        [META, count(True)],
        [META, count(-1)],
        [META, count(42), count(1, 1)],
        [META, count(1, 2), count(2, 1)],
        [{"type": "session_meta", "payload": {"id": "other"}}, count(1)],
    ],
)
def test_no_usable_counter_or_ambiguous(rollout, tmp_path, rows):
    write(rollout, *rows)
    with pytest.raises(SystemExit):
        main(args(tmp_path / "registry", rollout))


def test_record_requires_known_codex_account(rollout, tmp_path):
    write(rollout, META, count(1))
    registry = GlobalRegistry(tmp_path / "registry")
    for account in (None, dict(ACCOUNT, platform="other")):
        if account:
            registry.register("account", account)
        with pytest.raises(SystemExit):
            main([*args(registry.root, rollout), "--record"])
        assert not registry.read("quota")


def test_only_regular_dated_rollouts(rollout, tmp_path):
    write(rollout, META, count(1))
    for path in (tmp_path / rollout.name, rollout.with_name("unrelated.jsonl")):
        write(path, META, count(1))
        with pytest.raises(SystemExit):
            main(args(tmp_path / "registry", path))
    os.link(rollout, tmp_path / "linked")
    with pytest.raises(SystemExit):
        main(args(tmp_path / "registry", rollout))


def test_new_snapshot_and_attribution_conflict(rollout, tmp_path, capsys):
    registry = GlobalRegistry(tmp_path / "registry")
    registry.register("account", ACCOUNT)
    command = [*args(registry.root, rollout), "--record"]
    write(rollout, META, count(30))
    main(command)
    capsys.readouterr()
    with pytest.raises(SystemExit):
        main([*command, "--session-id", "other"])
    write(rollout, META, count(30), count(50, 1))
    main(command)
    assert len(registry.read("quota")) == 2
    assert registry.latest(ACCOUNT["account_id"])[0]["value"] == 50


def test_large_line_and_read_only_boundary(rollout, capsys):
    write(rollout, META, {"text": "x" * (1024 * 1024)}, count(70))
    root = rollout.parent / "registry"
    main(args(root, rollout))
    result = json.loads(capsys.readouterr().out)
    assert result["skipped"] == 1 and result["observation"]["value"] == 70
    with pytest.raises(SystemExit):
        main([*args(root, rollout), "--record"])
    assert not root.exists()


def test_estimate_skips_inexact_source_time(rollout, tmp_path, capsys):
    write(rollout, META, count(80), dict(count(90), timestamp="2026-01-01T00:00:00.0000001Z"))
    main(args(tmp_path / "registry", rollout))
    output = json.loads(capsys.readouterr().out)
    assert output["skipped"] == 1 and output["samples"] == 1
    assert output["observation"]["value"] == 80
