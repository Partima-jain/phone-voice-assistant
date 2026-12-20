import asyncio
import logging
import os
import tempfile
from datetime import datetime
from xml.sax.saxutils import escape

import aiohttp
from aiohttp import BasicAuth
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from call_twilio import router as twilio_router
from rag import ensure_index, index_ready
from sts import ask, speech_to_text

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI()
app.include_router(twilio_router)

session = None

TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN")
BASE_URL = (os.getenv("BASE_URL") or "").rstrip("/")


class AskRequest(BaseModel):
    text: str
    input_language_code: str = "en-IN"
    target_language_code: str = "en-IN"


@app.on_event("startup")
async def startup():
    global session
    session = aiohttp.ClientSession()
    try:
        await ensure_index()
    except Exception as e:
        logger.error(f"RAG index not ready: {e}")
    logger.info("Application started successfully")


@app.on_event("shutdown")
async def shutdown():
    if session:
        await session.close()
        logger.info("Session closed")


def record_twiml(message, voice=None):
    say_open = f'<Say voice="{voice}">' if voice else "<Say>"
    return PlainTextResponse(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    {say_open}{escape(message)}</Say>
    <Record
        action="{BASE_URL}/twilio/recording"
        method="POST"
        maxLength="30"
        playBeep="false"
        timeout="3"
        finishOnKey="#"
        recordingStatusCallback="{BASE_URL}/twilio/recording_ready"
        recordingStatusCallbackMethod="POST"
    />
</Response>
""",
        media_type="application/xml",
    )


@app.post("/twilio/voice")
async def voice_handler(request: Request):
    try:
        logger.info("Voice handler called")
        return record_twiml("Hi, you've reached Amax Diamonds. You can ask about store hours, orders, returns, or appointments.")
    except Exception as e:
        logger.error(f"Error in voice handler: {e}")
        return PlainTextResponse(
            """<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say>I'm sorry, there was an error starting the call. Please try again.</Say>
    <Hangup/>
</Response>
""",
            media_type="application/xml",
        )


@app.post("/twilio/recording")
async def recording_handler(request: Request):
    try:
        form = await request.form()
        recording_url = form.get("RecordingUrl")
        call_sid = form.get("CallSid")

        logger.info(f"Recording handler called for Call SID: {call_sid}")
        logger.info(f"Recording URL: {recording_url}")

        if not recording_url:
            logger.warning("No recording URL received")
            return record_twiml("No recording received. Please try again.")

        result = await process_recording_with_retry(recording_url, call_sid)

        if result["success"]:
            return record_twiml(result["twilio_say"], voice="Polly.Joanna")

        logger.error(f"Failed to process recording: {result.get('error', 'Unknown error')}")
        return record_twiml("I'm sorry, I didn't get that. can you repeat.")

    except Exception as e:
        logger.exception(f"Exception in recording handler: {e}")
        return record_twiml("I'm sorry, I didn't get that. can you repeat")


async def process_recording_with_retry(recording_url, call_sid, max_attempts=3):
    if not recording_url.endswith((".wav", ".mp3")):
        recording_url = recording_url + ".wav"

    auth = BasicAuth(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)
    timeout = aiohttp.ClientTimeout(total=20)

    for attempt in range(1, max_attempts + 1):
        try:
            logger.info(f"Attempt {attempt} to download recording")

            async with session.get(recording_url, auth=auth, timeout=timeout) as res:
                logger.info(f"HTTP response status: {res.status}")

                if res.status == 200:
                    audio_data = await res.read()

                    if len(audio_data) == 0:
                        logger.warning(f"Attempt {attempt}: Empty audio data")
                        if attempt < max_attempts:
                            await asyncio.sleep(2)
                            continue
                        return {"success": False, "error": "Empty audio data"}

                    logger.info(f"Downloaded {len(audio_data)} bytes of audio data")

                    try:
                        return await process_audio_data(audio_data, call_sid)
                    except Exception as e:
                        logger.error(f"Error processing audio: {e}")
                        if attempt < max_attempts:
                            await asyncio.sleep(2)
                            continue
                        return {"success": False, "error": str(e)}

                if res.status == 404:
                    logger.warning("Recording not found (404)")
                    if attempt < max_attempts:
                        await asyncio.sleep(3)
                        continue
                    return {"success": False, "error": "Recording not found"}

                logger.warning(f"HTTP error {res.status}")
                if attempt < max_attempts:
                    await asyncio.sleep(2)
                    continue
                return {"success": False, "error": f"HTTP {res.status}"}

        except asyncio.TimeoutError:
            logger.warning("Timeout occurred")
            if attempt < max_attempts:
                await asyncio.sleep(2)
                continue
            return {"success": False, "error": "Timeout"}

        except Exception as e:
            logger.error(f"Attempt {attempt} failed: {e}")
            if attempt < max_attempts:
                await asyncio.sleep(2)
                continue
            return {"success": False, "error": str(e)}

    return {"success": False, "error": "Max attempts exceeded"}


async def process_audio_data(audio_data, call_sid):
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    fd, input_path = tempfile.mkstemp(prefix=f"input_{call_sid}_{timestamp}_", suffix=".wav")

    try:
        with os.fdopen(fd, "wb") as f:
            f.write(audio_data)

        logger.info(f"Audio saved to: {input_path}")

        stt_result = await speech_to_text(input_path)
        logger.info(f"STT Result: {stt_result}")

        if not stt_result.get("text") or stt_result["text"].strip() == "":
            logger.warning("No text extracted from audio")
            return {"success": False, "error": "No speech detected"}

        ask_result = await ask(AskRequest(text=stt_result["text"]))
        answer = ask_result.get("translated_answer") or ask_result.get("answer") or "Sorry, I couldn't find an answer."

        logger.info(f"Bot Answer: {answer}")
        return {"success": True, "twilio_say": answer}

    except Exception as e:
        logger.exception("Error in process_audio_data")
        return {"success": False, "error": str(e)}
    finally:
        try:
            if os.path.exists(input_path):
                os.remove(input_path)
        except Exception as e:
            logger.warning(f"Failed to delete input file: {e}")


@app.post("/twilio/recording_ready")
async def recording_ready(request: Request):
    try:
        form = await request.form()
        recording_url = form.get("RecordingUrl")
        call_sid = form.get("CallSid")
        recording_status = form.get("RecordingStatus")

        logger.info(f"Recording ready callback for Call SID: {call_sid}")
        logger.info(f"Recording Status: {recording_status}")
        logger.info(f"Recording URL: {recording_url}")

        return PlainTextResponse("OK", status_code=200)

    except Exception as e:
        logger.error(f"Error in recording_ready: {e}")
        return PlainTextResponse("ERROR", status_code=500)


@app.post("/twilio/status")
async def call_status(request: Request):
    form = await request.form()
    logger.info(f"Call status for {form.get('CallSid')}: {form.get('CallStatus')}")
    return PlainTextResponse("OK", status_code=200)


@app.post("/ask")
async def ask_endpoint(payload: AskRequest):
    result = await ask(payload)
    return {
        "question": payload.text,
        "answer": result.get("answer"),
        "sources": result.get("sources", []),
        "blocked": result.get("blocked", False),
    }


@app.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "timestamp": datetime.now().isoformat(),
        "session_active": session is not None,
        "rag_ready": index_ready(),
    }


@app.get("/test")
async def test_endpoint():
    return {
        "message": "Voice bot is running",
        "base_url": BASE_URL,
        "twilio_configured": bool(TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN),
        "rag_ready": index_ready(),
        "timestamp": datetime.now().isoformat(),
        "session_active": session is not None,
    }


@app.exception_handler(Exception)
async def general_exception_handler(request: Request, exc: Exception):
    logger.exception(f"Unhandled exception: {exc}")
    return PlainTextResponse("Internal Server Error", status_code=500)
