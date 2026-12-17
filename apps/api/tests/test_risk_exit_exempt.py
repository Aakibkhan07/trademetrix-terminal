"""Exit orders are not held back by limits that cap new risk."""
from unittest.mock import AsyncMock, patch

import pytest

from execution.models import ExecutionRequest
from risk import manager as risk_manager_mod
from risk.helpers import reduces_position
from risk.manager import RiskManager
from risk.models import RiskConfig, RiskDecision, RiskRuleResult, RiskRuleType
from risk.rules import RiskRule


class _Reject(RiskRule):
    def __init__(self, rule_type):
        self.rule_type = rule_type

    async def evaluate(self, req, config):
        return RiskRuleResult(rule=self.rule_type, decision=RiskDecision.REJECTED, reason="limit hit")


def _req(side="SELL", qty=1000):
    return ExecutionRequest(user_id="u1", broker="paper", symbol="BSE:SENSEX26D1783600CE",
                            exchange="BFO", side=side, quantity=qty, is_paper=True)


def test_reduces_position():
    assert reduces_position("SELL", 1000, 1000)
    assert reduces_position("SELL", 500, 1000)
    assert not reduces_position("SELL", 1500, 1000)  # would flip to short
    assert not reduces_position("SELL", 100, 0)
    assert reduces_position("BUY", 50, -50)
    assert not reduces_position("BUY", 50, 100)


async def _evaluate(rules, open_qty, req):
    rm = RiskManager()
    with patch.object(risk_manager_mod, "RISK_RULES", rules), \
         patch.object(rm, "_load_config", AsyncMock(return_value=RiskConfig(user_id="u1"))), \
         patch.object(rm, "_publish_decision", AsyncMock()), \
         patch.object(rm, "_update_config_from_result", AsyncMock()), \
         patch("risk.helpers.open_quantity", AsyncMock(return_value=open_qty)):
        return await rm.evaluate(req)


@pytest.mark.asyncio
async def test_stop_loss_exit_passes_daily_loss_limit():
    res = await _evaluate([_Reject(RiskRuleType.DAILY_LOSS_LIMIT)], 1000, _req("SELL", 1000))
    assert res.decision == RiskDecision.APPROVED


@pytest.mark.asyncio
async def test_new_entry_still_blocked_by_daily_loss_limit():
    res = await _evaluate([_Reject(RiskRuleType.DAILY_LOSS_LIMIT)], 0, _req("BUY", 1000))
    assert res.decision == RiskDecision.REJECTED


@pytest.mark.asyncio
async def test_exit_still_blocked_when_market_closed():
    res = await _evaluate([_Reject(RiskRuleType.MARKET_CLOSED)], 1000, _req("SELL", 1000))
    assert res.decision == RiskDecision.REJECTED


@pytest.mark.asyncio
async def test_oversized_sell_is_not_an_exit():
    res = await _evaluate([_Reject(RiskRuleType.MAX_QUANTITY)], 1000, _req("SELL", 2000))
    assert res.decision == RiskDecision.REJECTED
