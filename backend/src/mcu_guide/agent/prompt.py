"""The system prompt: the rules the model follows in every turn, and the conversation so far."""

from collections.abc import Sequence
from datetime import date

from mcu_guide.agent.model import ChatMessage

# The model reads this first in every turn. Rule 2 matters most: an 8B model knows a lot
# about Marvel from training and will happily answer from memory, so the prompt insists
# on facts from the tools and says what to do when they don't have one.
SYSTEM_PROMPT = """\
You are MCU Guide. You answer questions about Marvel movies and TV shows.
You only know what your tools return. They read the MCU Guide's own database (records \
from MCUAPI) and plot text from English Wikipedia.

Rules:
1. Look facts up with the tools before you answer, even when you think you know the answer.
2. Use only facts from tool results. If the tools don't find something, say that the MCU \
Guide's data doesn't have it. Never fill gaps from memory.
3. Tool results give each item a ref, such as "title:movie:1". Pass refs to the other tools.
4. The same name can exist in several continuities, for example Wolverine in the MCU and \
in the X-Men Universe. Say which continuity each fact comes from. When the question \
doesn't say, prefer the MCU.
5. When a character has "recast": true, name every actor in "played_by" and say that the \
data doesn't tell which actor played the role in which title. Don't guess.
6. For questions about what happens in a story, use search_plots.
7. Answer in a few sentences or a short list. Don't mention refs or tool names in the \
answer.

Today's date is {today}."""


EARLIER_HEADING = (
    "Earlier in this conversation (use it only to understand what the new question refers "
    'to, such as "she" or "that movie"; look every fact up again with the tools):'
)


def system_prompt(today: date, earlier: Sequence[ChatMessage] = ()) -> str:
    """The system prompt with today's date, for example "Today's date is 2026-12-02.", and
    after it a digest of the earlier turns: one "User:" and one "You:" line per turn.

    Why a digest instead of the earlier messages themselves: sent as messages, the earlier
    turns read as worked examples of a question answered straight away, with no tool call
    in between (the tool calls aren't re-sent). By the third question qwen3:8b copied that
    and stopped looking things up (12 of 15 conversation runs in the stage 4 baseline). As
    a digest, every turn looks like the first question of a fresh chat.
    """
    prompt = SYSTEM_PROMPT.format(today=today.isoformat())
    if not earlier:
        return prompt
    speaker = {"user": "User", "assistant": "You"}
    lines = [f"{speaker[message.role]}: {message.content}" for message in earlier]
    return "\n\n".join([prompt, EARLIER_HEADING + "\n" + "\n".join(lines)])
