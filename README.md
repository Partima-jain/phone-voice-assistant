# phone-voice-assistant
AI Voice Bot with Twilio Integration
Quick Start
1. Install Dependencies
bashpip install -r requirements.txt
2. Set Up Environment Variables

Required variables:

SARVAM_KEY=
DEEPGRAM_API_KEY=
TARGET_PHONE=
TWILIO_ACCOUNT_SID=
TWILIO_AUTH_TOKEN=
TWILIO_PHONE=
BASE_URL=https://0c7ceda7aaeb.ngrok-free.app
BOT_URL=

This will verify all your configurations and connections.
3. Start the Server
uvicorn main:app --host 0.0.0.0 --port 8000

Port : http://0.0.0.0:8000


POST https://amaxdiamonds.phone.perimattic.dev/api/make_vapi_call - for call through vapi
POST https://amaxdiamonds.phone.perimattic.dev/api/make-web-call - for call through web socket deepgram