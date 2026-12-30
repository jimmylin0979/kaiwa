"""Turn an AI's answer into a hint a beginner can trust.

Readings come from our own tokenizer, and anything incomplete is left out: a
missing part is better than one that teaches the wrong thing.
"""
from . import jp

MAX_SAY = 300


def build(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    return {
        "meaning": _text(raw, "meaning"),
        "words": _phrases(raw.get("words"), "word", "meaning")[:3],
        "reply": _reply(raw.get("reply")),
        "pattern": _pattern(raw.get("pattern")),
        "others": _phrases(raw.get("others"), "japanese", "translation")[:2],
    }


def phrases(raw) -> list:
    """Up to three phrases to practise before a conversation."""
    return _phrases(raw.get("phrases") if isinstance(raw, dict) else None, "japanese", "meaning")[:3]


def _text(item, key: str) -> str:
    value = item.get(key) if isinstance(item, dict) else None
    return value.strip() if isinstance(value, str) else ""


def _phrase(item, japanese_key: str, meaning_key: str) -> dict | None:
    japanese, meaning = _text(item, japanese_key), _text(item, meaning_key)
    if not japanese or not meaning:
        return None
    return {"japanese": japanese, meaning_key: meaning,
            "tokens": jp.annotate(japanese), "romaji": jp.romaji(japanese)}


def _phrases(items, japanese_key: str, meaning_key: str) -> list:
    found = (_phrase(i, japanese_key, meaning_key) for i in (items if isinstance(items, list) else []))
    return [p for p in found if p]


def _reply(item) -> dict | None:
    reply = _phrase(item, "japanese", "translation")
    if reply:
        parts = _phrases(item.get("parts"), "japanese", "meaning")
        whole = _letters("".join(p["japanese"] for p in parts)) == _letters(reply["japanese"])
        reply["parts"] = parts if whole else []
    return reply


def _pattern(item) -> dict | None:
    pattern = _phrase(item, "japanese", "meaning")
    if pattern:
        pattern["swaps"] = _phrases(item.get("swaps"), "japanese", "meaning")[:3]
    return pattern


def _letters(text: str) -> str:
    """Without punctuation and spaces, which the AI often drops from the parts."""
    return "".join(c for c in text if c.isalnum() or c == "ー")
