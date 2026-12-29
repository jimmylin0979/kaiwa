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

# JMdict word types, in the order of LANGUAGES.
_POS = {
    "n": ("noun", "名詞", "名词", "명사"),
    "v1": ("ichidan verb", "一段動詞", "一段动词", "1단 동사"),
    "v5": ("godan verb", "五段動詞", "五段动词", "5단 동사"),
    "adj-i": ("い-adjective", "い形容詞", "い形容词", "い형용사"),
    "adj-na": ("な-adjective", "な形容詞", "な形容词", "な형용사"),
    "adv": ("adverb", "副詞", "副词", "부사"),
    "exp": ("expression", "慣用表現", "惯用表达", "관용 표현"),
    "prt": ("particle", "助詞", "助词", "조사"),
    "int": ("interjection", "感嘆詞", "感叹词", "감탄사"),
    "ctr": ("counter", "量詞", "量词", "조수사"),
    "aux-v": ("auxiliary verb", "助動詞", "助动词", "조동사"),
    "pn": ("pronoun", "代名詞", "代词", "대명사"),
}
_DICTIONARY_FORM = ("dictionary form: ", "辭書形：", "辞书形：", "사전형: ")


def _column(language: str) -> int:
    return list(LANGUAGES).index(language)


def pos_label(pos: str, language: str) -> str:
    """A JMdict word type for display; codes without a label are shown as they are."""
    return _POS[pos][_column(language)] if pos in _POS else pos


def dictionary_form(word: str, language: str) -> str:
    return _DICTIONARY_FORM[_column(language)] + word


def resolve(value) -> str:
    """A valid language id: the given one, or English for anything unknown."""
    return value if isinstance(value, str) and value in LANGUAGES else DEFAULT


def prompt_name(language: str) -> str:
    return LANGUAGES[language]["prompt"]


def session_done(language: str) -> str:
    return LANGUAGES[language]["session_done"]


def catalog() -> list:
    return [{"id": i, "label": info["label"]} for i, info in LANGUAGES.items()]
