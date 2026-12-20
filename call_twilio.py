import logging
import os

from dotenv import load_dotenv
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from twilio.rest import Client

load_dotenv()

logger = logging.getLogger(__name__)
router = APIRouter()

account_sid = os.getenv("TWILIO_ACCOUNT_SID")
auth_token = os.getenv("TWILIO_AUTH_TOKEN")
twilio_phone = os.getenv("TWILIO_PHONE")
base_url = (os.getenv("BASE_URL") or "").rstrip("/")


class CallRequest(BaseModel):
    to: str


def get_twilio_client():
    if not account_sid or not auth_token:
        raise HTTPException(status_code=500, detail="Missing required Twilio environment variables")
    return Client(account_sid, auth_token)


@router.post("/make_call")
async def make_call(request: CallRequest):
    if not all([account_sid, auth_token, twilio_phone, base_url]):
        raise HTTPException(status_code=500, detail="Missing required Twilio environment variables")

    try:
        client = get_twilio_client()
        voice_url = f"{base_url}/twilio/voice"
        status_callback_url = f"{base_url}/twilio/status"
        updated = False

        for num in client.incoming_phone_numbers.list():
            if num.phone_number == twilio_phone:
                num.update(
                    voice_url=voice_url,
                    voice_method="POST",
                    status_callback=status_callback_url,
                    status_callback_method="POST",
                )
                updated = True
                break

        if not updated:
            raise HTTPException(status_code=404, detail=f"Twilio phone number {twilio_phone} not found")

        call = client.calls.create(
            to=request.to,
            from_=twilio_phone,
            url=voice_url,
            method="POST",
            timeout=60,
            record=False,
        )

        logger.info(f"Call initiated to {request.to}, sid={call.sid}")

        return {
            "message": f"Call initiated to {request.to}",
            "call_sid": call.sid,
            "status": call.status,
            "direction": call.direction,
            "voice_url": voice_url,
            "status_callback_url": status_callback_url,
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Twilio error while placing call")
        raise HTTPException(status_code=500, detail=f"Twilio error: {str(e)}")
