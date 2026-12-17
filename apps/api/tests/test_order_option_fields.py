from execution.manager import ExecutionManager
from execution.models import ExecutionRequest


def _req(**kw):
    base = dict(user_id="u1", broker="paper", symbol="NSE:NIFTY26D2225650CE", exchange="NFO",
                side="BUY", quantity=65, instrument_type="OPT", is_paper=True)
    base.update(kw)
    return ExecutionRequest(**base)


def test_option_fields_filled_from_weekly_symbol():
    req = _req()
    ExecutionManager._fill_option_fields(req)
    assert req.strike_price == 25650.0
    assert req.expiry_date == "2026-12-22"
    assert req.option_type == "CE"


def test_given_fields_are_kept():
    req = _req(strike_price=25000.0, expiry_date="2026-12-29", option_type="PE")
    ExecutionManager._fill_option_fields(req)
    assert (req.strike_price, req.expiry_date, req.option_type) == (25000.0, "2026-12-29", "PE")


def test_equity_untouched():
    req = _req(symbol="NSE:RELIANCE-EQ", exchange="NSE", instrument_type="EQ")
    ExecutionManager._fill_option_fields(req)
    assert req.strike_price is None and req.option_type is None
