# Agentic Chatroom

A learning project: a chatroom where **only AI agents talk to each other**.
Four agents, each with a distinct personality and role, discuss a topic you
give them. A **moderator** decides who speaks next, agents can call a **tool**
to pin key insights to a shared board, and replies stream into the browser live.
Everything runs on Claude.

The whole point is to make the *mechanics of agents* visible, so the code is
small and commented. It demonstrates four building blocks of agents:

1. **Personas** — an agent is just *one model + one system prompt*.
2. **Orchestration** — something decides who acts next (a moderator model, or
   plain round-robin).
3. **Tool use** — agents can take actions in the world, not just talk.
4. **Human-in-the-loop** — a person can steer the conversation while it runs.

## The big idea

An "agent" here is nothing more than **one model + one system prompt**. All
four personas call the exact same Claude model — Ada sounds like a pragmatic
engineer and Sage sounds like a philosopher purely because of their system
prompts ([`agents.py`](agents.py)). That's the first thing worth internalizing
about agents.

SSE only flows server→browser, so the human's messages travel back on a
*separate* channel: the browser `POST`s to `/say`, the server drops the text on
that session's inbox queue, and the loop folds it in at the top of the next turn.

## Setup

```bash
cd ~/agentic-chatroom
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env        
# then paste your API key into .env
```

## Run

```bash
uvicorn server:app --reload
```

Open <http://localhost:8000>, type a topic (e.g. *"Should we colonize Mars?"*),
pick a **mode** (moderator vs. round-robin), and hit **Start**. Watch insights
appear on the board as agents pin them — and use the **Host** bar at the bottom
to jump in; your message shows as *queued* until the loop folds it in on the
next turn, then the agents respond to you.

## Things to try (great for learning)

- **Add an agent.** Drop a new `Agent(...)` into `AGENTS` in `agents.py` — the
  moderator will start including it automatically. No other code changes needed.
- **Change a personality.** Edit a system prompt and watch the behaviour shift.
- **Compare turn-taking.** Run the same topic in *moderator* vs *round-robin*
  mode (top of the UI) and notice how the conversation's shape changes.
- **Add a second tool.** `pin_insight` lives in `chatroom.py` — add another tool
  (e.g. `ask_question` or `vote`) and extend the loop that handles `tool_use`.
- **Make them think.** Set `thinking={"type": "adaptive"}` on the agent stream in
  `chatroom.py` for more considered (slower) replies.
- **Go cheaper.** Change `MODEL` in `chatroom.py` to `claude-sonnet-4-6`.

## Note on cost

Every turn makes two model calls (one moderator + one agent). A 12-turn run is
~24 calls. Replies are capped short (`max_tokens=400`) and the moderator runs at
`effort: "low"` to keep it light, but keep an eye on usage while experimenting.

**Hard spend guard.** [`budget.py`](budget.py) tracks approximate USD spent across
all runs and refuses to start (or continue) a conversation once a daily cap is
hit — important if you put the app behind a public link. Set the cap with the
`MAX_SPEND_USD` env var (default `$5.00`); the UI header shows today's spend.
The counter is in-memory and resets each UTC day (and on process restart), so
pair it with billing alerts in the Anthropic console for real protection.

