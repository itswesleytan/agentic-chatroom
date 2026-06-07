"""FastAPI server that streams the chatroom to the browser via SSE.

Run it with:  uvicorn server:app --reload
Then open:    http://localhost:8000

The `/stream` endpoint runs the chatroom loop and forwards each event as a
Server-Sent Event. The browser's EventSource consumes them and renders the
conversation live.
"""

from __future__ import annotations

import asyncio
import json
import os

from dotenv import load_dotenv

load_dotenv()  # load ANTHROPIC_API_KEY from a .env file if present

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

import budget
from agents import AGENTS
from chatroom import run_chatroom

app = FastAPI(title="Agentic Chatroom")

# CORS: when the frontend is hosted on Vercel it lives on a different origin
# than this backend, so the browser needs explicit permission to call it.
# Set ALLOWED_ORIGINS to a comma-separated list of your frontend URLs
# (e.g. "https://agentic-chatroom.vercel.app"); "*" allows any origin.
# EventSource/fetch here don't send cookies, so "*" is safe for this app.
_origins = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "*").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins or ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Per-session inboxes for human-in-the-loop messages. SSE is one-way
# (server -> browser), so the browser POSTs to /say and we route the message
# into the running loop through the matching queue.
#
# NOTE: this in-memory dict assumes a single worker process. That's fine for
# local learning; a multi-worker deployment would need shared state (Redis etc).
INBOXES: dict[str, "asyncio.Queue[str]"] = {}


class HostMessage(BaseModel):
    session: str
    text: str


@app.get("/")
def index() -> FileResponse:
    return FileResponse("static/index.html")


@app.get("/config.js")
def config_js() -> FileResponse:
    # Served so local `uvicorn` dev finds it too. On Vercel the static host
    # serves config.js directly alongside index.html.
    return FileResponse("static/config.js", media_type="application/javascript")


@app.get("/agents")
def list_agents() -> list[dict]:
    """Let the frontend show the cast before the chat starts."""
    return [{"name": a.name, "role": a.role, "color": a.color} for a in AGENTS]


@app.get("/budget")
def budget_status() -> dict:
    """Today's approximate spend vs. the daily cap (for the UI indicator)."""
    return {
        "spent": round(budget.spent(), 4),
        "cap": budget.MAX_SPEND_USD,
        "remaining": round(budget.remaining(), 4),
    }


@app.get("/stream")
async def stream(
    topic: str = Query(..., min_length=1),
    turns: int = Query(12, ge=1, le=50),
    mode: str = Query("moderator", pattern="^(moderator|round-robin)$"),
    session: str | None = Query(None),
) -> StreamingResponse:
    async def event_source():
        # Register an inbox so the human can interject via /say during the run.
        inbox: "asyncio.Queue[str] | None" = None
        if session:
            inbox = asyncio.Queue()
            INBOXES[session] = inbox
        try:
            async for event in run_chatroom(
                topic, max_turns=turns, mode=mode, inbox=inbox
            ):
                # SSE frame: "data: <json>\n\n"
                yield f"data: {json.dumps(event)}\n\n"
        finally:
            if session:
                INBOXES.pop(session, None)

    return StreamingResponse(
        event_source(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/say")
async def say(msg: HostMessage) -> dict:
    """Human-in-the-loop: drop a message into a running conversation.

    The browser calls this; we push the text onto the session's inbox, where
    the chatroom loop picks it up at the start of the next turn.
    """
    inbox = INBOXES.get(msg.session)
    if inbox is None:
        raise HTTPException(status_code=404, detail="No active session")
    await inbox.put(msg.text)
    return {"ok": True}
