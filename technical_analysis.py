import csv
import os
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pymysql

from config import (
    CSV_LOG_FILE,
    TIDB_DB,
    TIDB_HOST,
    TIDB_PASSWORD,
    TIDB_PORT,
    TIDB_USER,
)

WIB = ZoneInfo("Asia/Jakarta")


def _score_status(score: int) -> str:
    return {1: "BELI", 0: "SIDEWAYS", -1: "JUAL"}[score]


def compute_indicators(df: pd.DataFrame) -> dict:
    required = {"timestamp", "open", "high", "low", "close", "volume"}
    if not isinstance(df, pd.DataFrame) or not required.issubset(df.columns):
        raise TypeError("df harus berupa DataFrame OHLCV dengan kolom lengkap.")
    if len(df) < 35:
        raise ValueError("Minimal 35 candle diperlukan untuk menghitung indikator.")

    data = df.copy()
    for column in ("open", "high", "low", "close", "volume"):
        data[column] = pd.to_numeric(data[column], errors="coerce")
    data = data.replace([np.inf, -np.inf], np.nan).dropna(subset=["high", "low", "close"])
    if len(data) < 35 or (data["close"] <= 0).any():
        raise ValueError("Data candle tidak cukup atau memiliki harga penutupan tidak valid.")

    close = data["close"].astype(float)
    high = data["high"].astype(float)
    low = data["low"].astype(float)
    last_close = float(close.iloc[-1])

    # 1. RSI (14)
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)
    avg_gain = gain.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    avg_loss = loss.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    relative_strength = avg_gain / avg_loss.replace(0.0, np.nan)
    rsi_series = 100.0 - (100.0 / (1.0 + relative_strength))
    rsi_series = rsi_series.where(avg_loss != 0.0, 100.0)
    rsi_series = rsi_series.where(avg_gain != 0.0, 0.0)
    rsi_series = rsi_series.where(~((avg_gain == 0.0) & (avg_loss == 0.0)), 50.0)
    rsi = float(rsi_series.iloc[-1])
    rsi_score = 1 if rsi < 30 else (-1 if rsi > 70 else 0)

    # 2. MACD (12, 26, 9)
    ema12 = close.ewm(span=12, adjust=False, min_periods=12).mean()
    ema26 = close.ewm(span=26, adjust=False, min_periods=26).mean()
    macd_line = ema12 - ema26
    signal_line = macd_line.ewm(span=9, adjust=False, min_periods=9).mean()
    macd_hist = float((macd_line - signal_line).iloc[-1])
    macd_threshold = last_close * 0.0001
    macd_score = 1 if macd_hist > macd_threshold else (-1 if macd_hist < -macd_threshold else 0)

    # 3. Bollinger Bands (20, 2)
    middle_band = close.rolling(window=20, min_periods=20).mean()
    standard_deviation = close.rolling(window=20, min_periods=20).std(ddof=0)
    upper_band = middle_band + (2.0 * standard_deviation)
    lower_band = middle_band - (2.0 * standard_deviation)
    bb_upper = float(upper_band.iloc[-1])
    bb_middle = float(middle_band.iloc[-1])
    bb_lower = float(lower_band.iloc[-1])
    bb_score = 1 if last_close <= bb_lower else (-1 if last_close >= bb_upper else 0)

    # 4. EMA Crossover (9, 21)
    ema9_value = float(close.ewm(span=9, adjust=False, min_periods=9).mean().iloc[-1])
    ema21_value = float(close.ewm(span=21, adjust=False, min_periods=21).mean().iloc[-1])
    ema_difference_pct = ((ema9_value - ema21_value) / ema21_value * 100.0) if ema21_value else 0.0
    ema_score = 1 if ema_difference_pct > 0.03 else (-1 if ema_difference_pct < -0.03 else 0)

    # 5. Stochastic Oscillator (14, 3, 3)
    lowest_low = low.rolling(window=14, min_periods=14).min()
    highest_high = high.rolling(window=14, min_periods=14).max()
    price_range = (highest_high - lowest_low).replace(0.0, np.nan)
    raw_k_series = ((close - lowest_low) / price_range) * 100.0
    raw_k_series = raw_k_series.where(price_range.notna(), 50.0).fillna(50.0)
    smoothed_k_series = raw_k_series.rolling(window=3, min_periods=3).mean()
    percent_d_series = smoothed_k_series.rolling(window=3, min_periods=3).mean()
    percent_k = float(smoothed_k_series.iloc[-1])
    percent_d = float(percent_d_series.iloc[-1])
    if not np.isfinite(percent_k):
        percent_k = 50.0
    if not np.isfinite(percent_d):
        percent_d = 50.0
    stochastic_score = 1 if percent_k < 20 and percent_k > percent_d else (
        -1 if percent_k > 80 and percent_k < percent_d else 0
    )

    candle_timestamp = int(data["timestamp"].iloc[-1])
    candle_time = datetime.fromtimestamp(candle_timestamp, tz=ZoneInfo("UTC")).astimezone(WIB)
    indicators = {
        "rsi": {
            "value": rsi,
            "score": rsi_score,
            "status": _score_status(rsi_score),
            "rule": "< 30 BELI; > 70 JUAL; selain itu SIDEWAYS",
        },
        "macd": {
            "value": macd_hist,
            "threshold": macd_threshold,
            "score": macd_score,
            "status": _score_status(macd_score),
            "rule": "Histogram > close x 0,0001 BELI; < -threshold JUAL",
        },
        "bollinger": {
            "lower": bb_lower,
            "middle": bb_middle,
            "upper": bb_upper,
            "score": bb_score,
            "status": _score_status(bb_score),
            "rule": "Close <= lower BELI; close >= upper JUAL; di antaranya SIDEWAYS",
        },
        "ema": {
            "ema9": ema9_value,
            "ema21": ema21_value,
            "difference_pct": ema_difference_pct,
            "score": ema_score,
            "status": _score_status(ema_score),
            "rule": "Selisih EMA9/EMA21 > +0,03% BELI; < -0,03% JUAL",
        },
        "stochastic": {
            "k": percent_k,
            "d": percent_d,
            "score": stochastic_score,
            "status": _score_status(stochastic_score),
            "rule": "%K < 20 dan %K > %D BELI; %K > 80 dan %K < %D JUAL",
        },
    }
    total_score = int(sum(item["score"] for item in indicators.values()))
    conclusion = "LAYAK BELI" if total_score >= 3 else (
        "LAYAK JUAL" if total_score <= -3 else "SIDEWAYS"
    )
    return {
        "candle_time": candle_time,
        "close": last_close,
        "indicators": indicators,
        "total_score": total_score,
        "conclusion": conclusion,
    }


def log_analysis_to_csv(ticker: dict, analysis: dict) -> None:
    if not isinstance(ticker, dict) or not isinstance(analysis, dict):
        raise TypeError("ticker dan analysis harus berupa dictionary.")
    values = analysis["indicators"]
    row = {
        "timestamp_wib": datetime.now(WIB).isoformat(timespec="seconds"),
        "candle_time_wib": analysis["candle_time"].isoformat(timespec="seconds"),
        "price_idr": analysis["close"],
        "ticker_high": ticker["high"],
        "ticker_low": ticker["low"],
        "ticker_bid": ticker["buy"],
        "ticker_ask": ticker["sell"],
        "ticker_volume_btc": ticker["vol_btc"],
        "ticker_volume_idr": ticker["vol_idr"],
        "rsi": values["rsi"]["value"],
        "rsi_score": values["rsi"]["score"],
        "macd_histogram": values["macd"]["value"],
        "macd_score": values["macd"]["score"],
        "bollinger_lower": values["bollinger"]["lower"],
        "bollinger_middle": values["bollinger"]["middle"],
        "bollinger_upper": values["bollinger"]["upper"],
        "bollinger_score": values["bollinger"]["score"],
        "ema9": values["ema"]["ema9"],
        "ema21": values["ema"]["ema21"],
        "ema_difference_pct": values["ema"]["difference_pct"],
        "ema_score": values["ema"]["score"],
        "stochastic_k": values["stochastic"]["k"],
        "stochastic_d": values["stochastic"]["d"],
        "stochastic_score": values["stochastic"]["score"],
        "total_score": analysis["total_score"],
        "conclusion": analysis["conclusion"],
    }

    if TIDB_HOST and TIDB_USER and TIDB_PASSWORD:
        conn = pymysql.connect(
            host=TIDB_HOST,
            port=TIDB_PORT,
            user=TIDB_USER,
            password=TIDB_PASSWORD,
            database=TIDB_DB,
            ssl={"ssl": {}},
            connect_timeout=10,
        )
        try:
            columns = ", ".join(row.keys())
            placeholders = ", ".join(["%s"] * len(row))
            sql = f"INSERT INTO log_analisis ({columns}) VALUES ({placeholders})"
            with conn.cursor() as cursor:
                cursor.execute(sql, list(row.values()))
            conn.commit()
        finally:
            conn.close()
        return

    file_exists = os.path.isfile(CSV_LOG_FILE) and os.path.getsize(CSV_LOG_FILE) > 0
    with open(CSV_LOG_FILE, "a", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=list(row.keys()))
        if not file_exists:
            writer.writeheader()
        writer.writerow(row)