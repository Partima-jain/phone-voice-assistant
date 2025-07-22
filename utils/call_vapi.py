# call_vapi.py
from fastapi import APIRouter
from pydantic import BaseModel
from fastapi.responses import JSONResponse
import os
import requests
from dotenv import load_dotenv

load_dotenv()
router = APIRouter()

VAPI_API_KEY = os.getenv("VAPI_API_KEY")
VAPI_ASSISTANT_ID = os.getenv("VAPI_ASSISTANT_ID")
VAPI_PHONE_NUMBER_ID = os.getenv("VAPI_PHONE_NUMBER_ID")
print("Vapi api key",VAPI_API_KEY)
print(VAPI_ASSISTANT_ID)
HEADERS = {
    "Authorization": f"Bearer {VAPI_API_KEY}",
    "Content-Type": "application/json"
}

class VapiCallRequest(BaseModel):
    phone_number: str

@router.post("/make_vapi_call")
async def make_vapi_call(request: VapiCallRequest):
    phone_number = request.phone_number

    payload = {
        "assistantId": VAPI_ASSISTANT_ID,
        "phoneNumberId": VAPI_PHONE_NUMBER_ID,
        "customer": {
            "number": phone_number
        }
    }

    try:
        res = requests.post("https://api.vapi.ai/call", headers=HEADERS, json=payload)

        if res.status_code == 201:
            return JSONResponse(content={"success": True, "response": res.json()}, status_code=201)
        else:
            return JSONResponse(content={"error": res.text}, status_code=res.status_code)

    except Exception as e:
        return JSONResponse(content={"error": str(e)}, status_code=500)
