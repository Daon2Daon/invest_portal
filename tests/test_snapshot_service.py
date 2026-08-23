import pytest
from datetime import date
from unittest.mock import patch, AsyncMock
from app.services.snapshot.snapshot_service import build_snapshot_row
from app.services.snapshot import snapshot_service, snapshot_store


class _FakeSession:
    """snapshot_tick의 `async with SessionLocal() as db` 대역."""
    def __call__(self):
        return self

    async def __aenter__(self):
        return object()

    async def __aexit__(self, *exc):
        return False


def _portfolio(positions):
    return {
        "summary": {"total_value_krw": 1500.0, "total_cost_krw": 1200.0,
                    "total_profit_loss_krw": 250.0, "total_profit_loss_pct": 20.8,
                    "total_cash_krw": 300.0},
        "allocation": [{"asset_class": "주식", "value_krw": 900.0, "weight_pct": 60.0}],
        "positions": positions,
    }


def test_build_snapshot_row_maps_summary_and_allocation():
    portfolio = {
        "summary": {
            "total_value_krw": 1500.0,
            "total_cost_krw": 1200.0,
            "total_profit_loss_krw": 250.0,
            "total_profit_loss_pct": 20.8,
            "total_cash_krw": 300.0,
        },
        "allocation": [
            {"asset_class": "주식", "value_krw": 900.0, "weight_pct": 60.0},
            {"asset_class": "현금성", "value_krw": 300.0, "weight_pct": 20.0},
        ],
    }
    row = build_snapshot_row(portfolio, date(2026, 6, 20))
    assert row["date"] == date(2026, 6, 20)
    assert row["total_value_krw"] == 1500.0
    assert row["total_cost_krw"] == 1200.0
    assert row["total_pl_krw"] == 250.0
    assert row["total_cash_krw"] == 300.0
    assert row["allocation"] == [
        {"asset_class": "주식", "value_krw": 900.0},
        {"asset_class": "현금성", "value_krw": 300.0},
    ]


@pytest.mark.asyncio
async def test_capture_skipped_when_any_quote_failed():
    # 시세 실패 종목이 있으면 평가액이 빠진 반쪽 스냅샷이 되므로 아예 적재하지 않는다.
    portfolio = _portfolio([
        {"ticker": "005930", "price_status": "ok"},
        {"ticker": "2621", "price_status": "error"},
    ])
    upsert = AsyncMock()
    with patch.object(snapshot_service, "get_portfolio", AsyncMock(return_value=portfolio)), \
         patch.object(snapshot_store, "upsert_snapshot", upsert):
        snap = await snapshot_service.capture_daily_snapshot(object())
    assert snap is None
    upsert.assert_not_awaited()


@pytest.mark.asyncio
async def test_capture_skipped_when_fx_missing():
    portfolio = _portfolio([{"ticker": "2621", "price_status": "fx_error"}])
    upsert = AsyncMock()
    with patch.object(snapshot_service, "get_portfolio", AsyncMock(return_value=portfolio)), \
         patch.object(snapshot_store, "upsert_snapshot", upsert):
        snap = await snapshot_service.capture_daily_snapshot(object())
    assert snap is None
    upsert.assert_not_awaited()


@pytest.mark.asyncio
async def test_capture_proceeds_when_all_quotes_ok():
    portfolio = _portfolio([{"ticker": "005930", "price_status": "ok"}])
    upsert = AsyncMock(return_value="SNAP")
    with patch.object(snapshot_service, "get_portfolio", AsyncMock(return_value=portfolio)), \
         patch.object(snapshot_store, "upsert_snapshot", upsert):
        snap = await snapshot_service.capture_daily_snapshot(object())
    assert snap == "SNAP"
    upsert.assert_awaited_once()


@pytest.mark.asyncio
async def test_snapshot_tick_refreshes_fx_before_capture():
    # 스냅샷이 두 달 묵은 환율로 계산되지 않도록 적재 직전에 환율을 갱신한다.
    calls = []
    with patch.object(snapshot_service, "SessionLocal", _FakeSession()), \
         patch.object(snapshot_service, "refresh_rates",
                      AsyncMock(side_effect=lambda db: calls.append("fx"))), \
         patch.object(snapshot_service, "capture_daily_snapshot",
                      AsyncMock(side_effect=lambda db: calls.append("capture"))):
        await snapshot_service.snapshot_tick()
    assert calls == ["fx", "capture"]


@pytest.mark.asyncio
async def test_capture_daily_snapshot_empty_portfolio(db_session):
    snap = await snapshot_service.capture_daily_snapshot(db_session)
    assert snap.id is not None
    assert float(snap.total_value_krw) == 0
    rows = await snapshot_store.list_snapshots(db_session, None)
    assert len(rows) == 1
    assert rows[0].date == snap.date
