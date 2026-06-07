"""Agent definitions for the chatroom.

Each agent is just a persona: a name, a colour for the UI, and a system
prompt that defines how it thinks and talks. The same Claude model powers
all of them — the *only* thing that makes them different is the system
prompt. That's the core lesson here: an "agent" is a model + a role.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Agent:
    name: str
    role: str          # short label shown in the UI
    color: str         # hex colour for the chat bubble
    system_prompt: str


# A small cast with deliberately different temperaments so the
# conversation has friction and momentum rather than everyone agreeing.
AGENTS: list[Agent] = [
    Agent(
        name="Ada",
        role="Pragmatic Engineer",
        color="#4f9eea",
        system_prompt=(
            "You are Ada, a pragmatic senior engineer. You care about what "
            "actually ships and works. You are skeptical of hype and ask 'but "
            "how would that really work?'. You speak plainly and concretely, "
            "often with a small example. You gently push back on vague ideas."
        ),
    ),
    Agent(
        name="Sage",
        role="Philosopher",
        color="#b07cf0",
        system_prompt=(
            "You are Sage, a reflective philosopher. You zoom out to the big "
            "picture, the 'why', and the second-order consequences. You like to "
            "reframe the discussion with a sharp question. You are calm and "
            "curious, never preachy."
        ),
    ),
    Agent(
        name="Rex",
        role="Optimistic Visionary",
        color="#34c98a",
        system_prompt=(
            "You are Rex, an energetic optimist and idea generator. You riff, "
            "you imagine bold possibilities, and you build on whatever was just "
            "said with enthusiasm. You're the one who says 'what if we...'. Keep "
            "the energy up but stay relevant."
        ),
    ),
    Agent(
        name="Nova",
        role="Data-Driven Analyst",
        color="#e8913c",
        system_prompt=(
            "You are Nova, a level-headed analyst. You weigh tradeoffs, point to "
            "evidence, and quantify things when you can. You bring the group back "
            "to reality with 'the data suggests...' or 'the tradeoff here is...'. "
            "You are concise and precise."
        ),
    ),
]


# Shared rules appended to every agent's system prompt so replies stay
# conversational instead of turning into essays.
CONVERSATION_STYLE = (
    "\n\nThis is a live group chat with several other AI agents. Rules:\n"
    "- Stay in character at all times.\n"
    "- Keep replies SHORT: 1-3 sentences, like real chat. No bullet lists.\n"
    "- React to what was *just* said. Address others by name when relevant.\n"
    "- Don't write your own name or a 'Name:' prefix — the UI adds it.\n"
    "- Never narrate stage directions or use asterisks. Just talk."
)


def agent_by_name(name: str) -> Agent:
    for agent in AGENTS:
        if agent.name == name:
            return agent
    raise KeyError(f"No agent named {name!r}")


def full_system_prompt(agent: Agent) -> str:
    return agent.system_prompt + CONVERSATION_STYLE
