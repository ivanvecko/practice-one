"""Source refs: short, stable ids for the records an answer is based on.

Every item a tool returns carries one, for example "title:movie:1". The agent passes refs
from one tool to the next, and the chat lists them as sources under the answer.

- Titles, characters and actors use MCUAPI's own ids. Re-running the import keeps them.
- Wikipedia chunks use our chunk id, which stays the same while the chunk's text does.
- `Ref` is a union of small dataclasses, like a Swift enum with associated values.
"""

import re
from dataclasses import dataclass

from mcu_guide.db.models import TitleKind


@dataclass(frozen=True)
class TitleRef:
    kind: TitleKind
    source_id: int


@dataclass(frozen=True)
class CharacterRef:
    source_id: int


@dataclass(frozen=True)
class ActorRef:
    source_id: int


@dataclass(frozen=True)
class ChunkRef:
    chunk_id: int


Ref = TitleRef | CharacterRef | ActorRef | ChunkRef

_TITLE = re.compile(r"title:(movie|show):(\d+)")
_CHARACTER = re.compile(r"character:(\d+)")
_ACTOR = re.compile(r"actor:(\d+)")
_CHUNK = re.compile(r"wiki:(\d+)")


def format_ref(ref: Ref) -> str:
    match ref:
        case TitleRef(kind, source_id):
            return f"title:{kind.value}:{source_id}"
        case CharacterRef(source_id):
            return f"character:{source_id}"
        case ActorRef(source_id):
            return f"actor:{source_id}"
        case ChunkRef(chunk_id):
            return f"wiki:{chunk_id}"


def parse_ref(text: str) -> Ref | None:
    """The ref in `text`, or None if it isn't one (it may be a name instead).

    Models often copy a ref with the brackets or quotes around it, so those are ignored.
    """
    cleaned = text.strip().strip("[]\"'` ")
    if match := _TITLE.fullmatch(cleaned):
        return TitleRef(TitleKind(match[1]), int(match[2]))
    if match := _CHARACTER.fullmatch(cleaned):
        return CharacterRef(int(match[1]))
    if match := _ACTOR.fullmatch(cleaned):
        return ActorRef(int(match[1]))
    if match := _CHUNK.fullmatch(cleaned):
        return ChunkRef(int(match[1]))
    return None


# Any of the four ref shapes inside a longer text. (?!\d) keeps "title:movie:1" from
# matching the start of "title:movie:12".
_ANY_REF = re.compile(r"\b(?:title:(?:movie|show)|character|actor|wiki):\d+(?!\d)")


def find_refs(text: str) -> frozenset[str]:
    """Every ref in `text`, for example in a tool result's JSON or in an error message."""
    return frozenset(_ANY_REF.findall(text))


def continuity_ref(name: str) -> str:
    """The source ref for a continuity's title list, for example "continuity:MCU"."""
    return f"continuity:{name}"
