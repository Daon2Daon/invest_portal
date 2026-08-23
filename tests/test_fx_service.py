import logging
import pytest
from datetime import date
from unittest.mock import patch
import pandas as pd
from sqlalchemy import select
from app.services.fx.fx_service import refresh_rates, get_rate_to_krw
from app.models import ExchangeRate


@pytest.mark.asyncio
@patch("app.services.fx.fx_service._yf_rate")
async def test_refresh_rates_upserts(mock_rate, db_session):
    mock_rate.side_effect = lambda pair: {"USDKRW=X": 1350.0, "JPYKRW=X": 9.0}[pair]
    await refresh_rates(db_session)
    rows = (await db_session.execute(select(ExchangeRate))).scalars().all()
    pairs = {(r.base_currency, r.quote_currency): float(r.rate) for r in rows}
    assert pairs[("USD", "KRW")] == 1350.0
    assert pairs[("JPY", "KRW")] == 9.0


@pytest.mark.asyncio
@patch("app.services.fx.fx_service._yf_rate")
async def test_refresh_is_idempotent_same_day(mock_rate, db_session):
    mock_rate.side_effect = lambda pair: {"USDKRW=X": 1350.0, "JPYKRW=X": 9.0}[pair]
    await refresh_rates(db_session)
    mock_rate.side_effect = lambda pair: {"USDKRW=X": 1400.0, "JPYKRW=X": 9.5}[pair]
    await refresh_rates(db_session)  # 같은 날짜 → update
    rows = (await db_session.execute(select(ExchangeRate))).scalars().all()
    assert len(rows) == 2
    pairs = {(r.base_currency, r.quote_currency): float(r.rate) for r in rows}
    assert pairs[("USD", "KRW")] == 1400.0


@pytest.mark.asyncio
async def test_get_rate_to_krw_for_krw_is_one(db_session):
    assert await get_rate_to_krw(db_session, "KRW") == 1.0


class _FakeResult:
    def scalar_one_or_none(self):
        return None


class _FakeDB:
    """refresh_rates가 쓰는 최소 세션 대역(DB 없이 로깅·건너뛰기 동작 검증용)."""
    def __init__(self):
        self.added = []
        self.commits = 0

    async def execute(self, stmt):
        return _FakeResult()

    def add(self, obj):
        self.added.append(obj)

    async def commit(self):
        self.commits += 1


@pytest.mark.asyncio
async def test_refresh_rates_logs_failed_pair_and_keeps_going(caplog):
    # 한 통화 조회가 실패해도 나머지는 적재하되, 실패를 조용히 삼키지 않는다.
    def rate(sym):
        if sym == "JPYKRW=X":
            raise RuntimeError("yahoo 5xx")
        return 1400.0

    db = _FakeDB()
    with patch("app.services.fx.fx_service._yf_rate", side_effect=rate), \
         caplog.at_level(logging.WARNING):
        await refresh_rates(db)

    assert [r.base_currency for r in db.added] == ["USD"]
    assert "JPY" in caplog.text
    assert "yahoo 5xx" in caplog.text
