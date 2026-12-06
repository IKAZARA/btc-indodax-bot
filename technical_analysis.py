import pymysql
from config import CSV_LOG_FILE, TIDB_HOST, TIDB_PORT, TIDB_USER, TIDB_PASSWORD, TIDB_DB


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