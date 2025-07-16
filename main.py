import os
from fastapi import FastAPI, Request, UploadFile
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from datetime import datetime
import aiohttp
from aiohttp import BasicAuth
from pydantic import BaseModel
from sts import speech_to_text, ask
import asyncio
import tempfile
from urllib.parse import urljoin
import logging
from call_twilio import router as twilio_router
from call_vapi import router as vapi_router

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI()
app.include_router(twilio_router)
app.include_router(vapi_router)

app.mount("/static", StaticFiles(directory="static"), name="static")
os.makedirs("static", exist_ok=True)

session = None

TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN")
BASE_URL = os.getenv("BASE_URL")

class AskRequest(BaseModel):
    text: str
    input_language_code: str = "en-IN"
    target_language_code: str = "en-IN"

@app.on_event("startup")
async def startup():
    global session
    session = aiohttp.ClientSession()
    logger.info("Application started successfully")

@app.on_event("shutdown")
async def shutdown():
    if session:
        await session.close()
        logger.info("Session closed")

@app.post("/twilio/voice")
async def voice_handler(request: Request):
    try:
        logger.info("Voice handler called")
        return PlainTextResponse(f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say>Hi! I'm your assistant. Please feel free to ask any question</Say>
    <Record 
        action="{BASE_URL}/twilio/recording" 
        method="POST"
        maxLength="30"
        playBeep="false"
        timeout="2"
        finishOnKey="#"
        recordingStatusCallback="{BASE_URL}/twilio/recording_ready"
        recordingStatusCallbackMethod="POST"
    />
</Response>
""", media_type="application/xml")
    except Exception as e:
        logger.error(f"Error in voice handler: {e}")
        return PlainTextResponse("""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say>I'm sorry, there was an error starting the call. Please try again.</Say>
    <Hangup/>
</Response>
""", media_type="application/xml")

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
            return create_error_response("No recording received. Please try again.")

        result = await process_recording_with_retry(recording_url, call_sid)

        if result["success"]:
            if "twilio_say" in result:
                return PlainTextResponse(f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say voice="Polly.Joanna">{result["twilio_say"]}</Say>
    <Record 
        action="{BASE_URL}/twilio/recording" 
        method="POST"
        maxLength="30"
        playBeep="false"
        timeout="2"
        finishOnKey="#"
        recordingStatusCallback="{BASE_URL}/twilio/recording_ready"
        recordingStatusCallbackMethod="POST"
    />
</Response>
""", media_type="application/xml")
        else:
            logger.error(f"Failed to process recording: {result.get('error', 'Unknown error')}")
            return create_error_response("I'm sorry, I didn't get that. can you repeat.")

    except Exception as e:
        logger.exception(f"Exception in recording handler: {e}")
        return create_error_response("I'm sorry, I didn't get that. can you repeat")

def create_error_response(message: str) -> PlainTextResponse:
    return PlainTextResponse(f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
    <Say>{message}</Say>
    <Record 
        action="{BASE_URL}/twilio/recording" 
        method="POST"
        maxLength="30"
        playBeep="false"
        timeout="2"
        finishOnKey="#"
        recordingStatusCallback="{BASE_URL}/twilio/recording_ready"
        recordingStatusCallbackMethod="POST"
    />
</Response>
""", media_type="application/xml")

async def process_recording_with_retry(recording_url, call_sid, max_attempts=3):
    for attempt in range(1, max_attempts + 1):
        try:
            logger.info(f"Attempt {attempt} to download recording")

            if not recording_url.endswith(('.wav', '.mp3')):
                recording_url_with_ext = recording_url + ".wav"
            else:
                recording_url_with_ext = recording_url

            auth = BasicAuth(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)
            timeout = aiohttp.ClientTimeout(total=20)

            async with session.get(recording_url_with_ext, auth=auth, timeout=timeout) as res:
                logger.info(f"HTTP response status: {res.status}")

                if res.status == 200:
                    audio_data = await res.read()

                    if len(audio_data) == 0:
                        logger.warning(f"Attempt {attempt}: Empty audio data")
                        if attempt < max_attempts:
                            await asyncio.sleep(2)
                            continue
                        else:
                            return {"success": False, "error": "Empty audio data"}

                    logger.info(f"Downloaded {len(audio_data)} bytes of audio data")

                    try:
                        result = await process_audio_data(audio_data, call_sid)
                        return result
                    except Exception as e:
                        logger.error(f"Error processing audio: {e}")
                        if attempt < max_attempts:
                            await asyncio.sleep(2)
                            continue
                        else:
                            return {"success": False, "error": str(e)}

                elif res.status == 404:
                    logger.warning("Recording not found (404)")
                    if attempt < max_attempts:
                        await asyncio.sleep(3)
                        continue
                    else:
                        return {"success": False, "error": "Recording not found"}

                else:
                    logger.warning(f"HTTP error {res.status}")
                    if attempt < max_attempts:
                        await asyncio.sleep(2)
                        continue
                    else:
                        return {"success": False, "error": f"HTTP {res.status}"}

        except asyncio.TimeoutError:
            logger.warning("Timeout occurred")
            if attempt < max_attempts:
                await asyncio.sleep(2)
                continue
            else:
                return {"success": False, "error": "Timeout"}

        except Exception as e:
            logger.error(f"Attempt {attempt} failed: {e}")
            if attempt < max_attempts:
                await asyncio.sleep(2)
                continue
            else:
                return {"success": False, "error": str(e)}

    return {"success": False, "error": "Max attempts exceeded"}

async def process_audio_data(audio_data, call_sid):
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    input_path = f"static/input_{call_sid}_{timestamp}.wav"

    try:
        with open(input_path, "wb") as f:
            f.write(audio_data)

        logger.info(f"Audio saved to: {input_path}")

        with open(input_path, "rb") as f:
            class AudioFile:
                def __init__(self, file_data, filename):
                    self.file = file_data
                    self.filename = filename
                async def read(self):
                    return self.file.read()

            audio_file = AudioFile(f, input_path)
            stt_result = await speech_to_text(audio_file)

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

@app.get("/health")
async def health_check():
    return {
        "status": "healthy", 
        "timestamp": datetime.now().isoformat(),
        "session_active": session is not None
    }

@app.get("/test")
async def test_endpoint():
    return {
        "message": "Voice bot is running",
        "base_url": BASE_URL,
        "twilio_configured": bool(TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN),
        "timestamp": datetime.now().isoformat(),
        "session_active": session is not None
    }

@app.exception_handler(Exception)
async def general_exception_handler(request: Request, exc: Exception):
    logger.exception(f"Unhandled exception: {exc}")
    return PlainTextResponse("Internal Server Error", status_code=500)
