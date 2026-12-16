from datetime import datetime, timezone
from enum import StrEnum

from pydantic import BaseModel, Field, field_serializer


class OptionType(StrEnum):
    CE = "CE"
    PE = "PE"


class InstrumentType(StrEnum):
    EQ = "EQ"
    FUT = "FUT"
    OPT = "OPT"


class OrderSide(StrEnum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(StrEnum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    SL = "SL"
    SLM = "SLM"


class ProductType(StrEnum):
    DELIVERY = "DELIVERY"
    INTRADAY = "INTRADAY"
    MIS = "MIS"
    NRML = "NRML"


class OrderStatus(StrEnum):
    PENDING = "PENDING"
    OPEN = "OPEN"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"


class Exchange(StrEnum):
    NSE = "NSE"
    BSE = "BSE"
    NFO = "NFO"
    CDS = "CDS"
    MCX = "MCX"


class NormalizedOrder(BaseModel):
    id: str = ""
    broker_order_id: str = ""
    client_order_id: str = ""
    source: str = "manual"
    reason: str = ""
    symbol: str
    exchange: Exchange
    side: OrderSide
    order_type: OrderType
    product: ProductType
    quantity: int
    price: float = 0.0
    trigger_price: float | None = None
    disclosed_quantity: int = 0
    validity: str = "DAY"
    status: OrderStatus = OrderStatus.PENDING
    filled_quantity: int = 0
    average_price: float = 0.0
    total_value: float = 0.0
    message: str = ""
    signal_at: datetime | None = None
    risk_checked_at: datetime | None = None
    sent_at: datetime | None = None
    filled_at: datetime | None = None
    latency_ms: float | None = None
    slippage: float | None = None
    strategy_id: str | None = None
    #: A builder strategy's id (``user_strategies.id``). ``orders.strategy_id`` points at the
    #: catalog ``strategies`` table, so a user strategy's id cannot be stored there: the insert
    #: fails its foreign key. Orders a user strategy places carry it here instead.
    user_strategy_id: str | None = None
    user_id: str | None = None
    broker: str = ""
    instrument_type: InstrumentType = InstrumentType.EQ
    strike_price: float | None = None
    expiry_date: str | None = None
    option_type: OptionType | None = None
    is_paper: bool = False
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_serializer("total_value")
    def _serialize_total_value(self, value: float) -> float:
        # Nothing ever set total_value, so every stored order said 0 and the journal and
        # daily report summed to nothing. Derive it from the fill when it was left unset.
        if value:
            return value
        return round((self.average_price or 0.0) * (self.filled_quantity or 0), 2)


class OrderResult(BaseModel):
    success: bool
    broker_order_id: str = ""
    order: NormalizedOrder | None = None
    message: str = ""
    status: str = ""
    filled_qty: int = 0
    avg_price: float = 0.0
    #: True when the broker never answered, so `success=False` does NOT mean the broker
    #: refused the order. It means nobody knows yet.
    #:
    #: Without this the OMS read a lost response as a rejection and retried, which both
    #: created duplicate orders at the broker and turned the retry into a permanent
    #: `RISK_REJECTED`. Only reconciliation may decide what an indeterminate send means.
    indeterminate: bool = False
    error_code: str = ""


class Position(BaseModel):
    symbol: str
    exchange: Exchange
    #: Broker-assigned contract identity. `security_id` alone is NOT globally unique --
    #: the Dhan master holds 14,626 security ids under more than one segment -- so a position
    #: is identified by (exchange, exchange_segment, security_id), never by security_id or by
    #: the display symbol. Before these existed the adapter stored the *security id* in
    #: `symbol`, so a position was labelled with a five-digit number and the three fields
    #: that distinguish two option contracts were unrepresentable.
    security_id: str = ""
    exchange_segment: str = ""
    quantity: int
    buy_quantity: int = 0
    sell_quantity: int = 0
    average_buy_price: float = 0.0
    average_sell_price: float = 0.0
    unrealised_pnl: float = 0.0
    realised_pnl: float = 0.0
    m2m: float = 0.0
    product: ProductType
    multiplier: float = 1.0
    broker: str = ""
    instrument_type: InstrumentType = InstrumentType.EQ
    strike_price: float | None = None
    expiry_date: str | None = None
    option_type: OptionType | None = None


class Holding(BaseModel):
    symbol: str
    exchange: Exchange
    quantity: int
    t1_quantity: int = 0
    average_price: float = 0.0
    current_price: float = 0.0
    pnl: float = 0.0
    broker: str = ""


class Funds(BaseModel):
    total_margin: float = 0.0
    used_margin: float = 0.0
    available_margin: float = 0.0
    payin: float = 0.0
    payout: float = 0.0
    broker: str = ""


class Quote(BaseModel):
    symbol: str
    exchange: Exchange
    last_price: float = 0.0
    open: float = 0.0
    high: float = 0.0
    low: float = 0.0
    close: float = 0.0
    volume: int = 0
    bid: float = 0.0
    ask: float = 0.0
    bid_qty: int = 0
    ask_qty: int = 0
    oi: int = 0
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    broker: str = ""
    instrument_type: InstrumentType = InstrumentType.EQ
    strike_price: float | None = None
    expiry_date: str | None = None
    option_type: OptionType | None = None


class Candle(BaseModel):
    symbol: str
    exchange: Exchange
    interval: str
    open: float
    high: float
    low: float
    close: float
    volume: int
    timestamp: datetime
    oi: int = 0
    instrument_type: InstrumentType = InstrumentType.EQ


class Tick(BaseModel):
    symbol: str
    exchange: Exchange
    last_price: float
    bid: float = 0.0
    ask: float = 0.0
    bid_qty: int = 0
    ask_qty: int = 0
    volume: int = 0
    oi: int = 0
    # Nullable on purpose. These used to default to 0.0, which made "this broker sent no change
    # data" and "this instrument is exactly flat" the same value on the wire — and the UI rendered
    # the second one, in green, as "+0.00%". A market table asserting a direction it does not have
    # is worse than showing nothing, and three adapters were manufacturing the zero:
    # `float(msg.get("ch", 0))` and `getattr(q, 'change_percent', 0)` both yield 0.0 when the field is
    # absent rather than when it is zero.
    #
    # Only three places read these, all of which pass them straight into a dict, so the type change
    # is contained. Consumers should treat `None` as "unknown", not as 0.
    change: float | None = None
    change_pct: float | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    broker: str = ""
    instrument_type: InstrumentType = InstrumentType.EQ
    strike_price: float | None = None
    expiry_date: str | None = None
    option_type: OptionType | None = None


class Session(BaseModel):
    access_token: str
    user_id: str
    broker: str
    expires_at: datetime | None = None
    authenticated: bool = True


class AuditLogEntry(BaseModel):
    user_id: str
    action: str
    resource: str
    resource_id: str = ""
    details: dict | None = None
    ip_address: str = ""
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class RiskSettings(BaseModel):
    user_id: str
    strategy_id: str | None = None
    max_capital: float = 0.0
    max_position_size: float = 0.0
    max_open_positions: int = 10
    max_daily_loss: float = 0.0
    max_drawdown_pct: float = 0.0
    kill_switch_enabled: bool = False
    is_live: bool = False
    updated_at: datetime | None = None

    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


TIER_ORDER: dict[str, int] = {
    "free": 0,
    "starter": 1,
    "monthly": 2,
    "quarterly": 2,
    "pro": 2,
    "halfyearly": 3,
    "yearly": 3,
    "enterprise": 3,
}

TIER_LIMITS: dict[str, int] = {
    "free": 1,
    "starter": 2,
    "pro": 8,
    "enterprise": 15,
}

TIER_DAILY_LOSS: dict[str, float] = {
    "free": 2000.0,
    "starter": 3000.0,
    "pro": 5000.0,
    "enterprise": 10000.0,
}


def tier_satisfies(user_tier: str, required_tier: str) -> bool:
    return TIER_ORDER.get(user_tier, -1) >= TIER_ORDER.get(required_tier, 99)


ADMIN_ROLES = ["super_admin", "admin", "support", "analyst"]

ROLE_PERMISSIONS: dict[str, list[str]] = {
    "super_admin": ["*"],
    "admin": [
        "users:read", "users:write",
        "trades:read", "trades:write",
        "brokers:read", "brokers:write",
        "broadcast", "audit:read",
        "risk:read", "strategies:read", "strategies:write",
    ],
    "support": ["users:read", "audit:read", "trades:read"],
    "analyst": ["dashboard:read", "trades:read", "analytics:read"],
}

ROLE_HIERARCHY: dict[str, int] = {
    "super_admin": 100,
    "admin": 80,
    "support": 40,
    "analyst": 20,
}


def role_has_permission(role: str, permission: str) -> bool:
    perms = ROLE_PERMISSIONS.get(role, [])
    return "*" in perms or permission in perms


def role_satisfies(role: str, min_role: str) -> bool:
    return ROLE_HIERARCHY.get(role, 0) >= ROLE_HIERARCHY.get(min_role, 0)


class UserProfile(BaseModel):
    id: str
    email: str
    full_name: str = ""
    phone: str | None = None
    is_admin: bool = False
    role: str = ""
    subscription_tier: str = "free"
    onboarding_completed: bool = False
    created_at: datetime | None = None


# ── User-Created Visual Strategy Builder Models ──

class UserStrategyStatus(StrEnum):
    draft = "draft"
    active = "active"
    paused = "paused"

class StrategyType(StrEnum):
    intraday = "intraday"
    positional = "positional"

class UnderlyingFrom(StrEnum):
    cash = "cash"
    futures = "futures"

class LegSegment(StrEnum):
    options = "options"
    futures = "futures"

class LegPosition(StrEnum):
    buy = "buy"
    sell = "sell"

class LegOptionType(StrEnum):
    ce = "CE"
    pe = "PE"

class LegExpiry(StrEnum):
    weekly = "weekly"
    next_weekly = "next_weekly"
    monthly = "monthly"

class StrikeCriteria(StrEnum):
    atm_offset = "atm_offset"
    premium_closest = "premium_closest"
    premium_range = "premium_range"
    delta = "delta"

class SLTargetType(StrEnum):
    percent = "percent"
    points = "points"
    premium = "premium"

class ReentryMode(StrEnum):
    RE_ASAP = "RE_ASAP"
    RE_COST = "RE_COST"


class UserStrategyLeg(BaseModel):
    id: str = ""
    strategy_id: str = ""
    leg_order: int
    segment: LegSegment
    position: LegPosition
    option_type: LegOptionType | None = None
    lots: int = 1
    expiry: LegExpiry
    strike_criteria: StrikeCriteria
    strike_value: float
    leg_sl_type: SLTargetType | None = None
    leg_sl_value: float | None = None
    leg_target_type: SLTargetType | None = None
    leg_target_value: float | None = None
    trailing_sl_type: SLTargetType | None = None
    trailing_sl_value: float | None = None
    trailing_activation: float | None = None
    reentry_mode: ReentryMode | None = None
    max_reentries: int = 3


class UserStrategy(BaseModel):
    id: str = ""
    user_id: str = ""
    name: str
    status: UserStrategyStatus = UserStrategyStatus.draft
    strategy_type: StrategyType = StrategyType.intraday
    index_symbol: str
    underlying_from: UnderlyingFrom = UnderlyingFrom.cash
    entry_time: str  # HH:MM format
    exit_time: str   # HH:MM format
    days_of_week: list[int] = [1, 2, 3, 4, 5]
    overall_sl_type: SLTargetType | None = None
    overall_sl_value: float | None = None
    overall_target_type: SLTargetType | None = None
    overall_target_value: float | None = None
    legs: list[UserStrategyLeg] = []
    created_at: datetime | None = None
    updated_at: datetime | None = None


class CreateUserStrategyRequest(BaseModel):
    name: str
    strategy_type: StrategyType = StrategyType.intraday
    index_symbol: str
    underlying_from: UnderlyingFrom = UnderlyingFrom.cash
    entry_time: str
    exit_time: str
    days_of_week: list[int] = [1, 2, 3, 4, 5]
    overall_sl_type: SLTargetType | None = None
    overall_sl_value: float | None = None
    overall_target_type: SLTargetType | None = None
    overall_target_value: float | None = None
    legs: list[UserStrategyLeg]


class UpdateUserStrategyRequest(BaseModel):
    name: str | None = None
    status: UserStrategyStatus | None = None
    strategy_type: StrategyType | None = None
    index_symbol: str | None = None
    underlying_from: UnderlyingFrom | None = None
    entry_time: str | None = None
    exit_time: str | None = None
    days_of_week: list[int] | None = None
    overall_sl_type: SLTargetType | None = None
    overall_sl_value: float | None = None
    overall_target_type: SLTargetType | None = None
    overall_target_value: float | None = None
    legs: list[UserStrategyLeg] | None = None


class DeployStrategyRequest(BaseModel):
    mode: str  # "PAPER" or "LIVE"


class ExecutionPlan(BaseModel):
    orders: list[NormalizedOrder]
    legs: list[UserStrategyLeg]
    strategy_id: str
    total_lots: int
    is_simulated: bool = False

    @property
    def total_quantity(self) -> int:
        return sum(o.quantity for o in self.orders)


class SubscriptionTier(StrEnum):
    monthly = "monthly"
    quarterly = "quarterly"
    halfyearly = "halfyearly"
    yearly = "yearly"


class SubscriptionStatus(StrEnum):
    created = "created"
    authenticated = "authenticated"
    active = "active"
    halted = "halted"
    cancelled = "cancelled"
    completed = "completed"
    expired = "expired"


SUBSCRIPTION_TIER_PLANS: dict[str, str] = {
    "monthly": "razorpay_plan_monthly",
    "quarterly": "razorpay_plan_quarterly",
    "halfyearly": "razorpay_plan_halfyearly",
    "yearly": "razorpay_plan_yearly",
}

SUBSCRIPTION_TIER_ORDER: dict[str, int] = {
    "monthly": 1,
    "quarterly": 2,
    "halfyearly": 3,
    "yearly": 4,
}

SUBSCRIPTION_TIER_FEATURES: dict[str, list[str]] = {
    "monthly": [
        "2 Active Strategies",
        "Auto Execution",
        "Option Chain Scanner",
        "Risk Management",
        "Email Support",
        "1 Broker Integration",
        "Backtesting Engine",
        "Strategy Builder",
    ],
    "quarterly": [
        "4 Active Strategies",
        "Auto Execution",
        "Option Chain Scanner",
        "Risk Management",
        "Priority Email Support",
        "3 Broker Integrations",
        "Backtesting (2-year)",
        "Trailing Stop-Loss",
    ],
    "halfyearly": [
        "8 Active Strategies",
        "Auto Execution",
        "Advanced Option Scanner",
        "Advanced Risk Management",
        "24/7 WhatsApp Support",
        "All 7 Broker Integrations",
        "Backtesting (5-year)",
        "Strategy Builder Beta",
    ],
    "yearly": [
        "15 Active Strategies",
        "Full Platform Access",
        "Dedicated Manager",
        "24/7 Priority Support",
        "All Broker Integrations",
        "Backtesting (5-year)",
        "Strategy Builder Full Access",
        "Custom Strategy Development",
    ],
}

SUBSCRIPTION_TIER_PRICES: dict[str, int] = {
    "monthly": 15500,
    "quarterly": 35500,
    "halfyearly": 69500,
    "yearly": 125000,
}


class StrategyRating(BaseModel):
    strategy_key: str
    rating: float = 0.0
    user_count: int = 0
    total_pnl: float = 0.0
    total_trades: int = 0
    win_rate: float = 0.0
    avg_return: float = 0.0


def normalize_user_strategy_row(row: dict) -> dict:
    """Normalize a user_strategies DB row into UserStrategy kwargs.

    The live prod schema stores legacy strategy fields under a `config` jsonb
    column and legs as a `legs` jsonb column; this merges config back onto the
    row so the pydantic model can be constructed from a plain select(*).
    """
    data = {k: v for k, v in row.items() if v is not None}
    config = data.pop("config", None) or {}
    if isinstance(config, dict):
        for key in (
            "entry_time",
            "overall_sl_type",
            "overall_sl_value",
            "overall_target_type",
            "overall_target_value",
        ):
            if key not in data and config.get(key) is not None:
                data[key] = config[key]
    if isinstance(data.get("days_of_week"), str):
        data["days_of_week"] = [
            int(d.strip()) for d in data["days_of_week"].strip("{}").split(",") if d.strip()
        ]
    return data
