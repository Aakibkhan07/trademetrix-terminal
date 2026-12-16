"""A strategy keeps one strategy_runs row marked running.

The runtime resumes a strategy after every API restart and writes a new running row. Earlier
rows were left as running, so each deploy added one and Analytics counted 28 runs for a single
paper strategy.
"""
from __future__ import annotations

import pytest


class _Table:
    def __init__(self, calls):
        self.calls = calls
        self._op = None

    def update(self, payload):
        self._op = ("update", payload, [])
        return self

    def insert(self, payload):
        self._op = ("insert", payload, [])
        return self

    def eq(self, col, val):
        self._op[2].append((col, val))
        return self

    def execute(self):
        self.calls.append(self._op)
        return type("R", (), {"data": [{}]})()


class _Supabase:
    def __init__(self, calls):
        self.calls = calls

    def table(self, name):
        assert name == "strategy_runs"
        return _Table(self.calls)


@pytest.mark.asyncio
async def test_starting_a_run_closes_the_earlier_running_row(monkeypatch):
    import core.db as db
    from strategy_runtime.manager import StrategyRuntimeManager
    from strategy_runtime.models import StrategySpec
    from strategy_runtime.registry import RuntimeRecord

    calls: list = []

    async def _async_supabase(fn):
        return fn()

    monkeypatch.setattr(db, "get_supabase", lambda: _Supabase(calls))
    monkeypatch.setattr(db, "async_supabase", _async_supabase)

    spec = StrategySpec(strategy_id="f9f779876a34",
                        user_id="715f1673-57e9-4d7c-8bac-1de3afc2bb9c", broker="paper")
    mgr = StrategyRuntimeManager.__new__(StrategyRuntimeManager)
    await mgr._write_strategy_runs(RuntimeRecord(spec), "running")

    assert [c[0] for c in calls] == ["update", "insert"]
    upd = calls[0]
    assert upd[1]["status"] == "stopped"
    assert ("strategy_id", "f9f779876a34") in upd[2]
    assert ("status", "running") in upd[2]
    assert calls[1][1]["status"] == "running"
