"""Serve the chat page and connect browser requests to the agent."""

import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

from agent.memory import open_conversation
from agent.prompt import BOT_NAME, SYSTEM_PROMPT
from agent.workflow import neutralize_tags, reply

app = FastAPI(title=f"{BOT_NAME} the Climate Pawikan")
app.mount("/web", StaticFiles(directory=ROOT / "web"), name="web")
COOKIE = "ds314_session"
MAX_MESSAGES_PER_SESSION = 60
REDACTED_USER_MESSAGE = "[private message removed]"
PUBLIC_PROFILE_KEYS = ("nickname", "grade", "favorite_thing", "topics_seen")


class ChatInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=400)


def _public_profile(profile):
    """Expose only safe, non-spoiler profile fields to the browser UI."""
    if not isinstance(profile, dict):
        return {}
    out = {}
    for key in PUBLIC_PROFILE_KEYS:
        value = profile.get(key)
        if key == "topics_seen":
            if isinstance(value, list) and value:
                out[key] = [str(item) for item in value[:6]]
        elif value:
            out[key] = str(value)
    return out


def browser_chat(request, response, *, reset=False):
    current = request.cookies.get(COOKIE)
    token, conversation = open_conversation(current, reset=reset)
    if token != current:
        response.set_cookie(
            COOKIE, token, httponly=True, samesite="strict",
            secure=request.url.scheme == "https" or os.getenv("RENDER") == "true",
        )
    response.headers["Cache-Control"] = "no-store"
    return conversation


@app.get("/")
def home():
    return FileResponse(ROOT / "web" / "index.html")


@app.get("/api/session")
def session(request: Request, response: Response):
    conversation = browser_chat(request, response)
    with conversation.lock:
        has_key = any(os.getenv(name, "").strip() for name in ("GEMINI_API_KEY", "OPENROUTER_API_KEY"))
        return {
            "configured": bool(SYSTEM_PROMPT.strip() and has_key),
            "messages": list(conversation.messages),
            "bot_name": BOT_NAME,
            "profile": _public_profile(conversation.profile),
            "expression": conversation.last_expression,
        }


@app.post("/api/reset")
def reset(request: Request, response: Response):
    browser_chat(request, response, reset=True)
    return {"messages": [], "profile": {}, "expression": "neutral"}


@app.post("/api/chat")
def chat(body: ChatInput, request: Request, response: Response):
    # Limits: short messages (400 characters) and a cap per browser session so the
    # free-tier model quota is protected. Tools here are read-only and public.
    conversation = browser_chat(request, response)
    if not conversation.lock.acquire(blocking=False):
        raise HTTPException(409, "Please wait for your previous message to finish.")
    try:
        if conversation.count >= MAX_MESSAGES_PER_SESSION:
            raise HTTPException(429, f"{BOT_NAME} needs a nap! Please ask a grown-up to start a new conversation.")
        result = reply(body.message, list(conversation.messages), conversation.profile)
        conversation.profile = result.pop("profile")
        conversation.last_expression = result.get("expression", "neutral")
        # Failed model turns stay out of history and do not use up the message cap.
        if not result.get("failed"):
            # Never persist or resend raw PII in conversation history or /api/session reloads.
            stored_user = REDACTED_USER_MESSAGE if result.get("redacted") else neutralize_tags(body.message)
            conversation.remember(stored_user, result["answer"])
        result["profile"] = _public_profile(conversation.profile)
        return result
    finally:
        conversation.lock.release()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)