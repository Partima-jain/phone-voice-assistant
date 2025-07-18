import os
from twilio.rest import Client
from dotenv import load_dotenv

load_dotenv()

account_sid = os.getenv("TWILIO_ACCOUNT_SID")
auth_token = os.getenv("TWILIO_AUTH_TOKEN")
twilio_number = os.getenv("TWILIO_PHONE_NUMBER")
ngrok_url = os.getenv("NGROK_URL")

webhook_url = f"{ngrok_url}/twilio/webhook"

client = Client(account_sid, auth_token)

incoming_phone_number = client.incoming_phone_numbers     .list(phone_number=twilio_number)[0]

incoming_phone_number.update(
    voice_url=webhook_url,
    voice_method="POST"
)

print(f"Twilio Voice webhook updated to: {webhook_url}")
