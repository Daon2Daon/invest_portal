from pydantic import BaseModel


class Position(BaseModel):
    asset_id: int
    ticker: str
    name: str
    market: str
    currency: str
    asset_class: str
    quantity: float
    avg_price: float
    # 시세·환율 조회 실패 시 그에 의존하는 값은 None(0으로 계상하지 않는다).
    current_price: float | None
    cost_native: float
    value_native: float | None
    profit_loss_native: float | None
    cost_krw: float | None
    value_krw: float | None
    profit_loss_krw: float | None
    profit_loss_pct: float | None
    weight_pct: float | None
    price_status: str


class CashPosition(BaseModel):
    id: int
    currency: str
    amount: float
    label: str | None = None
    value_krw: float | None
    weight_pct: float | None


class AllocationSlice(BaseModel):
    asset_class: str
    value_krw: float
    weight_pct: float


class PortfolioSummary(BaseModel):
    total_value_krw: float
    total_cost_krw: float
    total_profit_loss_krw: float
    total_profit_loss_pct: float
    total_cash_krw: float


class PortfolioOut(BaseModel):
    positions: list[Position]
    cash: list[CashPosition]
    allocation: list[AllocationSlice]
    summary: PortfolioSummary
