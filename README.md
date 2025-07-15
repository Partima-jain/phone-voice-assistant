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
uvicorn app:app --host 0.0.0.0 --port 8000

Port : http://0.0.0.0:8000


POST /twilio/voice - Initial call handler
POST /twilio/recording - Processes recorded audio
POST /twilio/recording_ready - Callback for recording status
GET /health - Health check endpoint
GET /test - Test endpoint for debugging
POST /make_call - for calling any number