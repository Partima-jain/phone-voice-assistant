# phone-voice-assistant

AI voice bot with Twilio. The caller speaks, audio is transcribed with Sarvam, the question goes through a local RAG pipeline, and the answer is played back on the call.

The knowledge base is `data/amax_diamonds.md`. Answers are generated only from retrieved chunks of that handbook.

## Setup

```bash
pip install -r requirements.txt
```

`pydub` needs ffmpeg installed locally (`brew install ffmpeg` on macOS).

Create a `.env` file in the project root:

```
SARVAM_KEY=
TWILIO_ACCOUNT_SID=
TWILIO_AUTH_TOKEN=
TWILIO_PHONE=
BASE_URL=https://your-ngrok-url.ngrok-free.app
```

`SARVAM_KEY` is used for speech-to-text, embeddings, and chat.
`BASE_URL` has to be a public https url that Twilio can reach. For local runs, start ngrok and paste that url in.

Build the vector index once:

```bash
python ingest.py
```

The app also builds the index on startup if it is missing.

## Run

```bash
uvicorn main:app --host 0.0.0.0 --port 8000
```

Test a question without placing a call:

```bash
curl -X POST http://localhost:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"text": "What time does the store close on Sunday?"}'
```

Then either point the Twilio number webhook to `{BASE_URL}/twilio/voice`, or place a call:

```bash
curl -X POST http://localhost:8000/make_call \
  -H "Content-Type: application/json" \
  -d '{"to": "+91XXXXXXXXXX"}'
```

## RAG flow

1. The handbook is split into sections and embedded with Sarvam `embeddinggemma-2`.
2. The caller question is embedded and matched against those chunks.
3. Low-similarity questions are refused instead of guessed.
4. `sarvam-105b-conversations` answers only from the retrieved context.
5. Guardrails block prompt injection, unsafe requests, empty input, and answers that leak instructions or run too long for a phone call.

To change the knowledge base, edit `data/amax_diamonds.md` and run `python ingest.py` again.

## Endpoints

- `POST /twilio/voice` - starts the call, plays the greeting, records the caller
- `POST /twilio/recording` - downloads the recording, transcribes it, speaks the answer
- `POST /twilio/recording_ready` - recording status callback
- `POST /twilio/status` - call status callback
- `POST /ask` - text question against the RAG pipeline
- `POST /make_call` - outbound call to any number
- `GET /health` - health check
- `GET /test` - debug info
