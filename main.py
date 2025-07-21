#main.py
import os
from fastapi import FastAPI, Request, WebSocket, HTTPException
from fastapi.responses import PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from datetime import datetime
from pydantic import BaseModel
from urllib.parse import urljoin
import logging
from utils.call_vapi import router as vapi_router
from utils.call_web_deepgram import handle_call
from twilio.rest import Client
from utils.twilio_config import update_twilio_webhook


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI()
app.include_router(vapi_router)

app.mount("/static", StaticFiles(directory="static"), name="static")
os.makedirs("static", exist_ok=True)

session = None

TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID")
TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN")
TWILIO_PHONE_NUMBER = os.getenv("TWILIO_PHONE_NUMBER")
BASE_URL = os.getenv("BASE_URL","https://demo.phone.perimattic.dev/api")

client = Client(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN)

@app.on_event("startup")
async def configure_twilio():
    try:
        update_twilio_webhook()
    except Exception as e:
        logger.error(f"Failed to configure Twilio webhook: {e}")
    
@app.post("/twilio/webhook")
async def twilio_webhook(request: Request):
    
    websocket_url = BASE_URL.replace("https", "wss").replace("http", "ws") + "/twilio/stream"

    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <Response>
        <Say voice="alice">Welcome to your AI assistant. Please speak after the beep.</Say>
        <Connect>
            <Stream url="{websocket_url}" />
        </Connect>
    </Response>"""

    return Response(content=twiml.strip(), media_type="text/xml")


@app.websocket("/twilio/stream")
async def stream_handler(websocket: WebSocket):
    logger.info("WebSocket connection established")
    await handle_call(websocket)

class CallRequest(BaseModel):
    phone_number: str

@app.post("/make-web-call")
def make_call(request: CallRequest):
    try:
        call = client.calls.create(
            to=request.phone_number,
            from_=TWILIO_PHONE_NUMBER,
            url=f"{BASE_URL}/twilio/webhook"
        )
        return {"status": "success", "call_sid": call.sid}
    except Exception as e:
        logger.exception("Call initiation failed")
        raise HTTPException(status_code=500, detail=str(e))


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
