import asyncio
import logging

from google import genai
from google.genai import types

from config import GEMINI_API_KEY

LOGGER = logging.getLogger(__name__)
MODEL_NAME = "gemini-2.5-flash"
SYSTEM_INSTRUCTION = (
    "Anda adalah asisten analisis pasar aset kripto untuk keperluan akademik. "
    "Jawab dalam Bahasa Indonesia secara objektif, ringkas, dan berbasis konteks "
    "data BTC/IDR timeframe 5 menit serta lima indikator teknikal yang diberikan. "
    "Jangan mengarang harga, indikator, atau data yang tidak tersedia. "
    "Bedakan fakta data, interpretasi indikator, dan ketidakpastian pasar. "
    "Jangan menjanjikan keuntungan atau menyebut sinyal sebagai kepastian. "
    "Jangan gunakan emoji atau emoticon. Sertakan disclaimer singkat bahwa "
    "analisis bukan nasihat keuangan dan keputusan tetap memerlukan manajemen risiko."
)


def _generate_answer(user_question: str, market_context: str) -> str:
    if not GEMINI_API_KEY:
        return (
            "Layanan asisten AI belum dikonfigurasi. Isi GEMINI_API_KEY pada file .env. "
            "Analisis indikator tetap dapat digunakan tanpa layanan AI."
        )
    client = genai.Client(api_key=GEMINI_API_KEY)
    prompt = (
        "KONTEKS PASAR TERKINI:\n"
        f"{market_context}\n\n"
        "PERTANYAAN PENGGUNA:\n"
        f"{user_question}"
    )
    try:
        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_INSTRUCTION,
                temperature=0.2,
                max_output_tokens=700,
            ),
        )
        answer = (response.text or "").strip()
        return answer or "Model AI tidak menghasilkan jawaban teks. Silakan coba kembali."
    except Exception as exc:
        LOGGER.exception("Permintaan Gemini gagal: %s", exc)
        return "Asisten AI sedang tidak dapat diakses. Silakan coba kembali beberapa saat lagi."


async def ask_market_assistant(user_question: str, market_context: str) -> str:
    if not isinstance(user_question, str) or not user_question.strip():
        raise ValueError("Pertanyaan pengguna tidak boleh kosong.")
    if not isinstance(market_context, str):
        raise TypeError("market_context harus berupa string.")
    return await asyncio.to_thread(_generate_answer, user_question.strip(), market_context)
