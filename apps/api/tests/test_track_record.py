from application.services.track_record import build_track_record, display_name, owner_of, round_trips


def _o(side, qty, price, sym="NSE:NIFTY26D2225650CE", reason="B1-momentum:entry", at="2026-12-17T04:00:00"):
    return {"side": side, "quantity": qty, "filled_quantity": qty, "average_price": price,
            "symbol": sym, "reason": reason, "created_at": at}


def test_round_trips_fifo():
    orders = [_o("BUY", 65, 100), _o("SELL", 65, 120), _o("BUY", 65, 90), _o("SELL", 65, 80)]
    assert round_trips(orders) == [1300.0, -650.0]


def test_partial_exits_each_count():
    orders = [_o("BUY", 130, 100), _o("SELL", 65, 110), _o("SELL", 65, 95)]
    assert round_trips(orders) == [650.0, -325.0]


def test_owner_of_tag():
    ids = ["B3-straddle", "B3-straddle-sensex"]
    assert owner_of("B3-straddle-sensex:straddle:ce", ids) == "B3-straddle-sensex"
    assert owner_of("B3-straddle:straddle:pe", ids) == "B3-straddle"
    assert owner_of("manual", ids) is None


def test_display_names():
    assert display_name("B2-trend-rider-sensex", {"strategy_key": "trend_rider_buyer"}) == "Trend Rider"
    assert display_name("TRB-S-b", {"strategy_key": "trend_rider_buyer"}) == "Trend Rider · B"
    assert display_name("SIG-trend_rider-N-rr3", {"strategy_key": "signal_option_buyer", "signal_key": "trend_rider"}) == "Trend Signal · 1:3"
    assert display_name("SIG-smc_sniper-N", {"strategy_key": "signal_option_buyer", "signal_key": "smc_sniper"}) == "SMC Sniper"


def test_build_uses_live_research_row_and_ranks_passed_first():
    configs = {
        "B1-momentum": {"strategy_key": "momentum_breakout_buyer", "index": "NIFTY", "sl_pct": 10, "rr_target": 2, "trail_giveback_pct": 25},
        "B2-trend-rider-sensex": {"strategy_key": "trend_rider_buyer", "index": "SENSEX"},
    }
    research = [
        {"strategy_id": "LIVE-B2-trend-rider-sensex", "passed": True, "oos_trades": 18, "oos_win_rate": "66.67", "oos_return_pct": "20.87"},
        {"strategy_id": "LIVE-B1-momentum", "passed": False, "oos_trades": 5, "oos_win_rate": "20", "oos_return_pct": "-7.7"},
    ]
    orders = [_o("BUY", 65, 100), _o("SELL", 65, 130, at="2026-12-17T05:00:00")]
    out = build_track_record(configs, research, orders)
    assert [s["strategy_id"] for s in out] == ["B2-trend-rider-sensex", "B1-momentum"]
    assert out[0]["backtest"]["unseen"]["win_rate"] == 66.67
    assert out[1]["paper"] == {"trades": 1, "win_rate": 100.0, "net_pnl": 1950.0, "best": 1950.0, "worst": 1950.0}
    assert out[0]["paper"]["trades"] == 0 and out[0]["paper"]["win_rate"] is None
    assert out[1]["trailing_stop"] is True


def test_trade_log_lists_closed_trades_newest_first_with_why_they_closed():
    from application.services.track_record import trade_log

    orders = [
        {"symbol": "X", "side": "BUY", "filled_quantity": 75, "average_price": 100.0,
         "reason": "B2:entry", "created_at": "2026-12-18T04:00:00Z"},
        {"symbol": "X", "side": "SELL", "filled_quantity": 75, "average_price": 90.0,
         "reason": "B2:exit:sl", "created_at": "2026-12-18T04:30:00Z"},
        {"symbol": "X", "side": "BUY", "filled_quantity": 75, "average_price": 80.0,
         "reason": "B2:entry", "created_at": "2026-12-18T05:00:00Z"},
        {"symbol": "X", "side": "SELL", "filled_quantity": 75, "average_price": 100.0,
         "reason": "B2:exit:target", "created_at": "2026-12-18T06:00:00Z"},
    ]
    log = trade_log(orders)
    assert [t["pnl"] for t in log] == [1500.0, -750.0]
    assert log[0]["exit_reason"] == "Target hit" and log[1]["exit_reason"] == "Stop-loss hit"
    assert log[0]["opened_at"] == "2026-12-18T05:00:00Z"
    assert (log[0]["entry_price"], log[0]["exit_price"]) == (80.0, 100.0)


def test_every_strategy_says_how_it_buys():
    from application.services.track_record import rule_text

    assert "15-minute trend" in rule_text({"strategy_key": "trend_rider_buyer"})
    assert "MACD" in rule_text({"strategy_key": "signal_option_buyer", "signal_key": "macd_cross"})
    assert rule_text({"strategy_key": "unknown"})
