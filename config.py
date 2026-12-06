import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()

INDODAX_TICKER_URL = "https://indodax.com/api/ticker/btcidr"
INDODAX_OHLCV_URL = "https://indodax.com/tradingview/history_v2"

TIMEFRAME = "5"
CANDLE_LIMIT = 150
CSV_LOG_FILE = str(BASE_DIR / "log_analisis.csv")

REQUEST_TIMEOUT = (5, 15)
API_MIN_INTERVAL_SECONDS = 1.0
MIN_CANDLES = 35
WIB_OFFSET_HOURS = 7
PAIR_SYMBOL = "BTCIDR"
