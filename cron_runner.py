import asyncio
import os
from telegram import Bot
from telegram.constants import ParseMode
from config import TELEGRAM_BOT_TOKEN
from main import build_market_report

TARGET_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()


async def run_once() -> None:
    if not TELEGRAM_BOT_TOKEN:
        raise RuntimeError("TELEGRAM_BOT_TOKEN belum diset.")
    if not TARGET_CHAT_ID:
        raise RuntimeError("TELEGRAM_CHAT_ID belum diset.")

    report, _ = await build_market_report()
    bot = Bot(token=TELEGRAM_BOT_TOKEN)
    await bot.send_message(
        chat_id=TARGET_CHAT_ID,
        text=f"<b>[CRON MONITOR 5 MENIT]</b>\n{report}",
        parse_mode=ParseMode.HTML,
        disable_web_page_preview=True,
    )
    print("Laporan cron berhasil dikirim ke Telegram dan dicatat ke CSV.")


if __name__ == "__main__":
    asyncio.run(run_once())