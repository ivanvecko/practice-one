"""Reads our own title -> Wikipedia article choices from backend/data/wikipedia_overrides.yaml."""

from pathlib import Path

import yaml

from mcu_guide.db.models import TitleKind
from mcu_guide.importer.records import TitleKey

# overrides.py -> wiki -> mcu_guide -> src -> backend. Built from __file__, like the `.env`
# path in config.py, so it works from any folder.
OVERRIDES_PATH = Path(__file__).resolve().parents[3] / "data" / "wikipedia_overrides.yaml"


def load_overrides(path: Path) -> dict[TitleKey, str | None]:
    """The overrides by title. A value of None means "this title has no article yet".

    Raises ValueError, naming the problem, if the file isn't in the expected shape:
    `{movie: {<id>: <article or null>}, show: {...}}`.
    """
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if raw is None:  # an empty file, or only comments
        return {}
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: expected the keys 'movie' and 'show' at the top")

    overrides: dict[TitleKey, str | None] = {}
    for kind_name, entries in raw.items():
        try:
            kind = TitleKind(kind_name)
        except ValueError:
            raise ValueError(f"{path}: unknown kind {kind_name!r}; use 'movie' or 'show'") from None
        if entries is None:  # "show:" with nothing under it
            continue
        if not isinstance(entries, dict):
            raise ValueError(f"{path}: '{kind_name}' must map MCUAPI ids to article names")
        for source_id, article in entries.items():
            # bool is a subclass of int in Python, so rule it out explicitly.
            if not isinstance(source_id, int) or isinstance(source_id, bool):
                raise ValueError(f"{path}: {kind_name} id {source_id!r} is not a whole number")
            if article is not None and not isinstance(article, str):
                raise ValueError(
                    f"{path}: {kind_name} {source_id}: expected an article name or null, "
                    f"not {article!r}"
                )
            overrides[TitleKey(kind, source_id)] = article
    return overrides
