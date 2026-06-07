"""The orchestration loop: the heart of the multi-agent chatroom.

Three agent concepts are on display here, each kept deliberately small so the
mechanics stay visible:

  1. PERSONAS      — every agent is the same model + a different system prompt.
  2. ORCHESTRATION — a *moderator* model (or plain round-robin) decides who
                     speaks next.
  3. TOOL USE      — agents can call a `pin_insight` tool to post takeaways to a
                     shared Insight Board. This shows the full client-side tool
                     loop: model asks for a tool -> we run it -> feed the result
                     back -> the model keeps going.

Everything is an async generator that *yields events*. The web server turns
those events into a live Server-Sent Events stream for the browser, so the
orchestration stays decoupled from the transport.
"""

from __future__ import annotations

import asyncio
from typing import AsyncIterator

from anthropic import AsyncAnthropic

import budget
from agents import AGENTS, agent_by_name, full_system_prompt

# The human observer participates under this name. It's deliberately NOT in
# AGENTS, so the moderator never picks it to "speak" — the Host only appears
# when a real person types something.
HOST_NAME = "Host"

# All personas run on the same model. Swap this for claude-sonnet-4-6 if you
# want it cheaper/faster while learning.
MODEL = "claude-opus-4-6"

# The one tool the agents can call. A client-side tool: WE execute it (append to
# the board) and hand the result back to the model. This is the canonical
# tool-use loop, just with a tiny, friendly tool.
PIN_TOOL = {
    "name": "pin_insight",
    "description": (
        "Pin a single key insight or conclusion to the shared Insight Board so "
        "the whole group can build on it. Use this sparingly — only for genuinely "
        "important takeaways that move the discussion forward, not for every "
        "message."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "insight": {
                "type": "string",
                "description": "One concise sentence capturing the insight.",
            }
        },
        "required": ["insight"],
        "additionalProperties": False,
    },
}

# Safety cap so a misbehaving turn can't loop on tool calls forever.
MAX_TOOL_HOPS = 4

_client: AsyncAnthropic | None = None


def _get_client() -> AsyncAnthropic:
    """Create the Anthropic client on first use (reads ANTHROPIC_API_KEY).

    Lazy so importing this module doesn't fail before a key is configured.
    """
    global _client
    if _client is None:
        _client = AsyncAnthropic()
    return _client


def _format_transcript(transcript: list[dict]) -> str:
    """Render the shared history as plain 'Name: text' lines.

    Every agent sees the *same* transcript as a single block of text. Their
    own persona (the system prompt) is what makes them respond differently.
    """
    if not transcript:
        return "(The conversation hasn't started yet.)"
    return "\n".join(f"{turn['speaker']}: {turn['text']}" for turn in transcript)


def _format_board(board: list[dict]) -> str:
    """Render the shared Insight Board so agents can see what's been pinned."""
    if not board:
        return "(The Insight Board is empty.)"
    return "\n".join(f"- ({item['speaker']}) {item['text']}" for item in board)


def _context_block(topic: str, transcript: list[dict], board: list[dict]) -> str:
    return (
        f"Topic under discussion: \"{topic}\".\n\n"
        f"Shared Insight Board:\n{_format_board(board)}\n\n"
        f"Conversation so far:\n{_format_transcript(transcript)}\n\n"
        f"(Lines from \"{HOST_NAME}\" are messages from the human watching this "
        f"chat. Take their steering seriously and respond to it.)"
    )


def _drain_inbox(inbox: "asyncio.Queue[str] | None", transcript: list[dict]) -> list[str]:
    """Pull any human messages waiting in the inbox into the transcript.

    Called once at the top of each turn, so a message the human sends mid-turn
    is picked up before the *next* speaker is chosen. Returns the messages so
    the caller can emit events for them.
    """
    messages: list[str] = []
    if inbox is None:
        return messages
    while True:
        try:
            text = inbox.get_nowait().strip()
        except asyncio.QueueEmpty:
            break
        if text:
            transcript.append({"speaker": HOST_NAME, "text": text})
            messages.append(text)
    return messages


async def _pick_next_speaker(
    topic: str, transcript: list[dict], board: list[dict], last_speaker: str | None
) -> dict:
    """Ask the moderator model who should talk next.

    Uses structured output (a JSON schema with an enum of agent names) so the
    answer is always a valid speaker — no fragile string parsing.
    """
    import json

    names = [a.name for a in AGENTS]
    roster = "\n".join(f"- {a.name} ({a.role})" for a in AGENTS)

    instruction = (
        f"You are the moderator of a group discussion.\n\n"
        f"The participants are:\n{roster}\n\n"
        f"{_context_block(topic, transcript, board)}\n\n"
        "Decide who should speak NEXT to make the conversation engaging and "
        "balanced. Prefer someone who would naturally react or disagree. "
    )
    if last_speaker:
        instruction += f"Do NOT pick {last_speaker} (they just spoke). "
    instruction += "Give a one-line reason for your choice."

    schema = {
        "type": "object",
        "properties": {
            "next_speaker": {"type": "string", "enum": names},
            "reason": {"type": "string"},
        },
        "required": ["next_speaker", "reason"],
        "additionalProperties": False,
    }

    response = await _get_client().messages.create(
        model=MODEL,
        max_tokens=200,
        thinking={"type": "disabled"},
        output_config={"format": {"type": "json_schema", "schema": schema}, "effort": "low"},
        messages=[{"role": "user", "content": instruction}],
    )
    budget.record(MODEL, response.usage)  # count this call against the spend cap
    text = next(b.text for b in response.content if b.type == "text")
    return json.loads(text)


async def _run_agent_turn(
    agent_name: str, topic: str, transcript: list[dict], board: list[dict]
) -> AsyncIterator[dict]:
    """Run one agent's turn, yielding events as they happen.

    This is the tool-use loop. We stream a reply; if the model decides to call
    `pin_insight`, we execute it (append to the board), send the result back,
    and let the model continue — possibly producing more text. Loop until the
    model is done (stop_reason != "tool_use").

    Yields:
        {"type": "delta", "text": str}            — a chunk of the reply
        {"type": "tool",  "speaker": str, "text": str}  — an insight got pinned
    """
    agent = agent_by_name(agent_name)

    user_prompt = (
        f"{_context_block(topic, transcript, board)}\n\n"
        f"Now respond as {agent.name}, in character. Just your message. "
        f"If (and only if) you reach a genuinely important takeaway, you may "
        f"pin it with the pin_insight tool."
    )
    messages: list[dict] = [{"role": "user", "content": user_prompt}]

    for _ in range(MAX_TOOL_HOPS):
        async with _get_client().messages.stream(
            model=MODEL,
            max_tokens=400,
            thinking={"type": "disabled"},
            system=full_system_prompt(agent),
            tools=[PIN_TOOL],
            messages=messages,
        ) as stream:
            async for text in stream.text_stream:
                yield {"type": "delta", "text": text}
            final = await stream.get_final_message()
        budget.record(MODEL, final.usage)  # count this call against the spend cap

        if final.stop_reason != "tool_use":
            break

        # The model asked for one or more tools. Execute each, collect results.
        messages.append({"role": "assistant", "content": final.content})
        tool_results: list[dict] = []
        for block in final.content:
            if block.type == "tool_use" and block.name == "pin_insight":
                insight = str(block.input.get("insight", "")).strip()
                if insight:
                    board.append({"speaker": agent.name, "text": insight})
                    yield {"type": "tool", "speaker": agent.name, "text": insight}
                tool_results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": "Pinned to the Insight Board.",
                    }
                )
        # Feed the tool results back so the model can finish its turn.
        messages.append({"role": "user", "content": tool_results})


async def run_chatroom(
    topic: str,
    max_turns: int = 12,
    mode: str = "moderator",
    inbox: "asyncio.Queue[str] | None" = None,
) -> AsyncIterator[dict]:
    """Run the conversation, yielding events the server can stream to the UI.

    Args:
        mode: "moderator" (a model picks each speaker) or "round-robin"
              (fixed rotation through the cast).
        inbox: optional queue of human "Host" messages (human-in-the-loop).
               Drained at the start of each turn so the human can steer.

    Event shapes:
        {"type": "moderator", "speaker": str, "reason": str}
        {"type": "start",     "speaker": str, "role": str, "color": str}
        {"type": "delta",     "text": str}
        {"type": "tool",      "speaker": str, "text": str}
        {"type": "human",     "text": str}
        {"type": "end"}
        {"type": "done"}
        {"type": "error",     "message": str}
    """
    transcript: list[dict] = []
    board: list[dict] = []
    last_speaker: str | None = None

    try:
        for i in range(max_turns):
            # Hard spend guard: stop before starting another (paid) turn once
            # today's cap is reached. Raises BudgetExceeded, caught below.
            budget.check()

            for text in _drain_inbox(inbox, transcript):
                last_speaker = HOST_NAME
                yield {"type": "human", "text": text}

            if mode == "round-robin":
                agent = AGENTS[i % len(AGENTS)]
                speaker, reason = agent.name, "round-robin turn"
            else:
                choice = await _pick_next_speaker(topic, transcript, board, last_speaker)
                speaker, reason = choice["next_speaker"], choice["reason"]
                agent = agent_by_name(speaker)

            yield {"type": "moderator", "speaker": speaker, "reason": reason}
            yield {"type": "start", "speaker": speaker, "role": agent.role, "color": agent.color}

            collected: list[str] = []
            async for ev in _run_agent_turn(speaker, topic, transcript, board):
                if ev["type"] == "delta":
                    collected.append(ev["text"])
                yield ev

            transcript.append({"speaker": speaker, "text": "".join(collected).strip()})
            last_speaker = speaker
            yield {"type": "end"}

        yield {"type": "done"}
    except Exception as exc:  # surface failures to the UI instead of hanging
        yield {"type": "error", "message": str(exc)}
