"""Supervised local commands. Only Leader notification is simulated."""

from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from subprocess import TimeoutExpired
from threading import Lock

from madk_core.process_pilot import pilot
from madk_core.session_control import Command, Receipt, Simulator, Target


@dataclass(frozen=True)
class Observation:
    receipt: Receipt
    state: str
    count: int | None

    def public(self):
        r = self.receipt
        return dict(channel=r.command.channel, action=r.command.action, worker=r.worker,
                    state=self.state, count=self.count, leader=r.leader, attempts=r.attempts)


class Session:
    def __init__(self, counter):
        self.counter = counter
        self.leader = Simulator()
        self._records = {}
        self._lock = Lock()

    def _lookup(self, cmd):
        if not isinstance(cmd, Command) or cmd.target != self.counter.target or cmd.message:
            raise ValueError("invalid target or payload")
        old = self._records.get(cmd.command_id)
        if old and old.receipt.command != cmd:
            raise ValueError("command conflict")
        return old

    def _save(self, observation):
        self._records[observation.receipt.command.command_id] = observation
        return observation

    def _sync(self, obs):
        r = obs.receipt
        if r.leader not in ("pending", "failed"):
            return obs
        result = self.leader.notify(r.command)
        return self._save(replace(obs, receipt=replace(r, leader=result, attempts=r.attempts + 1)))

    def retry_sync(self, cmd: Command):
        with self._lock:
            old = self._lookup(cmd)
            if not old:
                raise ValueError("not issued")
            return self._sync(old)

    def issue(self, cmd: Command, *, timeout=3):
        with self._lock:
            old = self._lookup(cmd)
            if old:
                return old
            state = self.counter.state
            if state not in ("running", "paused"):
                raise ValueError("inactive")
            if cmd.action not in ("progress", "stop", "pause" if state == "running" else "resume"):
                raise ValueError("invalid action")
            r = Receipt(cmd, datetime.now(UTC).isoformat(), "sent",
                        "known" if cmd.channel == "leader" else "pending")
            self._save(Observation(r, "requested", None))
            try:
                state, count = self.counter.request(cmd, timeout=timeout)
            except BaseException as exc:
                obs = self._save(Observation(replace(r, worker="unknown"), "unknown", None))
                if not isinstance(exc, (OSError, RuntimeError, ValueError, TimeoutExpired)):
                    raise
            else:
                obs = self._save(Observation(replace(r, worker="confirmed"), state, count))
            return self._sync(obs)


@contextmanager
def supervised(target: Target):
    with pilot(target) as counter:
        yield Session(counter)
