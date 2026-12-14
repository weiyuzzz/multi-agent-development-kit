from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest

from madk_core.process_pilot import pilot
from madk_core.session_control import Command, Target

TARGET = Target("project", "cloud-codex-02", "R5", "one")


def cmd(action, key=None):
    return Command(TARGET, key or action, "direct", action)


def test_parallel_and_replay(progress_probes):
    other = replace(TARGET, assignment_id="other", session_id="two")
    with pilot(TARGET) as a, pilot(other) as b:
        assert a.directory != b.directory
        with pytest.raises(ValueError):
            a.request(replace(cmd("pause"), target=replace(TARGET, session_id="two")))
        with pytest.raises(ValueError):
            a.request(cmd("run"))
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(a.request, [cmd("pause")] * 8))
        assert len(set(results)) == 1
        assert results[0][0] == "paused"
        baseline = b.request(Command(other, "1", "leader", "progress"))[1]
        for key in progress_probes():
            if b.request(Command(other, key, "leader", "progress"))[1] > baseline:
                break
        assert a.request(cmd("progress")) == results[0]
        with pytest.raises(ValueError):
            a.request(cmd("resume", "pause"))
        a.request(cmd("resume"))
        for key in progress_probes():
            if a.request(cmd("progress", key))[1] > results[0][1]:
                break
        assert a.request(cmd("stop")) == a.request(cmd("stop"))
        assert a.state == "exited" and a.child.returncode == 0
    for task in (a, b):
        assert task.child.poll() is not None
        assert not Path(task.directory).exists()


def test_missing_ack(monkeypatch):
    from queue import Queue

    with pilot(TARGET) as task:
        monkeypatch.setattr(task, "_replies", Queue())
        with pytest.raises(TimeoutError):
            task.request(cmd("pause"), timeout=0.02)
        assert task.state == "unknown"
        with pytest.raises(ValueError):
            task.request(cmd("pause"))
    assert task.child.returncode is not None
    assert not Path(task.directory).exists()


def test_disconnect():
    with pilot(TARGET) as task:
        task.child.kill()
        task.child.wait()
        with pytest.raises((OSError, RuntimeError)):
            task.request(cmd("stop"))
        assert task.state == "unknown"


def test_interrupt():
    with pytest.raises(KeyboardInterrupt):
        with pilot(TARGET) as task:
            task.request(cmd("pause"))
            raise KeyboardInterrupt
    assert task.child.returncode == 3 and task.state == "unknown"
    assert not Path(task.directory).exists()


def test_exit_during_pause():
    with pilot(TARGET) as task:
        task.request(cmd("pause"))
        task.child.kill()
        task.child.wait()
        with pytest.raises(RuntimeError, match="unexpected exit"):
            task.request(cmd("resume"))
        assert task.state == "unknown"
    assert task.child.returncode != 0
    assert task.child.stdin.closed and task.child.stdout.closed
    assert not task.reader.is_alive()
    assert not Path(task.directory).exists()


@pytest.mark.parametrize("unexpected", [False, True])
def test_pipe_close_error(monkeypatch, unexpected):
    import errno
    from contextlib import nullcontext

    expected = pytest.raises(OSError, match="unrelated") if unexpected else nullcontext()
    with expected:
        with pilot(TARGET) as task:
            stream = task.child.stdin

            class ClosingPipe:
                @property
                def closed(self):
                    return stream.closed

                def close(self):
                    if not stream.closed:
                        stream.close()
                        if unexpected:
                            raise OSError(errno.EIO, "unrelated")
                        raise OSError(errno.EINVAL, "disconnected")

            task.child.kill()
            task.child.wait()
            monkeypatch.setattr(task.child, "stdin", ClosingPipe())
    assert task.state == "unknown"
    assert not task.reader.is_alive()
    assert stream.closed and task.child.stdout.closed
    assert not Path(task.directory).exists()
