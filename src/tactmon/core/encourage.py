"""Rule-based encouragement line for the end-of-shift screen (no AI, no network).

`messages.json` is editable by managers. Levels are tried top-down; the first level whose
`min_ratio` (actual/target) AND `min_ok_pct` (% cycles on tact) are both met wins, then one
of its messages is picked at random. The last level should have both minimums at 0 so
something always matches.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

FALLBACK = {
    "levels": [
        {
            "key": "default",
            "min_ratio": 0,
            "min_ok_pct": 0,
            "messages": ["Cảm ơn bạn đã hoàn thành ca làm việc!"],
        }
    ]
}


def load_messages(path: str | Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        levels = data["levels"]
        if not levels or any(not lv.get("messages") for lv in levels):
            raise ValueError("every level needs at least one message")
        return data
    except (OSError, ValueError, KeyError, TypeError):
        return FALLBACK


def pick_message(
    messages: dict, ratio: float | None, pct_ok: float | None, rng: random.Random | None = None
) -> dict:
    """Return {"level": key, "text": sentence}. Missing data counts as 'no information' = best-effort."""
    rng = rng or random.Random()
    r = 1.0 if ratio is None else ratio  # nothing was due yet -> do not punish
    ok = 100.0 if pct_ok is None else pct_ok
    levels = messages["levels"]
    chosen = levels[-1]
    for lv in levels:
        if r >= lv.get("min_ratio", 0) - 1e-9 and ok >= lv.get("min_ok_pct", 0) - 1e-9:
            chosen = lv
            break
    return {"level": chosen.get("key", "level"), "text": rng.choice(chosen["messages"])}
