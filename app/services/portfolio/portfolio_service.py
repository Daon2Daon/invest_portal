def aggregate_position(lots: list[dict], current_price: float | None, fx_now: float | None) -> dict:
    """동일 자산의 lot들을 자산 통화 기준으로 집계하고 현재 환율(fx_now)로 KRW 환산한다.

    매수시점 환율은 쓰지 않는다(해외 자산 과거가치 산정 불필요).
    cost_native  = Σ (quantity * purchase_price) + fee
    value_native = Σ quantity * current_price
    *_krw        = *_native * fx_now

    current_price(시세 조회 실패) 또는 fx_now(환율 행 없음)가 None이면 그에 의존하는
    필드만 None으로 둔다. 실패를 0으로 계상하면 평가액이 조용히 사라져 일별 스냅샷
    히스토리가 영구 오염된다.
    """
    total_qty = sum(l["quantity"] for l in lots)
    cost_native = sum(l["quantity"] * l["purchase_price"] + (l.get("fee") or 0) for l in lots)
    value_native = total_qty * current_price if current_price is not None else None
    avg_price = (sum(l["quantity"] * l["purchase_price"] for l in lots) / total_qty) if total_qty else 0
    pl_native = value_native - cost_native if value_native is not None else None
    pl_pct = None if pl_native is None else ((pl_native / cost_native * 100) if cost_native else 0)
    return {
        "quantity": total_qty,
        "avg_price": avg_price,
        "cost_native": cost_native,
        "value_native": value_native,
        "profit_loss_native": pl_native,
        "cost_krw": _krw(cost_native, fx_now),
        "value_krw": _krw(value_native, fx_now),
        "profit_loss_krw": _krw(pl_native, fx_now),
        "profit_loss_pct": pl_pct,
    }


def _krw(native: float | None, fx_now: float | None) -> float | None:
    """자산 통화 금액을 KRW로 환산. 금액이나 환율이 없으면 None(0으로 계상하지 않는다)."""
    if native is None or fx_now is None:
        return None
    return native * fx_now


def _price_status(quote_status: str, fx_now: float | None) -> str:
    """KRW 환산 신뢰도. 시세는 왔지만 환율 행이 없으면 fx_error로 구분한다."""
    if quote_status == "ok" and fx_now is None:
        return "fx_error"
    return quote_status


def build_allocation(positions: list[dict], total_cash: float, total_value: float) -> list[dict]:
    """자산군별 평가액·비중을 집계한다. 현금은 '현금성' 자산군으로 더한다.
    asset_class가 None/빈값이면 '기타'로 묶는다.
    value_krw가 None인(시세·환율 조회 실패) 종목은 집계에서 제외한다."""
    sums: dict[str, float] = {}
    for p in positions:
        if p["value_krw"] is None:
            continue
        key = p.get("asset_class") or "기타"
        sums[key] = sums.get(key, 0.0) + p["value_krw"]
    if total_cash:
        sums["현금성"] = sums.get("현금성", 0.0) + total_cash
    out = [{"asset_class": k, "value_krw": v,
            "weight_pct": (v / total_value * 100) if total_value else 0} for k, v in sums.items()]
    out.sort(key=lambda x: x["value_krw"], reverse=True)
    return out


from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models import Asset, Holding, CashBalance
from app.services.market.quote_service import get_quote
from app.services.fx.fx_service import get_rate_to_krw
from app.schemas.asset import AssetOut


async def held_asset_ids(db: AsyncSession) -> set[int]:
    """holding lot 행이 1개 이상 존재하는 asset_id 집합(보유 판정용)."""
    rows = await db.execute(select(Holding.asset_id).distinct())
    return set(rows.scalars().all())


async def get_portfolio(db: AsyncSession) -> dict:
    assets = (await db.execute(select(Asset).where(Asset.is_active == True))).scalars().all()  # noqa: E712
    positions = []
    total_value = 0.0
    for asset in assets:
        lots = (await db.execute(
            select(Holding).where(Holding.asset_id == asset.asset_id)
        )).scalars().all()
        if not lots:
            continue
        quote = await get_quote(asset)
        fx_now = await get_rate_to_krw(db, asset.currency)
        price = quote.price if quote.status == "ok" else None
        lot_dicts = [dict(quantity=float(l.quantity), purchase_price=float(l.purchase_price),
                          fee=float(l.fee or 0)) for l in lots]
        agg = aggregate_position(lot_dicts, current_price=price, fx_now=fx_now)
        if agg["value_krw"] is not None:
            total_value += agg["value_krw"]
        positions.append({
            "asset_id": asset.asset_id, "ticker": asset.ticker, "name": asset.name,
            "market": asset.market, "currency": asset.currency,
            "asset_class": asset.asset_class or "기타",
            "current_price": price, "price_status": _price_status(quote.status, fx_now), **agg,
        })

    # 현금: 통화별 KRW 환산. 매수·매도와 연동하지 않음(독립 관리).
    cash_rows = (await db.execute(select(CashBalance))).scalars().all()
    cash = []
    total_cash = 0.0
    for c in cash_rows:
        fx = await get_rate_to_krw(db, c.currency)
        value_krw = _krw(float(c.amount), fx)
        if value_krw is not None:
            total_cash += value_krw
            total_value += value_krw
        cash.append({"id": c.id, "currency": c.currency, "amount": float(c.amount),
                     "label": c.label, "value_krw": value_krw})

    # 비중은 종목+현금 전체(total_value) 기준. 평가액을 못 구한 행은 비중도 없다.
    for row in (*positions, *cash):
        row["weight_pct"] = (
            None if row["value_krw"] is None
            else ((row["value_krw"] / total_value * 100) if total_value else 0)
        )

    # 합계는 평가액을 구한 종목만으로 낸다(실패 종목은 평가액·원가 모두 제외해
    # total_value와 total_cost의 대상 종목이 어긋나지 않게 한다).
    total_cost = sum(p["cost_krw"] for p in positions
                     if p["value_krw"] is not None and p["cost_krw"] is not None)
    positions_value = total_value - total_cash   # 종목 평가액 합(현금 제외)
    allocation = build_allocation(positions, total_cash, total_value)
    return {
        "positions": positions,
        "cash": cash,
        "allocation": allocation,
        "summary": {
            "total_value_krw": total_value,
            "total_cost_krw": total_cost,
            "total_profit_loss_krw": positions_value - total_cost,
            "total_profit_loss_pct": ((positions_value - total_cost) / total_cost * 100) if total_cost else 0,
            "total_cash_krw": total_cash,
        },
    }


async def get_asset_detail(db: AsyncSession, asset_id: int) -> dict | None:
    """자산 상세 허브 헤더용 집계. 보유/관심 공통. 없으면 None."""
    asset = await db.get(Asset, asset_id)
    if asset is None:
        return None
    quote = await get_quote(asset)
    lots = (await db.execute(
        select(Holding).where(Holding.asset_id == asset_id)
    )).scalars().all()
    summary = None
    if lots:
        fx_now = await get_rate_to_krw(db, asset.currency)
        lot_dicts = [dict(quantity=float(l.quantity), purchase_price=float(l.purchase_price),
                          fee=float(l.fee or 0)) for l in lots]
        agg = aggregate_position(lot_dicts,
                                 current_price=quote.price if quote.status == "ok" else None,
                                 fx_now=fx_now)
        summary = {"quantity": agg["quantity"], "avg_price": agg["avg_price"],
                   "value_krw": agg["value_krw"], "profit_loss_krw": agg["profit_loss_krw"],
                   "profit_loss_pct": agg["profit_loss_pct"]}
    return {
        "asset": AssetOut.model_validate(asset).model_dump(),
        "held": bool(lots),
        "holding_summary": summary,
        "quote": {"price": quote.price, "currency": quote.currency, "change": quote.change,
                  "change_pct": quote.change_pct, "status": quote.status},
    }
