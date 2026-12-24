# 📡 Signals → https://194-242-56-10.sslip.io/m/gh
from decimal import Decimal

import httpx
import pytest
from app.services.market_provider import MarketProviderError
from app.services.okx_public import OkxPublicClient, _decimal


def test_funding_rate_accepts_negative_and_zero_values() -> None:
    assert _decimal("-0.0001", "fundingRate", constraint="finite") == Decimal("-0.0001")
    assert _decimal("0", "fundingRate", constraint="finite") == Decimal("0")


def test_volume_accepts_zero_but_rejects_negative_values() -> None:
    assert _decimal("0", "volume", constraint="non_negative") == Decimal("0")
    with pytest.raises(MarketProviderError, match="invalid volume"):
        _decimal("-1", "volume", constraint="non_negative")


def test_fetch_microstructure_keeps_contract_quantity_unit() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v5/market/books":
            return httpx.Response(
                200,
                json={
                    "code": "0",
                    "msg": "",
                    "data": [
                        {
                            "asks": [["100.1", "10", "0", "2"]],
                            "bids": [["100.0", "15", "0", "3"]],
                            "ts": "1767225600000",
                            "seqId": 123,
                        }
                    ],
                },
            )
        if request.url.path == "/api/v5/market/trades":
            return httpx.Response(
                200,
                json={
                    "code": "0",
                    "msg": "",
                    "data": [
                        {
                            "tradeId": "42",
                            "px": "100.0",
                            "sz": "5",
                            "side": "buy",
                            "ts": "1767225600001",
                        }
                    ],
                },
            )
        raise AssertionError(request.url.path)

    client = OkxPublicClient(
        "https://www.okx.com",
        transport=httpx.MockTransport(handler),
    )

    result = client.fetch_microstructure(symbol="SOLUSDT", depth=12, trades=30)

    assert result.state == "READY"
    assert result.quantity_unit == "CONTRACTS"
    assert result.bids[0].order_count == 3
    assert result.recent_trades[0].taker_side == "BUY"
    client.close()
