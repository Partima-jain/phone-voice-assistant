import aiohttp
import os
import tempfile
from datetime import datetime
from fastapi import UploadFile, HTTPException
from fastapi.responses import Response
from pydub import AudioSegment
from dotenv import load_dotenv
import base64
import logging
import asyncio

load_dotenv()
SARVAM_KEY = os.getenv("SARVAM_KEY")
BOT_URL = os.getenv("BOT_ASK_URL", "https://amaxdiamonds.automate.perimattic.dev/api/ask")

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setLevel(logging.INFO)
    formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
    handler.setFormatter(formatter)
    logger.addHandler(handler)

async def speech_to_text(audio: UploadFile, language_code="en-IN"):
    temp_input_path = None
    processed_path = None
    
    try:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as temp_input:
            temp_input_path = temp_input.name
            
            audio_data = await audio.read()
            if len(audio_data) == 0:
                raise HTTPException(status_code=400, detail="Empty audio file")
            
            temp_input.write(audio_data)
        
        logger.info(f"Processing audio file: {temp_input_path} ({len(audio_data)} bytes)")
        
        try:
            sound = AudioSegment.from_file(temp_input_path)
            sound = sound.set_channels(1).set_frame_rate(16000)
            
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as processed_temp:
                processed_path = processed_temp.name
                sound.export(processed_path, format="wav")
                
        except Exception as e:
            logger.error(f"Audio processing failed: {e}")
            processed_path = temp_input_path
        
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
                    data=data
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
        for path in [temp_input_path, processed_path]:
            if path and os.path.exists(path):
                try:
                    os.unlink(path)
                except Exception as e:
                    logger.warning(f"Failed to delete temp file {path}: {e}")


async def ask(request):
    try:
         
        payload = {
            "question": request.text, 
            "url": "https://amaxdiamonds.poc.chatbot.perimattic.dev"
        }
        
        logger.info(f"Asking bot: {request.text}")
        
        timeout = aiohttp.ClientTimeout(total=30)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(BOT_URL, json=payload) as res:
                if res.status != 200:
                    error_text = await res.text()
                    logger.error(f"Bot API error: {res.status} - {error_text}")
                    fallback_answer = "I'm sorry, I'm not sure about this , do u have any other question?."
                    return {
                        "english_query": request.text,
                        "answer": fallback_answer,
                        "translated_answer": fallback_answer
                    }
                
                result = await res.json()
                answer_en = result.get("answer", "I'm sorry, I couldn't find an answer to your question.")
                
                logger.info(f"Bot response: {answer_en}")
                
                return {
                    "english_query": request.text,
                    "answer": answer_en,
                    "translated_answer": answer_en
                }
                
    except Exception as e:
        logger.exception("Ask API Error")
        fallback_answer = "I'm sorry, I encountered an error while processing your question."
        return {
            "english_query": getattr(request, 'text', ''),
            "answer": fallback_answer,
            "translated_answer": fallback_answer
        }
