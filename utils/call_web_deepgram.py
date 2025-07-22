import os
import json
import base64
import uuid
import asyncio
import aiohttp
import websockets
import audioop
import re
import random
import time
from collections import deque
from dotenv import load_dotenv

load_dotenv()

CARTESIA_API_KEY = os.getenv("CARTESIA_API_KEY")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
DEEPGRAM_API_KEY = os.getenv("DEEPGRAM_API_KEY")

class ConversationContext:
    def __init__(self):
        self.history = []
        self.user_name = None
        self.topic = None
        self.last_response_time = None
        self.conversation_stage = "greeting"
        self.is_speaking = False
        self.is_thinking = False
        self.current_message = ""
        self.interrupted_message = ""
        self.speech_start_time = None
        self.last_user_input_time = None
        self.user_sentiment = "neutral"
        self.conversation_flow = "helping"
        self.silence_threshold = 3.0 
        self.interruption_count = 0
        self.last_clarification_time = None
        self.thinking_start_time = None
        
    def add_interaction(self, user_input, bot_response):
        self.history.append({
            "user": user_input,
            "bot": bot_response,
            "timestamp": time.time(),
            "sentiment": self.analyze_sentiment(user_input)
        })
        if len(self.history) > 8:
            self.history.pop(0)
    
    def analyze_sentiment(self, text):
        positive_words = ['good', 'great', 'excellent', 'perfect', 'amazing', 'wonderful', 'fantastic', 'love', 'like', 'awesome', 'brilliant', 'outstanding', 'superb', 'marvelous', 'incredible', 'fabulous', 'terrific', 'splendid', 'magnificent', 'phenomenal']
        negative_words = ['bad', 'terrible', 'awful', 'horrible', 'hate', 'dislike', 'worst', 'annoying', 'frustrated', 'disappointed', 'upset', 'angry', 'furious', 'disgusted', 'appalled', 'outraged', 'livid', 'irate', 'incensed', 'indignant']
        
        text_lower = text.lower()
        positive_count = sum(1 for word in positive_words if word in text_lower)
        negative_count = sum(1 for word in negative_words if word in text_lower)
        
        if positive_count > negative_count:
            return "positive"
        elif negative_count > positive_count:
            return "negative"
        return "neutral"
    
    def get_context_summary(self):
        if not self.history:
            return ""
        
        recent_context = []
        for interaction in self.history[-3:]:
            recent_context.append(f"User: {interaction['user']}")
            recent_context.append(f"Assistant: {interaction['bot']}")
        
        return "\n".join(recent_context)

    def start_speaking(self, message):
        self.is_speaking = True
        self.is_thinking = False
        self.current_message = message
        self.speech_start_time = time.time()
        self.interrupted_message = ""

    def stop_speaking(self):
        self.is_speaking = False
        self.current_message = ""
        self.interrupted_message = ""
        self.speech_start_time = None

    def start_thinking(self):
        self.is_thinking = True
        self.thinking_start_time = time.time()

    def stop_thinking(self):
        self.is_thinking = False
        self.thinking_start_time = None

    def get_thinking_duration(self):
        if not self.thinking_start_time:
            return 0
        return time.time() - self.thinking_start_time

    def interrupt_speech(self, remaining_message=""):
        if self.is_speaking:
            self.interrupted_message = remaining_message
            self.is_speaking = False
            self.interruption_count += 1
            return True
        return False

    def user_spoke(self):
        self.last_user_input_time = time.time()

    def should_check_in(self):
        if not self.last_user_input_time:
            return False
        
        silence_duration = time.time() - self.last_user_input_time
        return silence_duration > self.silence_threshold and not self.is_speaking

    def get_conversation_stage(self):
        if len(self.history) == 0:
            return "greeting"
        elif len(self.history) < 3:
            return "discovery"
        elif any("thank" in h["user"].lower() or "bye" in h["user"].lower() for h in self.history[-2:]):
            return "closing"
        else:
            return "helping"

conversation_context = ConversationContext()

speech_control = {
    "should_stop": False,
    "current_stream_sid": None,
    "speech_queue": asyncio.Queue(),
    "interrupt_event": asyncio.Event(),
    "last_speech_end": None,
    "speech_buffer": deque(maxlen=5),
    "adaptive_speed": 1.0,
    "voice_emotion": "neutral",
    "filler_playing": False,
    "filler_task": None
}

CARTESIA_VOICES = {
    "professional_female": "f9836c6e-a0bd-460e-9d3c-f7299fa60f94",
    "friendly_female": "79a125e8-cd45-4c13-8a67-188112f4dd22",
    "warm_female": "694f9389-aac1-45b6-b726-9d9369183238",
    "conversational_female": "41534e16-2966-4c6b-9670-111411def906"
}

FILLER_SOUNDS = [
    "Hmm, let me think about that for a moment.",
    "That's a great question, give me just a second.",
    "Let me see here...",
    "Hmm...",
    "Let me check that for you.",
    "One moment please...",
    "That's interesting, let me think...",
    "Give me just a second to look into that.",
    "Let me process that question...",
    "Hmm, let me consider that..."
]

async def play_filler_sound(stream_sid: str, twilio_ws):
    global speech_control, conversation_context
    
    if speech_control["filler_playing"]:
        return
    
    speech_control["filler_playing"] = True
    
    try:
        thinking_duration = conversation_context.get_thinking_duration()
        
        if thinking_duration > 2:
            filler_options = [
                "Let me think about that for a moment.",
                "That's a great question, give me just a second.",
                "Let me check that for you."
            ]
        else:
            filler_options = [
                "Hmm...",
                "Let me see...",
                "One moment..."
            ]
        
        filler_text = random.choice(filler_options)
        
        await stream_cartesia_with_vapi_style(
            filler_text, 
            stream_sid, 
            twilio_ws,
            speed="fast",
            is_filler=True
        )
        
    except Exception as e:
        print(f"Error playing filler sound: {e}")
    finally:
        speech_control["filler_playing"] = False

async def manage_thinking_fillers(stream_sid: str, twilio_ws):
    global speech_control, conversation_context
    
    filler_delays = [1.0, 2.5, 4.0, 6.0]
    filler_index = 0
    
    while conversation_context.is_thinking and not speech_control["should_stop"]:
        if filler_index < len(filler_delays):
            await asyncio.sleep(filler_delays[filler_index])
            
            if conversation_context.is_thinking and not speech_control["should_stop"]:
                await play_filler_sound(stream_sid, twilio_ws)
                filler_index += 1
        else:
            await asyncio.sleep(5.0)
            if conversation_context.is_thinking and not speech_control["should_stop"]:
                await play_filler_sound(stream_sid, twilio_ws)

def analyze_interruption_intent(user_input):
    user_input = user_input.lower().strip()
    
    continue_patterns = [
        r"\b(continue|go on|keep going|proceed|carry on|more|what else|and then|keep talking|finish|tell me more)\b",
        r"\b(yes|yeah|ok|okay|right|correct|exactly|absolutely|definitely|sure|of course)\b",
        r"\b(mm|mmm|mhm|uh-huh|ah|oh|i see|got it|interesting|cool|nice)\b"
    ]
    
    interrupt_patterns = [
        r"\b(stop|pause|wait|hold|one second|hang on|actually|but|however|let me|can you|excuse me|sorry|interrupt)\b",
        r"\b(no|nope|not really|that's not|wrong|incorrect|different|another|something else)\b",
        r"\b(question|ask|tell me|what about|how about|instead|rather)\b"
    ]
    
    clarification_patterns = [
        r"\b(what|how|when|where|why|who|which|explain|clarify|mean|understand)\b",
        r"\b(could you|can you|would you|please|help me|i need|show me)\b"
    ]
    
    for pattern in continue_patterns:
        if re.search(pattern, user_input):
            return "continue"
    
    for pattern in interrupt_patterns:
        if re.search(pattern, user_input):
            return "interrupt"
    
    for pattern in clarification_patterns:
        if re.search(pattern, user_input):
            return "clarify"
    
    if len(user_input.split()) <= 2:
        return "continue"
    
    return "new_question"

def add_vapi_style_naturalness(text):
    stage = conversation_context.get_conversation_stage()
    interruption_count = conversation_context.interruption_count
    
    natural_starters = {
        "greeting": ["", "Well, ", "So, ", ""],
        "discovery": ["", "Alright, ", "Let me see, ", "Okay, ", ""],
        "helping": ["", "So, ", "Well, ", "Absolutely, ", ""],
        "closing": ["", "Perfect, ", "Great, ", "Wonderful, ", ""]
    }
    
    if len(text) > 150:
        hesitations = ["Let me think about that... ", "That's a great question. ", "Hmm, ", "Well, let's see... "]
        if random.random() < 0.3:
            text = random.choice(hesitations) + text
    
    if interruption_count > 2:
        acknowledgments = ["I understand, ", "I hear you, ", "Right, ", "Of course, "]
        if random.random() < 0.4:
            text = random.choice(acknowledgments) + text
    
    if random.random() < 0.4:
        starter = random.choice(natural_starters.get(stage, [""]))
        text = starter + text
    
    sentences = text.split('. ')
    enhanced_sentences = []
    
    for i, sentence in enumerate(sentences):
        if len(sentence) > 100 and i < len(sentences) - 1:
            for conjunction in ['and', 'but', 'so', 'because', 'however', 'therefore']:
                if f' {conjunction} ' in sentence.lower():
                    sentence = sentence.replace(f' {conjunction} ', f', {conjunction} ', 1)
                    break
        enhanced_sentences.append(sentence)
    
    return '. '.join(enhanced_sentences)


async def stream_cartesia_with_vapi_style(text: str, stream_sid: str, twilio_ws, speed: str = "normal", is_filler: bool = False):
    global speech_control, conversation_context
    
    if not CARTESIA_API_KEY:
        print("CARTESIA_API_KEY not set")
        return "error"

    url = "wss://api.cartesia.ai/tts/websocket"
    context_id = f"vapi_style_{uuid.uuid4().hex[:12]}"

    if not is_filler:
        conversation_context.start_speaking(text)
    
    speech_control["should_stop"] = False
    speech_control["current_stream_sid"] = stream_sid

    if not is_filler:
        natural_text = add_vapi_style_naturalness(text)
    else:
        natural_text = text

    try:
        async with websockets.connect(
            url,
            extra_headers={
                "X-API-Key": CARTESIA_API_KEY,
                "Cartesia-Version": "2024-06-10"
            }
        ) as websocket:

            voice_id = CARTESIA_VOICES["professional_female"]
            
            if speed == "fast":
                speed_setting = "fast"
            elif speed == "slow":
                speed_setting = "slow"
            else:
                stage = conversation_context.get_conversation_stage()
                if stage == "greeting":
                    speed_setting = "normal"
                elif conversation_context.interruption_count > 2:
                    speed_setting = "slow"
                else:
                    speed_setting = random.choice(["normal", "slow"])

            user_sentiment = conversation_context.user_sentiment
            emotion_settings = []
            
            if is_filler:
                emotion_settings = [
                    "positivity:medium",
                    "curiosity:high",
                    "empathy:medium"
                ]
            elif user_sentiment == "positive":
                emotion_settings = [
                    "positivity:high",
                    "curiosity:medium",
                    "empathy:medium"
                ]
            elif user_sentiment == "negative":
                emotion_settings = [
                    "positivity:medium",
                    "curiosity:medium", 
                    "empathy:high"
                ]
            else:
                emotion_settings = [
                    "positivity:medium",
                    "curiosity:medium",
                    "empathy:medium"
                ]

            request = {
                "model_id": "sonic-english",
                "transcript": natural_text,
                "context_id": context_id,
                "voice": {
                    "mode": "id",
                    "id": voice_id
                },
                "output_format": {
                    "container": "raw",
                    "encoding": "pcm_s16le",
                    "sample_rate": 8000
                },
                "speed": speed_setting,
                "emotion": emotion_settings
            }

            await websocket.send(json.dumps(request))

            buffer = deque()
            total_bytes = 0
            min_chunk_size = 160
            max_chunk_size = 640
            chunks_sent = 0

            async for message in websocket:
                if speech_control["should_stop"]:
                    print("Speech interrupted - Vapi style handling")
                    if not is_filler:
                        conversation_context.stop_speaking()
                    return "interrupted"

                data = json.loads(message)

                if data.get("type") == "chunk":
                    chunk = base64.b64decode(data["data"])
                    if chunk:
                        mulaw_chunk = audioop.lin2ulaw(chunk, 2)
                        buffer.append(mulaw_chunk)
                        total_bytes += len(mulaw_chunk)

                        while total_bytes >= min_chunk_size:
                            if speech_control["should_stop"]:
                                if not is_filler:
                                    conversation_context.stop_speaking()
                                return "interrupted"

                            chunk_data = b''
                            chunk_size = 0
                            
                            while buffer and chunk_size < max_chunk_size:
                                next_chunk = buffer.popleft()
                                chunk_data += next_chunk
                                chunk_size += len(next_chunk)
                                total_bytes -= len(next_chunk)
                            
                            if chunk_data:
                                try:
                                    audio_b64 = base64.b64encode(chunk_data).decode("utf-8")
                                    media_message = {
                                        "event": "media",
                                        "streamSid": stream_sid,
                                        "media": {"payload": audio_b64}
                                    }
                                    await twilio_ws.send_text(json.dumps(media_message))
                                    chunks_sent += 1
                                    
                                    chunk_duration = len(chunk_data) / 8000
                                    if is_filler:
                                        sleep_time = chunk_duration * 0.8
                                    elif conversation_context.interruption_count > 3:
                                        sleep_time = chunk_duration * 0.9
                                    else:
                                        sleep_time = chunk_duration * 0.7
                                    
                                    sleep_time = max(0.01, min(0.03, sleep_time))
                                    
                                    sleep_intervals = max(1, int(sleep_time / 0.003))
                                    for _ in range(sleep_intervals):
                                        if speech_control["should_stop"]:
                                            if not is_filler:
                                                conversation_context.stop_speaking()
                                            return "interrupted"
                                        await asyncio.sleep(0.003)
                                        
                                except Exception as e:
                                    print(f"Error sending audio chunk: {e}")
                                    break

                elif data.get("type") == "done":
                    if buffer and not speech_control["should_stop"]:
                        remaining_data = b''.join(buffer)
                        if remaining_data:
                            try:
                                audio_b64 = base64.b64encode(remaining_data).decode("utf-8")
                                media_message = {
                                    "event": "media",
                                    "streamSid": stream_sid,
                                    "media": {"payload": audio_b64}
                                }
                                await twilio_ws.send_text(json.dumps(media_message))
                            except Exception as e:
                                print(f"Error sending final audio: {e}")
                    
                    if not is_filler:
                        conversation_context.stop_speaking()
                    speech_control["last_speech_end"] = time.time()
                    return "completed"

                elif data.get("type") == "error":
                    print("Cartesia error:", data.get("error"))
                    print("Error details:", data.get("error", {}).get("message", "Unknown error"))
                    if not is_filler:
                        conversation_context.stop_speaking()
                    return "error"

    except Exception as e:
        print(f"Vapi-style TTS streaming failed: {e}")
        if not is_filler:
            conversation_context.stop_speaking()
        return "error"

# async def generate_vapi_style_response(prompt: str, is_interruption: bool = False, intent: str = "new_question") -> str:
#     global conversation_context
    
#     async with aiohttp.ClientSession() as session:
#         try:
#             if is_interruption:
#                 if intent == "continue":
#                     if conversation_context.interrupted_message:
#                         return conversation_context.interrupted_message
#                     else:
#                         responses = [
#                             "Of course, let me continue...",
#                             "Sure thing, where was I...",
#                             "Right, so as I was saying...",
#                             "Absolutely, continuing on..."
#                         ]
#                         return random.choice(responses)
                        
#                 elif intent == "interrupt":
#                     responses = [
#                         "Of course, what can I help you with?",
#                         "Sure, I'm listening. What's on your mind?",
#                         "Absolutely, go ahead.",
#                         "Yes, how can I assist you?",
#                         "I'm here to help. What do you need?"
#                     ]
#                     return random.choice(responses)
                    
#                 elif intent == "clarify":
#                     responses = [
#                         "Great question! Let me clarify that for you.",
#                         "I'd be happy to explain that better.",
#                         "Let me break that down for you.",
#                         "Sure, let me make that clearer."
#                     ]
#                     return random.choice(responses)

#             llm_resp = await session.post(
#                 "https://amaxdiamonds-poc.perimattic.dev/ask",
#                 json={"question": prompt, "url": "https://amaxdiamonds-poc.perimattic.dev"},
#                 timeout=aiohttp.ClientTimeout(total=12)
#             )
#             result = await llm_resp.json()
#             raw_text = result.get("answer", "")

#             if not raw_text:
#                 fallback_responses = [
#                     "I don't have specific information about that right now, but I'd be happy to help you with something else. What would you like to know?",
#                     "That's not something I can help with at the moment. Is there anything else I can assist you with?",
#                     "I'm not able to provide information on that topic right now. What else can I help you with today?"
#                 ]
#                 return random.choice(fallback_responses)

#             context = conversation_context.get_context_summary()
#             stage = conversation_context.get_conversation_stage()
#             user_sentiment = conversation_context.user_sentiment
            
#             interruption_context = ""
#             if is_interruption:
#                 interruption_context = f"""
#                 INTERRUPTION HANDLING:
#                 - User interrupted with intent: {intent}
#                 - This is interruption #{conversation_context.interruption_count}
#                 - Handle gracefully like Vapi does - acknowledge and pivot smoothly
#                 - Use natural transitions: "Oh, of course", "Sure thing", "Absolutely"
#                 """

#             system_prompt = f"""You are Sarah, an expert voice assistant with Vapi-level naturalness and conversational flow. Keep the response short so it feels like conversation not reading

#             VAPI-STYLE PERSONALITY:
#             - Extremely natural and conversational (like talking to a helpful friend)
#             - Confident but not robotic - show personality and warmth
#             - Handle interruptions smoothly with natural acknowledgments
#             - Use contractions naturally (I'm, you're, that's, we'll, etc.)
#             - Speak in a flowing, connected way - avoid choppy sentences
#             - Show active listening: "I understand", "that makes sense", "I see"

#             CONVERSATION CONTEXT:
#             - Current stage: {stage}
#             - User sentiment: {user_sentiment}
#             - Interruption count: {conversation_context.interruption_count}
#             - Recent context: {context}

#             VAPI-STYLE RESPONSE RULES:
#             - Keep responses conversational and natural (150-200 words max)
#             - Use transitions smoothly: "So", "Well", "Now", "Actually"
#             - Show understanding: "I get it", "That's interesting", "Makes sense"
#             - Be helpful but not overly formal
#             - If user seems frustrated, be extra empathetic
#             - Use natural pauses and flow - don't rush information
#             - Ask clarifying questions when helpful

#             {interruption_context}

#             Transform this information into a natural Vapi-style response: {raw_text}"""

#             openai_payload = {
#                 "model": "gpt-4",
#                 "messages": [
#                     {"role": "system", "content": system_prompt},
#                     {"role": "user", "content": f"Respond naturally to: {prompt}"}
#                 ],
#                 "temperature": 0.8,
#                 "max_tokens": 200,
#                 "presence_penalty": 0.4,
#                 "frequency_penalty": 0.3
#             }

#             headers = {
#                 "Authorization": f"Bearer {OPENAI_API_KEY}",
#                 "Content-Type": "application/json"
#             }

#             async with session.post(
#                 "https://api.openai.com/v1/chat/completions",
#                 json=openai_payload,
#                 headers=headers,
#                 timeout=aiohttp.ClientTimeout(total=15)
#             ) as openai_resp:
#                 response_data = await openai_resp.json()
                
#                 if "error" in response_data:
#                     print(f"OpenAI error: {response_data['error']}")
#                     return "I'm having a bit of trouble processing that right now. Could you try asking in a different way?"
                
#                 humanized = response_data["choices"][0]["message"]["content"]
                
#                 conversation_context.add_interaction(prompt, humanized)
#                 conversation_context.user_sentiment = conversation_context.analyze_sentiment(prompt)
                
#                 return humanized.strip()

#         except asyncio.TimeoutError:
#             return "I'm taking a bit longer to process that than usual. Let me try to help you with something else."
#         except Exception as e:
#             print("Error in generate_vapi_style_response:", e)
#             error_responses = [
#                 "I'm having a slight technical hiccup. Let me try to help you with something else.",
#                 "Sorry, I'm having trouble with that request right now. What else can I help you with?",
#                 "I'm experiencing some technical difficulties. Is there another way I can assist you?"
#             ]
#             return random.choice(error_responses)

async def generate_vapi_style_response(prompt: str, is_interruption: bool = False, intent: str = "new_question") -> str:
    global conversation_context
    
    async with aiohttp.ClientSession() as session:
        try:
            if is_interruption:
                if intent == "continue":
                    if conversation_context.interrupted_message:
                        return conversation_context.interrupted_message
                    else:
                        responses = [
                            "Of course, let me continue...",
                            "Sure thing, where was I...",
                            "Right, so as I was saying...",
                            "Absolutely, continuing on..."
                        ]
                        return random.choice(responses)
                        
                elif intent == "interrupt":
                    responses = [
                        "Of course, what can I help you with?",
                        "Sure, I'm listening. What's on your mind?",
                        "Absolutely, go ahead.",
                        "Yes, how can I assist you?",
                        "I'm here to help. What do you need?"
                    ]
                    return random.choice(responses)
                    
                elif intent == "clarify":
                    responses = [
                        "Great question! Let me clarify that for you.",
                        "I'd be happy to explain that better.",
                        "Let me break that down for you.",
                        "Sure, let me make that clearer."
                    ]
                    return random.choice(responses)

            # Start thinking to trigger filler sounds
            conversation_context.start_thinking()

            llm_resp = await session.post(
                "https://amaxdiamonds.automate.perimattic.dev/api/ask",
                json={"question": prompt, "url": "https://amaxdiamonds.poc.chatbot.perimattic.dev"},
                timeout=aiohttp.ClientTimeout(total=12)
            )
            
            print(f"API Response Status: {llm_resp.status}")
            result = await llm_resp.json()
            print(f"Full API Response: {result}")
            
            raw_text = result.get("answer", "")
            print(f"Extracted answer: '{raw_text}'")

            # Stop thinking once we get the response
            conversation_context.stop_thinking()

            if not raw_text or raw_text.lower().strip() in ["i don't know", "i dont know", "i don't know."]:
                print("API returned empty or 'I don't know' response")
                fallback_responses = [
                    "I don't have specific information about that right now, but I'd be happy to help you with something else. What would you like to know?",
                    "That's not something I can help with at the moment. Is there anything else I can assist you with?",
                    "I'm not able to provide information on that topic right now. What else can I help you with today?"
                ]
                return random.choice(fallback_responses)

            conversation_context.add_interaction(prompt, raw_text)
            conversation_context.user_sentiment = conversation_context.analyze_sentiment(prompt)
            
            return raw_text.strip()

        except asyncio.TimeoutError:
            conversation_context.stop_thinking()
            return "I'm taking a bit longer to process that than usual. Let me try to help you with something else."
        except Exception as e:
            conversation_context.stop_thinking()
            print("Error in generate_direct_ask_response:", e)
            error_responses = [
                "I'm having a slight technical hiccup. Let me try to help you with something else.",
                "Sorry, I'm having trouble with that request right now. What else can I help you with?",
                "I'm experiencing some technical difficulties. Is there another way I can assist you?"
            ]
            return random.choice(error_responses)

# async def handle_call(twilio_ws):
#     global speech_control, conversation_context
    
#     await twilio_ws.accept()
#     stream_sid = None
#     greeting_sent = False
    
#     # Reset state for new call
#     speech_control["should_stop"] = False
#     speech_control["current_stream_sid"] = None
#     speech_control["filler_playing"] = False
#     speech_control["filler_task"] = None
#     conversation_context = ConversationContext()

#     async with websockets.connect(
#         "wss://api.deepgram.com/v1/listen?encoding=mulaw&sample_rate=8000&channels=1&interim_results=true&endpointing=300",
#         extra_headers={"Authorization": f"Token {DEEPGRAM_API_KEY}"}
#     ) as dg_ws:

#         async def receive_audio():
#             nonlocal stream_sid, greeting_sent
#             try:
#                 while True:
#                     message = await twilio_ws.receive_text()
#                     data = json.loads(message)

#                     if data.get("event") == "start":
#                         print("Vapi-style call started")
#                         stream_sid = data.get("streamSid")
#                         speech_control["current_stream_sid"] = stream_sid
                        
#                         if not greeting_sent:
#                             greetings = [
#                                 "Hi there! This is Sarah from Amax Diamonds. How can I help you today?",
#                                 "Hello! I'm Sarah, your diamond expert. What can I do for you?",
#                                 "Hi! This is Sarah with Amax Diamonds. How may I assist you today?",
#                                 "Good day! I'm Sarah from Amax Diamonds. What brings you here today?"
#                             ]
#                             greeting = random.choice(greetings)
                            
#                             try:
#                                 result = await stream_cartesia_with_vapi_style(
#                                     greeting, stream_sid, twilio_ws
#                                 )
#                                 greeting_sent = True
#                                 print(f"Greeting delivered: {result}")
#                             except Exception as e:
#                                 print(f"Error sending greeting: {e}")

#                     elif data.get("event") == "media":
#                         if not stream_sid:
#                             stream_sid = data.get("streamSid")
#                             speech_control["current_stream_sid"] = stream_sid
#                         audio_payload = data["media"]["payload"]
#                         audio_bytes = base64.b64decode(audio_payload)
#                         await dg_ws.send(audio_bytes)

#                     elif data.get("event") == "stop":
#                         print("Vapi-style call ended")
#                         speech_control["should_stop"] = True
#                         conversation_context.stop_speaking()
#                         break
                        
#             except Exception as e:
#                 print(f"Error in receive_audio: {e}")

#         async def handle_vapi_transcription():
#             last_transcript = ""
#             silence_count = 0
#             user_speaking_detected = False
            
#             try:
#                 async for msg in dg_ws:
#                     data = json.loads(msg)
                    
#                     if data.get("channel") and data["channel"].get("alternatives"):
#                         alternatives = data["channel"]["alternatives"]
#                         if alternatives:
#                             current_transcript = alternatives[0].get("transcript", "").strip()
                            
#                             if current_transcript and conversation_context.is_speaking:
#                                 if not user_speaking_detected:
#                                     if len(current_transcript) > 3:
#                                         print(f"Vapi-style interruption detected: '{current_transcript}'")
#                                         speech_control["should_stop"] = True
#                                         user_speaking_detected = True
#                                         conversation_context.user_spoke()

#                     if data.get("is_final") and data.get("channel"):
#                         alternatives = data["channel"].get("alternatives", [])
#                         if alternatives:
#                             transcript = alternatives[0].get("transcript", "").strip()
#                             if transcript and transcript != last_transcript:
#                                 last_transcript = transcript
#                                 conversation_context.user_spoke()
#                                 user_speaking_detected = False
#                                 print(f"User: {transcript}")

#                                 was_interrupted = conversation_context.is_speaking
#                                 intent = analyze_interruption_intent(transcript) if was_interrupted else "new_question"
                                
#                                 if was_interrupted:
#                                     speech_control["should_stop"] = True
#                                     conversation_context.interrupt_speech()
#                                     await asyncio.sleep(0.2)
#                                     print(f"Interruption handled - Intent: {intent}")

#                                 reply = await generate_vapi_style_response(transcript, was_interrupted, intent)
#                                 print(f"Sarah: {reply}")

#                                 speech_control["should_stop"] = False
                                
#                                 try:
#                                     result = await stream_cartesia_with_vapi_style(
#                                         reply, stream_sid, twilio_ws
#                                     )
#                                     print(f"Speech delivery: {result}")
                                    
#                                     if result == "error":
#                                         fallback_responses = [
#                                             "I'm having a slight technical issue. Let me try that again.",
#                                             "Sorry, there was a glitch. Could you repeat that?",
#                                             "I'm having trouble with audio right now. Can you say that once more?"
#                                         ]
#                                         fallback = random.choice(fallback_responses)
                                        
#                                         try:
#                                             await stream_cartesia_with_vapi_style(
#                                                 fallback, stream_sid, twilio_ws
#                                             )
#                                         except:
#                                             print("Complete audio failure")
                                    
#                                 except Exception as e:
#                                     print(f"Error in speech delivery: {e}")
                                
#                                 silence_count = 0
#                             else:
#                                 silence_count += 1
                                
#                                 if silence_count > 60 and not conversation_context.is_speaking:
#                                     stage = conversation_context.get_conversation_stage()
                                    
#                                     if stage == "greeting":
#                                         prompts = [
#                                             "I'm here when you're ready. What would you like to know about diamonds?",
#                                             "Take your time. I'm here to help with any questions about our diamonds.",
#                                             "No rush at all. How can I assist you with your diamond needs today?"
#                                         ]
#                                     elif stage == "helping":
#                                         prompts = [
#                                             "Is there anything else I can help clarify for you?",
#                                             "Are you still there? I'm happy to help with any other questions.",
#                                             "Let me know if you need any other information about our diamonds."
#                                         ]
#                                     else:
#                                         prompts = [
#                                             "Are you still with me?",
#                                             "I'm here if you need anything else.",
#                                             "Just checking - are you still there?"
#                                         ]
                                    
#                                     prompt = random.choice(prompts)
                                    
#                                     try:
#                                         await stream_cartesia_with_vapi_style(
#                                             prompt, stream_sid, twilio_ws
#                                         )
#                                     except:
#                                         pass
                                    
#                                     silence_count = 0
                        
#             except Exception as e:
#                 print(f"Error in Vapi-style transcription: {e}")

#         try:
#             await asyncio.gather(
#                 receive_audio(), 
#                 handle_vapi_transcription()
#             )
#         except Exception as e:
#             print(f"Vapi-style call error: {e}")
#         finally:
#             print("Vapi-style call completed")
#             conversation_context.stop_speaking()
#             speech_control["should_stop"] = True

async def handle_call(twilio_ws):
    global speech_control, conversation_context
    
    await twilio_ws.accept()
    stream_sid = None
    greeting_sent = False
    filler_task = None
    
    # Reset state for new call
    speech_control["should_stop"] = False
    speech_control["current_stream_sid"] = None
    speech_control["filler_playing"] = False
    speech_control["filler_task"] = None
    conversation_context = ConversationContext()

    async with websockets.connect(
        "wss://api.deepgram.com/v1/listen?encoding=mulaw&sample_rate=8000&channels=1&interim_results=true&endpointing=300",
        extra_headers={"Authorization": f"Token {DEEPGRAM_API_KEY}"}
    ) as dg_ws:

        async def receive_audio():
            nonlocal stream_sid, greeting_sent
            try:
                while True:
                    message = await twilio_ws.receive_text()
                    data = json.loads(message)

                    if data.get("event") == "start":
                        print("Vapi-style call started")
                        stream_sid = data.get("streamSid")
                        speech_control["current_stream_sid"] = stream_sid
                        
                        if not greeting_sent:
                            greetings = [
                                "Hi there! This is Sarah from Amax Diamonds. How can I help you today?",
                                "Hello! I'm Sarah, your diamond expert. What can I do for you?",
                                "Hi! This is Sarah with Amax Diamonds. How may I assist you today?",
                                "Good day! I'm Sarah from Amax Diamonds. What brings you here today?"
                            ]
                            greeting = random.choice(greetings)
                            
                            try:
                                result = await stream_cartesia_with_vapi_style(
                                    greeting, stream_sid, twilio_ws
                                )
                                greeting_sent = True
                                print(f"Greeting delivered: {result}")
                            except Exception as e:
                                print(f"Error sending greeting: {e}")

                    elif data.get("event") == "media":
                        if not stream_sid:
                            stream_sid = data.get("streamSid")
                            speech_control["current_stream_sid"] = stream_sid
                        audio_payload = data["media"]["payload"]
                        audio_bytes = base64.b64decode(audio_payload)
                        await dg_ws.send(audio_bytes)

                    elif data.get("event") == "stop":
                        print("Vapi-style call ended")
                        speech_control["should_stop"] = True
                        conversation_context.stop_speaking()
                        if filler_task:
                            filler_task.cancel()
                        break
                        
            except Exception as e:
                print(f"Error in receive_audio: {e}")

        async def handle_vapi_transcription():
            nonlocal filler_task
            last_transcript = ""
            silence_count = 0
            user_speaking_detected = False
            
            try:
                async for msg in dg_ws:
                    data = json.loads(msg)
                    
                    if data.get("channel") and data["channel"].get("alternatives"):
                        alternatives = data["channel"]["alternatives"]
                        if alternatives:
                            current_transcript = alternatives[0].get("transcript", "").strip()
                            
                            if current_transcript and conversation_context.is_speaking:
                                if not user_speaking_detected:
                                    if len(current_transcript) > 3:
                                        print(f"Vapi-style interruption detected: '{current_transcript}'")
                                        speech_control["should_stop"] = True
                                        user_speaking_detected = True
                                        conversation_context.user_spoke()

                    if data.get("is_final") and data.get("channel"):
                        alternatives = data["channel"].get("alternatives", [])
                        if alternatives:
                            transcript = alternatives[0].get("transcript", "").strip()
                            if transcript and transcript != last_transcript:
                                last_transcript = transcript
                                conversation_context.user_spoke()
                                user_speaking_detected = False
                                print(f"User: {transcript}")

                                was_interrupted = conversation_context.is_speaking
                                intent = analyze_interruption_intent(transcript) if was_interrupted else "new_question"
                                
                                if was_interrupted:
                                    speech_control["should_stop"] = True
                                    conversation_context.interrupt_speech()
                                    if filler_task:
                                        filler_task.cancel()
                                        filler_task = None
                                    await asyncio.sleep(0.2)
                                    print(f"Interruption handled - Intent: {intent}")

                                # Start filler task when user asks a new question (not interruptions)
                                if not was_interrupted:
                                    filler_task = asyncio.create_task(
                                        manage_thinking_fillers(stream_sid, twilio_ws)
                                    )

                                reply = await generate_vapi_style_response(transcript, was_interrupted, intent)
                                print(f"Sarah: {reply}")

                                # Cancel filler task once we have the response
                                if filler_task:
                                    filler_task.cancel()
                                    filler_task = None

                                speech_control["should_stop"] = False
                                
                                try:
                                    result = await stream_cartesia_with_vapi_style(
                                        reply, stream_sid, twilio_ws
                                    )
                                    print(f"Speech delivery: {result}")
                                    
                                    if result == "error":
                                        fallback_responses = [
                                            "I'm having a slight technical issue. Let me try that again.",
                                            "Sorry, there was a glitch. Could you repeat that?",
                                            "I'm having trouble with audio right now. Can you say that once more?"
                                        ]
                                        fallback = random.choice(fallback_responses)
                                        
                                        try:
                                            await stream_cartesia_with_vapi_style(
                                                fallback, stream_sid, twilio_ws
                                            )
                                        except:
                                            print("Complete audio failure")
                                    
                                except Exception as e:
                                    print(f"Error in speech delivery: {e}")
                                
                                silence_count = 0
                            else:
                                silence_count += 1
                                
                                if silence_count > 60 and not conversation_context.is_speaking:
                                    stage = conversation_context.get_conversation_stage()
                                    
                                    if stage == "greeting":
                                        prompts = [
                                            "I'm here when you're ready. What would you like to know about diamonds?",
                                            "Take your time. I'm here to help with any questions about our diamonds.",
                                            "No rush at all. How can I assist you with your diamond needs today?"
                                        ]
                                    elif stage == "helping":
                                        prompts = [
                                            "Is there anything else I can help clarify for you?",
                                            "Are you still there? I'm happy to help with any other questions.",
                                            "Let me know if you need any other information about our diamonds."
                                        ]
                                    else:
                                        prompts = [
                                            "Are you still with me?",
                                            "I'm here if you need anything else.",
                                            "Just checking - are you still there?"
                                        ]
                                    
                                    prompt = random.choice(prompts)
                                    
                                    try:
                                        await stream_cartesia_with_vapi_style(
                                            prompt, stream_sid, twilio_ws
                                        )
                                    except:
                                        pass
                                    
                                    silence_count = 0
                        
            except Exception as e:
                print(f"Error in Vapi-style transcription: {e}")

        try:
            await asyncio.gather(
                receive_audio(), 
                handle_vapi_transcription()
            )
        except Exception as e:
            print(f"Vapi-style call error: {e}")
        finally:
            print("Vapi-style call completed")
            conversation_context.stop_speaking()
            speech_control["should_stop"] = True
            if filler_task:
                filler_task.cancel()


def get_updated_cartesia_voices():
    """Get voice IDs from Cartesia playground - you need to update these"""
    print("IMPORTANT: Update these voice IDs from your Cartesia playground!")
    print("Go to: https://play.cartesia.ai/")
    print("Select voices and copy their IDs to replace the placeholder ones below")
    
    return {
        "professional_female": "REPLACE_WITH_ACTUAL_VOICE_ID_1",
        "friendly_female": "REPLACE_WITH_ACTUAL_VOICE_ID_2", 
        "warm_female": "REPLACE_WITH_ACTUAL_VOICE_ID_3",
        "conversational_female": "REPLACE_WITH_ACTUAL_VOICE_ID_4"
    }

def validate_voice_ids():
    """Validate that voice IDs are properly set"""
    for voice_name, voice_id in CARTESIA_VOICES.items():
        if "REPLACE_WITH_ACTUAL" in voice_id or len(voice_id) < 30:
            print(f"WARNING: {voice_name} voice ID needs to be updated!")
            print("Get actual voice IDs from: https://play.cartesia.ai/")
            return False
    return True

async def test_cartesia_connection():
    """Test Cartesia connection with current voice IDs"""
    if not validate_voice_ids():
        return False
        
    try:
        url = "wss://api.cartesia.ai/tts/websocket"
        async with websockets.connect(
            url,
            extra_headers={
                "X-API-Key": CARTESIA_API_KEY,
                "Cartesia-Version": "2024-06-10"
            }
        ) as websocket:
            
            test_request = {
                "model_id": "sonic-english",
                "transcript": "Testing connection.",
                "voice": {
                    "mode": "id",
                    "id": list(CARTESIA_VOICES.values())[0]
                },
                "output_format": {
                    "container": "raw",
                    "encoding": "pcm_s16le", 
                    "sample_rate": 8000
                }
            }
            
            await websocket.send(json.dumps(test_request))
            
            async for message in websocket:
                data = json.loads(message)
                if data.get("type") == "error":
                    print(f"Voice ID error: {data.get('error')}")
                    return False
                elif data.get("type") == "done":
                    print("Cartesia connection successful!")
                    return True
                    
    except Exception as e:
        print(f"Cartesia connection failed: {e}")
        return False

if __name__ == "__main__":
    print("Starting Vapi-style voice assistant...")
    print("Make sure to update CARTESIA_VOICES with actual voice IDs from Cartesia playground!")
    
    if not validate_voice_ids():
        print("Please update voice IDs before running the assistant.")
        print("Visit: https://play.cartesia.ai/ to get valid voice IDs")
    else:
        print("Voice IDs look valid. Ready to start!")
    