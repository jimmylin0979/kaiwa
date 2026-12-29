"""Support languages: what a learner can read translations and explanations in."""

DEFAULT = "en"

# id -> label shown to the learner, name used in prompts, and the report text
# used when the AI wrote none. A fixed list, so a
# saved or imported setting can never put its own text into a prompt.
LANGUAGES = {
    "en": {"label": "English", "prompt": "English",
           "session_done": "Session complete — nice work showing up to practice!"},
    "zh-TW": {"label": "繁體中文（台灣）",
              "prompt": "Traditional Chinese as written in Taiwan (繁體中文)",
              "session_done": "練習完成，今天有來練習就很棒！"},
    "zh-CN": {"label": "简体中文", "prompt": "Simplified Chinese (简体中文)",
              "session_done": "练习完成，今天有来练习就很棒！"},
    "ko": {"label": "한국어", "prompt": "Korean (한국어)",
           "session_done": "연습 완료! 오늘도 연습하러 온 것만으로 훌륭해요!"},
}


def resolve(value) -> str:
    """A valid language id: the given one, or English for anything unknown."""
    return value if isinstance(value, str) and value in LANGUAGES else DEFAULT


def prompt_name(language: str) -> str:
    return LANGUAGES[language]["prompt"]


def session_done(language: str) -> str:
    return LANGUAGES[language]["session_done"]


def catalog() -> list:
    return [{"id": i, "label": info["label"]} for i, info in LANGUAGES.items()]
