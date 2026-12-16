import asyncio
from typing import Generator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from application.services.squareoff_service import SquareoffService


@pytest.fixture
def svc() -> SquareoffService:
    return SquareoffService()


@pytest.fixture
def mock_async_safe_single() -> Generator[AsyncMock, None, None]:
    with patch("application.services.squareoff_service.async_safe_single", new_callable=AsyncMock) as m:
        yield m


@pytest.fixture
def mock_async_safe_execute() -> Generator[AsyncMock, None, None]:
    with patch("application.services.squareoff_service.async_safe_execute", new_callable=AsyncMock) as m:
        yield m


@pytest.fixture
def mock_supabase() -> Generator[MagicMock, None, None]:
    with patch("application.services.squareoff_service.get_supabase") as m:
        yield m


class TestGetConfig:
    @pytest.mark.asyncio
    async def test_returns_config(self, svc, mock_supabase, mock_async_safe_single) -> None:
        mock_async_safe_single.return_value = {
            "enabled": True,
            "squareoff_time": "15:00",
            "days": [0, 1, 2, 3, 4],
        }
        result = await svc.get_config("u1")
        assert result == {"enabled": True, "time": "15:00", "days": [0, 1, 2, 3, 4]}

    @pytest.mark.asyncio
    async def test_returns_defaults_when_not_found(self, svc, mock_supabase, mock_async_safe_single) -> None:
        mock_async_safe_single.return_value = None
        result = await svc.get_config("u1")
        assert result == {"enabled": False, "time": "15:20", "days": [0, 1, 2, 3, 4]}


class TestSetConfig:
    @pytest.mark.asyncio
    async def test_inserts_new_config(self, svc, mock_supabase, mock_async_safe_single, mock_async_safe_execute) -> None:
        mock_async_safe_single.return_value = None
        result = await svc.set_config("u1", True, "15:00", [0, 1, 2, 3, 4])
        assert result == {"message": "Squareoff config updated"}
        mock_async_safe_execute.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_updates_existing_config(self, svc, mock_supabase, mock_async_safe_single, mock_async_safe_execute) -> None:
        mock_async_safe_single.return_value = {"id": 1}
        result = await svc.set_config("u1", False, "14:00", [0, 1])
        assert result == {"message": "Squareoff config updated"}
        mock_async_safe_execute.assert_awaited_once()


class TestRunSquareoff:
    @pytest.mark.asyncio
    async def test_no_active_broker_returns_early(self, svc, mock_supabase, mock_async_safe_single, mock_async_safe_execute) -> None:
        mock_async_safe_single.return_value = None
        result = await svc.run_squareoff("u1")
        assert result == {"message": "No active broker", "squareoff_count": 0}

    @pytest.mark.asyncio
    async def test_no_intraday_positions_returns_early(self, svc, mock_supabase, mock_async_safe_single) -> None:
        mock_async_safe_single.return_value = {"broker": "fyers"}

        with patch("application.services.squareoff_service.ExecutionEngine") as mock_engine_cls:
            mock_engine = MagicMock()
            mock_engine.start = AsyncMock()
            mock_engine.get_positions = AsyncMock(return_value=[])
            mock_engine.stop = AsyncMock()
            mock_engine_cls.return_value = mock_engine

            result = await svc.run_squareoff("u1")

        assert result == {"message": "No intraday positions to square off", "squareoff_count": 0}
        mock_engine.start.assert_awaited_once()
        mock_engine.get_positions.assert_awaited_once()
        mock_engine.stop.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_runs_with_intraday_positions(self, svc, mock_supabase, mock_async_safe_single) -> None:
        mock_async_safe_single.return_value = {"broker": "fyers"}

        pos = MagicMock()
        pos.product = "INTRADAY"
        pos.quantity = 10
        pos.symbol = "NIFTY"
        pos.exchange = "NSE"
        pos.instrument_type = "FUT"
        pos.strike_price = 0
        pos.expiry_date = None
        pos.option_type = None

        with (
            patch("application.services.squareoff_service.ExecutionEngine") as mock_engine_cls,
            patch("application.services.squareoff_service.execute_order", new_callable=AsyncMock) as mock_exec,
        ):
            mock_engine = MagicMock()
            mock_engine.start = AsyncMock()
            mock_engine.get_positions = AsyncMock(return_value=[pos])
            mock_engine.stop = AsyncMock()
            mock_engine_cls.return_value = mock_engine
            mock_exec.return_value = MagicMock(model_dump=lambda: {"status": "filled"})

            result = await svc.run_squareoff("u1")

        assert result["squareoff_count"] == 1
        assert "Squareoff executed" in result["message"]
        mock_engine.start.assert_awaited_once()
        mock_engine.get_positions.assert_awaited_once()
        mock_engine.stop.assert_awaited_once()
        mock_exec.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_sells_short_positions(self, svc, mock_supabase, mock_async_safe_single) -> None:
        mock_async_safe_single.return_value = {"broker": "fyers"}

        pos = MagicMock()
        pos.product = "MIS"
        pos.quantity = -5
        pos.symbol = "BANKNIFTY"
        pos.exchange = "NSE"
        pos.instrument_type = "FUT"
        pos.strike_price = 0
        pos.expiry_date = None
        pos.option_type = None

        with (
            patch("application.services.squareoff_service.ExecutionEngine") as mock_engine_cls,
            patch("application.services.squareoff_service.execute_order", new_callable=AsyncMock) as mock_exec,
        ):
            mock_engine = MagicMock()
            mock_engine.start = AsyncMock()
            mock_engine.get_positions = AsyncMock(return_value=[pos])
            mock_engine.stop = AsyncMock()
            mock_engine_cls.return_value = mock_engine
            mock_exec.return_value = MagicMock(model_dump=lambda: {"status": "filled"})

            result = await svc.run_squareoff("u1")

        assert result["squareoff_count"] == 1
        mock_exec.assert_awaited_once()


class TestRunSquareoffForUser:
    """The scheduled square-off works on the paper book only and never reaches a real broker."""

    @staticmethod
    def _pos(symbol: str, qty: int, product: str = "INTRADAY", is_open: bool = True) -> MagicMock:
        pos = MagicMock()
        pos.symbol = symbol
        pos.quantity = qty
        pos.product = product
        pos.is_open = is_open
        return pos

    @pytest.fixture(autouse=True)
    def _no_grace(self) -> Generator[None, None, None]:
        with patch("application.services.squareoff_service.AUTO_SQUAREOFF_GRACE_SECONDS", 0):
            yield

    def _run(self, svc, positions):
        pm = MagicMock()
        pm.get_positions.return_value = positions
        by_symbol = {p.symbol: p for p in positions}
        pm.get_position.side_effect = lambda uid, broker, sym: by_symbol.get(sym)
        user = MagicMock()
        user.id = "u1"
        return pm, user

    @pytest.mark.asyncio
    async def test_no_open_paper_positions_sends_nothing(self, svc) -> None:
        pm, user = self._run(svc, [])
        with (
            patch("execution_engine.position_manager", pm),
            patch("application.services.squareoff_service.ExecutionEngine") as engine_cls,
            patch("application.services.squareoff_service.execute_order", new_callable=AsyncMock) as mock_exec,
        ):
            await svc.run_squareoff_for_user(user)
        pm.get_positions.assert_called_with("u1", broker="paper")
        engine_cls.assert_not_called()
        mock_exec.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_closes_paper_positions_with_paper_orders(self, svc) -> None:
        long_opt = self._pos("BSE:SENSEX2612484800PE", 400)
        short_fut = self._pos("NSE:NIFTY26DECFUT", -75)
        carry = self._pos("NSE:RELIANCE-EQ", 10, product="CNC")
        closed = self._pos("NSE:SBIN-EQ", 0, is_open=False)
        pm, user = self._run(svc, [long_opt, short_fut, carry, closed])
        with (
            patch("execution_engine.position_manager", pm),
            patch("application.services.squareoff_service.ExecutionEngine") as engine_cls,
            patch("application.services.squareoff_service.execute_order", new_callable=AsyncMock) as mock_exec,
            patch("application.services.squareoff_service.notify_open_carry_positions", new_callable=AsyncMock) as notify,
        ):
            mock_exec.return_value = MagicMock(status="filled", message="")
            await svc.run_squareoff_for_user(user)

        engine_cls.assert_not_called()
        notify.assert_awaited_once()
        assert [p.symbol for p in notify.await_args.args[1]] == ["NSE:RELIANCE-EQ"]
        assert mock_exec.await_count == 2
        orders = [c.args[1] for c in mock_exec.await_args_list]
        assert all(o.is_paper for o in orders)
        first, second = orders
        assert first.symbol == "BSE:SENSEX2612484800PE"
        assert first.exchange.value == "BSE"
        assert first.side.value == "SELL" and first.quantity == 400
        assert first.instrument_type.value == "OPT" and first.option_type.value == "PE"
        assert second.side.value == "BUY" and second.quantity == 75
        assert second.exchange.value == "NSE"

    @pytest.mark.asyncio
    async def test_skips_position_a_strategy_already_closed(self, svc) -> None:
        pos = self._pos("NSE:NIFTY2612326000CE", 75)
        pm, user = self._run(svc, [pos])
        pm.get_position.side_effect = lambda uid, broker, sym: self._pos(sym, 0, is_open=False)
        with (
            patch("execution_engine.position_manager", pm),
            patch("application.services.squareoff_service.execute_order", new_callable=AsyncMock) as mock_exec,
        ):
            await svc.run_squareoff_for_user(user)
        mock_exec.assert_not_awaited()


class TestScheduler:
    @staticmethod
    def _consume_task(coro):
        coro.close()
        return MagicMock()

    @pytest.mark.asyncio
    async def test_start_scheduler_creates_task(self, svc) -> None:
        assert svc._task is None
        with patch("asyncio.create_task", side_effect=self._consume_task) as mock_create:
            svc.start_scheduler()
        mock_create.assert_called_once()

    @pytest.mark.asyncio
    async def test_start_scheduler_idempotent(self, svc) -> None:
        with patch("asyncio.create_task", side_effect=self._consume_task) as mock_create:
            svc.start_scheduler()
            svc.start_scheduler()
        mock_create.assert_called_once()

    @pytest.mark.asyncio
    async def test_stop_scheduler_cancels_task(self, svc) -> None:
        mock_task = MagicMock()
        svc._task = mock_task
        svc.stop_scheduler()
        mock_task.cancel.assert_called_once()
        assert svc._task is None

    @pytest.mark.asyncio
    async def test_stop_scheduler_no_task(self, svc) -> None:
        assert svc._task is None
        svc.stop_scheduler()
        assert svc._task is None


class TestCarryNotification:
    @pytest.mark.asyncio
    async def test_writes_in_app_note_and_tries_telegram(self) -> None:
        from application.services.squareoff_service import notify_open_carry_positions

        pos = MagicMock()
        pos.symbol, pos.product, pos.quantity = "NSE:RELIANCE-EQ", "CNC", 10
        pos.average_price, pos.unrealised_pnl = 1250.5, 42.0
        with (
            patch("tracker.store.add_notification", new_callable=AsyncMock) as add,
            patch("core.telegram.telegram_gateway.notify_user", new_callable=AsyncMock) as tg,
        ):
            await notify_open_carry_positions("u1", [pos])
        add.assert_awaited_once()
        uid, kind, title, body = add.await_args.args
        assert (uid, kind) == ("u1", "position_update")
        assert title == "1 delivery position still open"
        assert "NSE:RELIANCE-EQ (CNC) Long 10 @ 1250.50" in body and "+42.00" in body
        tg.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_only_carry_positions_trigger_note(self, svc) -> None:
        intraday = MagicMock(symbol="NSE:NIFTY2612326000CE", quantity=75, product="INTRADAY", is_open=True)
        pm = MagicMock()
        pm.get_positions.return_value = [intraday]
        pm.get_position.return_value = intraday
        user = MagicMock()
        user.id = "u1"
        with (
            patch("application.services.squareoff_service.AUTO_SQUAREOFF_GRACE_SECONDS", 0),
            patch("execution_engine.position_manager", pm),
            patch("application.services.squareoff_service.execute_order", new_callable=AsyncMock) as mock_exec,
            patch("application.services.squareoff_service.notify_open_carry_positions", new_callable=AsyncMock) as notify,
        ):
            mock_exec.return_value = MagicMock(status="filled", message="")
            await svc.run_squareoff_for_user(user)
        notify.assert_not_awaited()
        mock_exec.assert_awaited_once()


class TestLoopUsesIst:
    @pytest.mark.asyncio
    async def test_fires_at_1515_ist_not_server_utc(self, svc, mock_supabase, mock_async_safe_execute) -> None:
        """At 09:45 UTC it is 15:15 in India, so a 15:15 config must fire then."""
        from datetime import datetime as real_datetime
        from datetime import timezone as tz

        utc_now = real_datetime(2026, 12, 17, 9, 45, 10, tzinfo=tz.utc)  # Thursday

        class FakeDatetime(real_datetime):
            @classmethod
            def now(cls, tz=None):  # noqa: ANN001
                return utc_now.astimezone(tz) if tz else utc_now.replace(tzinfo=None)

        mock_async_safe_execute.return_value = [
            {"user_id": "u1", "squareoff_time": "15:15", "days": [0, 1, 2, 3, 4], "enabled": True}
        ]
        user = MagicMock()
        user.id = "u1"
        with (
            patch("application.services.squareoff_service.datetime", FakeDatetime),
            patch("application.services.squareoff_service.get_user_by_id", new_callable=AsyncMock, return_value=user),
            patch.object(svc, "run_squareoff_for_user", new_callable=AsyncMock) as run,
            patch("application.services.squareoff_service.asyncio.sleep", new_callable=AsyncMock, side_effect=asyncio.CancelledError),
        ):
            with pytest.raises(asyncio.CancelledError):
                await svc._squareoff_loop()
        run.assert_awaited_once_with(user)
