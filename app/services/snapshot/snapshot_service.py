"""일별 포트폴리오 스냅샷: get_portfolio 결과를 테이블 행으로 변환·적재한다."""
import logging
from datetime import date, datetime
from zoneinfo import ZoneInfo
from sqlalchemy.ext.asyncio import AsyncSession
from app.db import SessionLocal
from app.models import PortfolioSnapshot
from app.services.fx.fx_service import refresh_rates
from app.services.portfolio.portfolio_service import get_portfolio
from app.services.snapshot import snapshot_store

_log = logging.getLogger(__name__)
_KST = ZoneInfo("Asia/Seoul")


def build_snapshot_row(portfolio: dict, today: date) -> dict:
    """get_portfolio() 반환 dict + 날짜 → portfolio_snapshots 컬럼 dict(순수)."""
    s = portfolio["summary"]
    return {
        "date": today,
        "total_value_krw": s["total_value_krw"],
        "total_cost_krw": s["total_cost_krw"],
        "total_pl_krw": s["total_profit_loss_krw"],
        "total_cash_krw": s["total_cash_krw"],
        "allocation": [
            {"asset_class": a["asset_class"], "value_krw": a["value_krw"]}
            for a in portfolio["allocation"]
        ],
    }


async def capture_daily_snapshot(db: AsyncSession) -> PortfolioSnapshot | None:
    """현재 포트폴리오를 오늘(KST) 스냅샷으로 적재(멱등).

    시세·환율을 못 구한 종목이 하나라도 있으면 적재하지 않고 None을 반환한다.
    그 종목의 평가액이 빠진 합계를 적재하면 자산추세에 가짜 급락으로 남고,
    스냅샷은 히스토리라 나중에 되돌리기 어렵다. 하루 결측이 오염보다 낫다.
    """
    portfolio = await get_portfolio(db)
    stale = [p["ticker"] for p in portfolio["positions"] if p["price_status"] != "ok"]
    if stale:
        _log.warning("시세·환율 조회 실패 종목이 있어 스냅샷 적재를 건너뜀: %s", ", ".join(stale))
        return None
    today = datetime.now(_KST).date()
    row = build_snapshot_row(portfolio, today)
    return await snapshot_store.upsert_snapshot(db, row)


async def snapshot_tick() -> None:
    """스케줄러 콜백: 자체 세션을 열어 환율을 갱신하고 1회 적재.

    환율 갱신은 여기 말고는 수동 새로고침 경로에만 있어서, 갱신을 붙이지 않으면
    스냅샷이 몇 주 묵은 환율로 해외 자산을 환산하게 된다.
    """
    async with SessionLocal() as db:
        await refresh_rates(db)
        await capture_daily_snapshot(db)
