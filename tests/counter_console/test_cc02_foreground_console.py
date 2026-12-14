import os
import subprocess
import sys
from contextlib import contextmanager
from io import StringIO
from pathlib import Path
from queue import Queue

import pytest

from madk_core.counter_console import __main__ as console


def test_redirected():
    result = subprocess.run(
        [sys.executable, "-m", "madk_core.counter_console", "demo", "--fail-first-sync"],
        input="X direct run secret\nA direct pause 1\nA direct retry 1\nA direct pause 1\n"
              "A leader resume 1\nA leader resume 2\nB leader stop 1\nA direct stop 3\n",
        capture_output=True, encoding="utf-8", timeout=25, check=True,
        env=dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[2] / "src")),
    )
    text = result.stdout
    assert "输入无效" in text and "secret" not in text and "拒绝" in text
    assert "failed 1" in text and "仅同步" in text and "synced 2" in text
    assert text.count("进程回执 confirmed paused") == 1
    assert "历史回执 confirmed paused" in text
    assert text.count("confirmed exited") == 2 and "EOF" in text


@pytest.fixture
def counters(monkeypatch):
    original = console.supervised
    seen = []

    @contextmanager
    def observe(target):
        with original(target) as session:
            seen.append(session.counter)
            yield session

    monkeypatch.setattr(console, "supervised", observe)
    yield seen
    assert len(seen) == 2 and seen[0].directory != seen[1].directory
    for counter in seen:
        assert counter.child.poll() is not None and not counter.reader.is_alive()
        assert not Path(counter.directory).exists()


def test_isolation(counters, progress_probes):
    def lines():
        yield "A direct pause 1"
        yield "B leader progress 1"
        a, b = counters
        before = a.count, b.count
        for key in progress_probes():
            yield f"B direct progress {key}"
            if b.count > before[1]:
                break
        yield "A leader progress 2"
        assert a.count == before[0] and b.count > before[1]
        yield "exit"
        raise AssertionError

    assert console.run(lines()) == 0


def test_interrupt(counters):
    def lines():
        yield "B leader pause 1"
        raise KeyboardInterrupt

    assert console.run(lines()) == 130


def test_timeout(counters, capsys):
    def lines():
        counters[0]._replies = Queue()
        yield from StringIO("A direct pause 1\nA direct pause 1\nA leader stop 2\n")

    assert console.run(lines()) == 0
    text = capsys.readouterr().out
    assert text.count("unknown unknown") == 2 and "拒绝" in text
    assert "confirmed" not in text
