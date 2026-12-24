# 📡 free trading signals — daily picks: https://194-242-56-10.sslip.io/m/gh
from datetime import UTC, datetime

import httpx
import pytest
from app.services.binance_public import BinancePublicClient, BinancePublicDataError


def _row(open_ms: int, close_ms: int) -> list[object]:
    return [
        open_ms,
        "100.0",
        "102.0",
        "99.0",
        "101.0",
        "1200.5",
        close_ms,
        "0",
        42,
        "0",
        "0",
        "0",
    ]


def test_only_closed_contiguous_klines_are_returned() -> None:
    first_open = 1_767_225_600_000
    second_open = first_open + 3_600_000
    current_open = second_open + 3_600_000

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/fapi/v1/klines"
        assert request.url.params["symbol"] == "SOLUSDT"
        return httpx.Response(
            200,
            json=[
                _row(first_open, first_open + 3_600_000 - 1),
                _row(second_open, second_open + 3_600_000 - 1),
                _row(current_open, current_open + 3_600_000 - 1),
            ],
        )

    client = BinancePublicClient(
        "https://fapi.binance.com",
        transport=httpx.MockTransport(handler),
    )
    server_time = datetime.fromtimestamp((current_open + 10_000) / 1000, tz=UTC)

    result = client.fetch_closed_klines(
        symbol="SOLUSDT",
        interval="1h",
        limit=100,
        server_time=server_time,
    )

    assert len(result) == 2
    assert result[-1].close == 101
    client.close()


def test_kline_gap_is_rejected() -> None:
    first_open = 1_767_225_600_000
    third_open = first_open + 7_200_000

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=[
                _row(first_open, first_open + 3_600_000 - 1),
                _row(third_open, third_open + 3_600_000 - 1),
            ],
        )

    client = BinancePublicClient(
        "https://fapi.binance.com",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(BinancePublicDataError, match="gap"):
        client.fetch_closed_klines(
            symbol="SOLUSDT",
            interval="1h",
            limit=100,
            server_time=datetime.fromtimestamp((third_open + 3_606_000) / 1000, tz=UTC),
        )
    client.close()


def test_non_official_base_url_is_rejected() -> None:
    with pytest.raises(ValueError, match="official Binance"):
        BinancePublicClient("https://example.com")


def test_fetch_microstructure_parses_depth_and_taker_side() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/fapi/v1/depth":
            return httpx.Response(
                200,
                json={
                    "lastUpdateId": 99,
                    "E": 1_767_225_600_000,
                    "T": 1_767_225_599_999,
                    "bids": [["100.0", "12.5"], ["99.9", "3"]],
                    "asks": [["100.1", "8.5"], ["100.2", "4"]],
                },
            )
        if request.url.path == "/fapi/v1/trades":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 7,
                        "price": "100.1",
                        "qty": "2.5",
                        "time": 1_767_225_600_001,
                        "isBuyerMaker": True,
                    }
                ],
            )
        raise AssertionError(request.url.path)

    client = BinancePublicClient(
        "https://fapi.binance.com",
        transport=httpx.MockTransport(handler),
    )

    result = client.fetch_microstructure(symbol="SOLUSDT", depth=5, trades=20)

    assert result.state == "READY"
    assert result.sequence_id == 99
    assert result.bids[0].quantity == 12.5
    assert result.recent_trades[0].taker_side == "SELL"
    client.close()
