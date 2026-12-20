import logging
import os
import tempfile

import aiohttp
from dotenv import load_dotenv
from fastapi import HTTPException
from pydub import AudioSegment

from rag import answer_question

load_dotenv()

SARVAM_KEY = os.getenv("SARVAM_KEY")

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setLevel(logging.INFO)
    formatter = logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")
    handler.setFormatter(formatter)
    logger.addHandler(handler)


async def speech_to_text(audio_path, language_code="en-IN"):
    processed_path = None

    try:
        if not audio_path or not os.path.exists(audio_path):
            raise HTTPException(status_code=400, detail="Audio file not found")

        file_size = os.path.getsize(audio_path)
        if file_size == 0:
            raise HTTPException(status_code=400, detail="Empty audio file")

        logger.info(f"Processing audio file: {audio_path} ({file_size} bytes)")

        try:
            sound = AudioSegment.from_file(audio_path)
            sound = sound.set_channels(1).set_frame_rate(16000)

            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as processed_temp:
                processed_path = processed_temp.name
                sound.export(processed_path, format="wav")

        except Exception as e:
            logger.error(f"Audio processing failed: {e}")
            processed_path = audio_path

        data = aiohttp.FormData()

        with open(processed_path, "rb") as f:
            data.add_field("file", f, filename="audio.wav", content_type="audio/wav")
            data.add_field("model", "saarika:v2.5")
            data.add_field("language_code", language_code)

            timeout = aiohttp.ClientTimeout(total=30)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(
                    "https://api.sarvam.ai/speech-to-text",
                    headers={"api-subscription-key": SARVAM_KEY},
                    data=data,
                ) as response:
                    if response.status != 200:
                        error_text = await response.text()
                        logger.error(f"Sarvam STT API error: {response.status} - {error_text}")
                        raise HTTPException(status_code=500, detail=f"STT API error: {response.status}")

                    result = await response.json()
                    transcript = result.get("transcript", "")

                    logger.info(f"STT Result: {transcript}")
                    return {"text": transcript}

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("STT Error")
        raise HTTPException(status_code=500, detail=f"STT failed: {str(e)}")

    finally:
        if processed_path and processed_path != audio_path and os.path.exists(processed_path):
            try:
                os.unlink(processed_path)
            except Exception as e:
                logger.warning(f"Failed to delete temp file {processed_path}: {e}")


async def ask(request):
    try:
        logger.info(f"Asking bot: {request.text}")
        result = await answer_question(request.text)
        answer = result.get("answer") or "I'm sorry, I couldn't find an answer to your question."
        logger.info(f"Bot response: {answer}")
        return {
            "english_query": request.text,
            "answer": answer,
            "translated_answer": answer,
            "sources": result.get("sources", []),
            "blocked": result.get("blocked", False),
        }
    except Exception:
        logger.exception("Ask API Error")
        fallback_answer = "I'm sorry, I encountered an error while processing your question."
        return {
            "english_query": getattr(request, "text", ""),
            "answer": fallback_answer,
            "translated_answer": fallback_answer,
            "sources": [],
            "blocked": False,
        }
