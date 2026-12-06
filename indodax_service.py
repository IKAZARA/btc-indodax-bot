import logging
import threading
import time
from datetime import datetime, timezone, timedelta
from typing import Any

import numpy as np
import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from config import (
    API_MIN_INTERVAL_SECONDS,
    CANDLE_LIMIT,
    INDODAX_OHLCV_URL,
    INDODAX_TICKER_URL,
    MIN_CANDLES,
    PAIR_SYMBOL,
    REQUEST_TIMEOUT,
    TIMEFRAME,
    WIB_OFFSET_HOURS,
)

LOGGER = logging.getLogger(__name__)
WIB = timezone(timedelta(hours=WIB_OFFSET_HOURS))
_RATE_LOCK = threading.Lock()
_LAST_REQUEST_AT = 0.0

_SESSION = requests.Session()
_RETRY = Retry(
    total=3,
    connect=3,
    read=3,
    backoff_factor=0.6,
    status_forcelist=(429, 500, 502, 503, 504),
    allowed_methods=frozenset(("GET",)),
    respect_retry_after_header=True,
)
_ADAPTER = HTTPAdapter(max_retries=_RETRY, pool_connections=4, pool_maxsize=4)
_SESSION.mount("https://", _ADAPTER)
_SESSION.headers.update({"User-Agent": "BTCIDR-Academic-Analysis-Bot/1.0"})


def _throttle() -> None:
    global _LAST_REQUEST_AT
    with _RATE_LOCK:
        now = time.monotonic()
        wait_for = API_MIN_INTERVAL_SECONDS - (now - _LAST_REQUEST_AT)
        if wait_for > 0:
            time.sleep(wait_for)
        _LAST_REQUEST_AT = time.monotonic()


def _get_json(url: str, params: dict[str, Any] | None = None) -> Any:
    _throttle()
    try:
        response = _SESSION.get(url, params=params, timeout=REQUEST_TIMEOUT)
        if response.status_code == 429:
            raise RuntimeError("Indodax menerapkan rate limit. Coba kembali beberapa saat lagi.")
        response.raise_for_status()
        return response.json()
    except requests.Timeout as exc:
        raise RuntimeError("Permintaan ke Indodax mengalami timeout.") from exc
    except requests.RequestException as exc:
        raise RuntimeError(f"Gagal mengakses API Indodax: {exc}") from exc
    except ValueError as exc:
        raise RuntimeError("Respons API Indodax bukan JSON yang valid.") from exc


def _number(value: Any, field_name: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"Nilai {field_name} dari API tidak valid.") from exc
    if not np.isfinite(result):
        raise RuntimeError(f"Nilai {field_name} dari API bukan angka finite.")
    return result


def fetch_realtime_ticker() -> dict[str, Any]:
    payload = _get_json(INDODAX_TICKER_URL)
    if not isinstance(payload, dict):
        raise RuntimeError("Format ticker Indodax tidak sesuai.")
    ticker = payload.get("ticker", payload)
    if not isinstance(ticker, dict):
        raise RuntimeError("Objek ticker tidak ditemukan pada respons Indodax.")

    required = ("last", "high", "low", "buy", "sell", "vol_btc", "vol_idr")
    values = {key: _number(ticker.get(key), key) for key in required}

    raw_server_time = ticker.get("server_time", payload.get("server_time"))
    if raw_server_time is None:
        server_time = datetime.now(timezone.utc)
    else:
        try:
            server_time = datetime.fromtimestamp(float(raw_server_time), tz=timezone.utc)
        except (TypeError, ValueError, OverflowError) as exc:
            raise RuntimeError("server_time dari API tidak valid.") from exc

    values["server_time"] = server_time.astimezone(WIB)
    if values["last"] <= 0 or values["buy"] < 0 or values["sell"] < 0:
        raise RuntimeError("Harga ticker berada di luar rentang yang valid.")
    return values


def fetch_ohlcv_5m() -> pd.DataFrame:
    now = int(time.time())
    interval_seconds = int(TIMEFRAME) * 60
    start = now - (CANDLE_LIMIT * interval_seconds) - interval_seconds
    params = {
        "from": start,
        "to": now,
        "tf": TIMEFRAME,
        "symbol": PAIR_SYMBOL,
    }
    payload = _get_json(INDODAX_OHLCV_URL, params=params)
    if isinstance(payload, dict):
        rows = payload.get("data", payload.get("result"))
    else:
        rows = payload
    if not isinstance(rows, list):
        raise RuntimeError("Format data OHLCV Indodax tidak sesuai.")

    if not rows:
        raise RuntimeError("Indodax tidak mengembalikan candle BTC/IDR.")

    frame = pd.DataFrame(rows)
    column_map = {
        "Time": "timestamp",
        "Open": "open",
        "High": "high",
        "Low": "low",
        "Close": "close",
        "Volume": "volume",
        "time": "timestamp",
        "open": "open",
        "high": "high",
        "low": "low",
        "close": "close",
        "volume": "volume",
    }
    frame = frame.rename(columns=column_map)
    required_columns = ["timestamp", "open", "high", "low", "close", "volume"]
    missing = [column for column in required_columns if column not in frame.columns]
    if missing:
        raise RuntimeError(f"Kolom OHLCV tidak tersedia: {', '.join(missing)}")

    for column in required_columns:
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    frame = frame.dropna(subset=required_columns)
    frame = frame.replace([np.inf, -np.inf], np.nan).dropna(subset=required_columns)
    frame = frame[frame["timestamp"] > 0]
    frame = frame.sort_values("timestamp").drop_duplicates("timestamp", keep="last")
    frame = frame.tail(CANDLE_LIMIT).reset_index(drop=True)

    if len(frame) < MIN_CANDLES:
        raise RuntimeError(
            f"Data candle tidak mencukupi: tersedia {len(frame)}, minimal {MIN_CANDLES}."
        )
    if (frame[["open", "high", "low", "close"]] <= 0).any().any():
        raise RuntimeError("Ditemukan harga candle nol atau negatif.")
    frame["candle_time"] = pd.to_datetime(frame["timestamp"], unit="s", utc=True).dt.tz_convert("Asia/Jakarta")
    return frame
