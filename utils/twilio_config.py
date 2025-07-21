# utils/twilio_config.py (create this file)
import os
from twilio.rest import Client
from dotenv import load_dotenv


load_dotenv()

def update_twilio_webhook():
    account_sid = os.getenv("TWILIO_ACCOUNT_SID")
    auth_token = os.getenv("TWILIO_AUTH_TOKEN")
    twilio_number = os.getenv("TWILIO_PHONE_NUMBER")
    base_url = os.getenv("BASE_URL")

    webhook_url = f"{base_url}/twilio/webhook"

    client = Client(account_sid, auth_token)
    incoming_numbers = client.incoming_phone_numbers.list(phone_number=twilio_number)
    
    if not incoming_numbers:
        raise ValueError(f"No Twilio number found for {twilio_number}")
    
    incoming_numbers[0].update(
        voice_url=webhook_url,
        voice_method="POST"
    )
    print(f"Twilio Voice webhook updated to: {webhook_url}")
