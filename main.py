import asyncio
import html
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from ai_service import ask_market_assistant
from config import TELEGRAM_BOT_TOKEN
from indodax_service import fetch_ohlcv_5m, fetch_realtime_ticker
from technical_analysis import compute_indicators, log_analysis_to_csv

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=logging.INFO,
)
LOGGER = logging.getLogger("btcidr_bot")
WIB = ZoneInfo("Asia/Jakarta")
AUTO_JOB_NAME = "btcidr_auto_monitor"
ANALYSIS_LOCK = asyncio.Lock()
LAST_MARKET_CONTEXT = "Belum ada analisis pasar yang berhasil dijalankan."


def rupiah(value: float) -> str:
    return f"Rp{value:,.0f}".replace(",", ".")


def signed_score(score: int) -> str:
    return f"+{score}" if score > 0 else str(score)


def _format_report(ticker: dict, analysis: dict) -> str:
    indicators = analysis["indicators"]
    spread = ticker["sell"] - ticker["buy"]
    spread_pct = (spread / ticker["buy"] * 100.0) if ticker["buy"] > 0 else 0.0
    lines = [
        "<b>ANALISIS TEKNIKAL BTC/IDR</b>",
        "<i>Indodax | Timeframe 5 menit | Data publik</i>",
        "---",
        f"<b>Timestamp WIB:</b> {ticker['server_time'].strftime('%d-%m-%Y %H:%M:%S')}",
        f"<b>Waktu candle:</b> {analysis['candle_time'].strftime('%d-%m-%Y %H:%M:%S')}",
        f"<b>Harga terakhir:</b> <code>{rupiah(ticker['last'])}</code>",
        f"<b>High / Low:</b> {rupiah(ticker['high'])} / {rupiah(ticker['low'])}",
        f"<b>Bid / Ask:</b> {rupiah(ticker['buy'])} / {rupiah(ticker['sell'])}",
        f"<b>Spread:</b> {rupiah(spread)} ({spread_pct:.4f}%)",
        f"<b>Volume BTC:</b> {ticker['vol_btc']:,.8f}",
        f"<b>Volume IDR:</b> {rupiah(ticker['vol_idr'])}",
        "---",
        "<b>RINCIAN INDIKATOR</b>",
        (
            f"<b>1. RSI (14):</b> {indicators['rsi']['value']:.2f}\n"
            f"Aturan: {html.escape(indicators['rsi']['rule'])}\n"
            f"Status: <b>{indicators['rsi']['status']}</b> | Skor: <code>{signed_score(indicators['rsi']['score'])}</code>"
        ),
        (
            f"<b>2. MACD (12, 26, 9):</b> Histogram {indicators['macd']['value']:.2f}\n"
            f"Ambang: +/- {indicators['macd']['threshold']:.2f}\n"
            f"Aturan: {html.escape(indicators['macd']['rule'])}\n"
            f"Status: <b>{indicators['macd']['status']}</b> | Skor: <code>{signed_score(indicators['macd']['score'])}</code>"
        ),
        (
            f"<b>3. Bollinger Bands (20, 2):</b>\n"
            f"Lower: {rupiah(indicators['bollinger']['lower'])}\n"
            f"Middle: {rupiah(indicators['bollinger']['middle'])}\n"
            f"Upper: {rupiah(indicators['bollinger']['upper'])}\n"
            f"Aturan: {html.escape(indicators['bollinger']['rule'])}\n"
            f"Status: <b>{indicators['bollinger']['status']}</b> | Skor: <code>{signed_score(indicators['bollinger']['score'])}</code>"
        ),
        (
            f"<b>4. EMA Crossover (9, 21):</b>\n"
            f"EMA 9: {rupiah(indicators['ema']['ema9'])}\n"
            f"EMA 21: {rupiah(indicators['ema']['ema21'])}\n"
            f"Selisih: {indicators['ema']['difference_pct']:+.4f}%\n"
            f"Aturan: {html.escape(indicators['ema']['rule'])}\n"
            f"Status: <b>{indicators['ema']['status']}</b> | Skor: <code>{signed_score(indicators['ema']['score'])}</code>"
        ),
        (
            f"<b>5. Stochastic (14, 3, 3):</b> %K {indicators['stochastic']['k']:.2f} | %D {indicators['stochastic']['d']:.2f}\n"
            f"Aturan: {html.escape(indicators['stochastic']['rule'])}\n"
            f"Status: <b>{indicators['stochastic']['status']}</b> | Skor: <code>{signed_score(indicators['stochastic']['score'])}</code>"
        ),
        "---",
        f"<b>TOTAL SKOR:</b> <code>{signed_score(analysis['total_score'])}/5</code>",
        f"<b>KESIMPULAN:</b> <b>{analysis['conclusion']}</b>",
        "---",
        "<i>Sinyal bersifat indikatif, bukan kepastian. Bukan nasihat keuangan. Gunakan stop-loss, ukuran posisi yang terukur, dan pertimbangkan biaya serta slippage.</i>",
    ]
    return "\n\n".join(lines)


async def build_market_report() -> tuple[str, str]:
    async with ANALYSIS_LOCK:
        ticker, candles = await asyncio.gather(
            asyncio.to_thread(fetch_realtime_ticker),
            asyncio.to_thread(fetch_ohlcv_5m),
        )
        analysis = await asyncio.to_thread(compute_indicators, candles)
        await asyncio.to_thread(log_analysis_to_csv, ticker, analysis)
        report = _format_report(ticker, analysis)
        context = (
            f"Pair: BTC/IDR Indodax\nTimeframe: 5 menit\n"
            f"Timestamp ticker WIB: {ticker['server_time']}\n"
            f"Waktu candle terakhir WIB: {analysis['candle_time']}\n"
            f"Harga terakhir ticker: {ticker['last']}\n"
            f"High: {ticker['high']}; Low: {ticker['low']}; Bid: {ticker['buy']}; Ask: {ticker['sell']}\n"
            f"Volume BTC: {ticker['vol_btc']}; Volume IDR: {ticker['vol_idr']}\n"
            f"Spread IDR: {ticker['sell'] - ticker['buy']}\n"
            f"Indikator: {analysis['indicators']}\n"
            f"Total skor: {analysis['total_score']}; Kesimpulan: {analysis['conclusion']}\n"
            "Aturan skor: +1 beli, 0 sideways, -1 jual. Ini analisis teknikal, bukan prediksi pasti."
        )
        return report, context


async def send_analysis(chat_id: int, context: ContextTypes.DEFAULT_TYPE) -> None:
    global LAST_MARKET_CONTEXT
    try:
        report, market_context = await build_market_report()
        LAST_MARKET_CONTEXT = market_context
        await context.bot.send_message(
            chat_id=chat_id,
            text=report,
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )
    except Exception as exc:
        LOGGER.exception("Gagal membuat laporan analisis: %s", exc)
        await context.bot.send_message(
            chat_id=chat_id,
            text=f"Gagal mengambil atau menghitung data pasar: {html.escape(str(exc))}",
            parse_mode=ParseMode.HTML,
        )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    keyboard = [
        [InlineKeyboardButton("Cek Analisis BTC Sekarang", callback_data="analysis")],
        [InlineKeyboardButton("Aktifkan/Matikan Auto-Monitor (5 Menit)", callback_data="toggle_auto")],
        [InlineKeyboardButton("Panduan Parameter Indikator", callback_data="guide")],
    ]
    text = (
        "<b>BTC/IDR Technical Analysis Bot</b>\n"
        "Sistem pemantauan teknikal BTC/IDR pada bursa Indodax menggunakan candle 5 menit.\n\n"
        "Gunakan tombol di bawah atau perintah /analisis, /auto_on, dan /auto_off.\n"
        "Bot hanya menghasilkan analisis, tidak mengeksekusi transaksi."
    )
    await update.effective_message.reply_text(
        text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML
    )


async def analysis_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text("Mengambil data BTC/IDR dan menghitung indikator...")
    await send_analysis(update.effective_chat.id, context)


async def auto_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = context.job.chat_id
    await send_analysis(chat_id, context)


def _auto_is_on(context: ContextTypes.DEFAULT_TYPE, chat_id: int) -> bool:
    return context.job_queue.get_jobs_by_name(f"{AUTO_JOB_NAME}_{chat_id}") != ()


async def auto_on(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = update.effective_chat.id
    job_name = f"{AUTO_JOB_NAME}_{chat_id}"
    if not context.job_queue.get_jobs_by_name(job_name):
        context.job_queue.run_repeating(
            auto_job,
            interval=300,
            first=1,
            chat_id=chat_id,
            name=job_name,
        )
        message = "Auto-monitor aktif. Laporan dikirim setiap 5 menit."
    else:
        message = "Auto-monitor sudah aktif untuk chat ini."
    await update.effective_message.reply_text(message)


async def auto_off(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = update.effective_chat.id
    jobs = context.job_queue.get_jobs_by_name(f"{AUTO_JOB_NAME}_{chat_id}")
    for job in jobs:
        job.schedule_removal()
    await update.effective_message.reply_text(
        "Auto-monitor dimatikan." if jobs else "Auto-monitor sebelumnya tidak aktif."
    )


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    if query.data == "analysis":
        await query.message.reply_text("Mengambil data BTC/IDR dan menghitung indikator...")
        await send_analysis(query.message.chat_id, context)
    elif query.data == "toggle_auto":
        chat_id = query.message.chat_id
        job_name = f"{AUTO_JOB_NAME}_{chat_id}"
        jobs = context.job_queue.get_jobs_by_name(job_name)
        if jobs:
            for job in jobs:
                job.schedule_removal()
            await query.message.reply_text("Auto-monitor dimatikan.")
        else:
            context.job_queue.run_repeating(
                auto_job, interval=300, first=1, chat_id=chat_id, name=job_name
            )
            await query.message.reply_text(
                "Auto-monitor aktif. Laporan dikirim setiap 5 menit."
            )
    elif query.data == "guide":
        guide = (
            "<b>PANDUAN PARAMETER INDIKATOR</b>\n---\n"
            "<b>RSI (14):</b> di bawah 30 = beli; di atas 70 = jual; lainnya sideways.\n\n"
            "<b>MACD (12, 26, 9):</b> histogram dibandingkan ambang 0,01% dari harga penutupan.\n\n"
            "<b>Bollinger Bands (20, 2):</b> harga menyentuh atau melewati lower band = beli; upper band = jual.\n\n"
            "<b>EMA (9, 21):</b> selisih persentase di atas +0,03% = beli; di bawah -0,03% = jual.\n\n"
            "<b>Stochastic (14, 3, 3):</b> %K di bawah 20 dan di atas %D = beli; %K di atas 80 dan di bawah %D = jual.\n\n"
            "Skor agregat >= +3: LAYAK BELI; <= -3: LAYAK JUAL; selain itu SIDEWAYS."
        )
        await query.message.reply_text(guide, parse_mode=ParseMode.HTML)


async def text_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    question = update.effective_message.text.strip()
    if not question:
        return
    await update.effective_message.reply_text("Menganalisis pertanyaan berdasarkan konteks pasar terakhir...")
    answer = await ask_market_assistant(question, LAST_MARKET_CONTEXT)
    safe_answer = html.escape(answer)
    await update.effective_message.reply_text(
        safe_answer, parse_mode=ParseMode.HTML, disable_web_page_preview=True
    )


async def post_init(application: Application) -> None:
    LOGGER.info("Bot BTC/IDR siap menerima perintah.")


def main() -> None:
    if not TELEGRAM_BOT_TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN belum diatur pada file .env.")
    application = (
        Application.builder()
        .token(TELEGRAM_BOT_TOKEN)
        .post_init(post_init)
        .build()
    )
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("analisis", analysis_command))
    application.add_handler(CommandHandler("auto_on", auto_on))
    application.add_handler(CommandHandler("auto_off", auto_off))
    application.add_handler(CallbackQueryHandler(button_handler))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_message))
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
