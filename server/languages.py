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

# JMdict word types in each support language.
_POS = {
    "en": {
        "n": "noun", "v1": "ichidan verb", "v5": "godan verb", "vs": "する verb",
        "vk": "来る verb", "vt": "transitive", "vi": "intransitive", "adj-i": "い-adjective",
        "adj-na": "な-adjective", "adj-no": "の-adjective", "adj-pn": "pre-noun adjective",
        "adv": "adverb", "adv-to": "と-adverb", "exp": "expression", "prt": "particle",
        "int": "interjection", "conj": "conjunction", "num": "number", "ctr": "counter",
        "pref": "prefix", "suf": "suffix", "n-pref": "noun prefix", "n-suf": "noun suffix",
        "aux-v": "auxiliary verb", "pn": "pronoun",
    },
    "zh-TW": {
        "n": "名詞", "v1": "一段動詞", "v5": "五段動詞", "vs": "する動詞", "vk": "来る動詞", "vt": "他動詞",
        "vi": "自動詞", "adj-i": "い形容詞", "adj-na": "な形容詞", "adj-no": "の形容詞", "adj-pn": "連體詞",
        "adv": "副詞", "adv-to": "と副詞", "exp": "慣用表現", "prt": "助詞", "int": "感嘆詞",
        "conj": "接續詞", "num": "數詞", "ctr": "量詞", "pref": "接頭詞", "suf": "接尾詞",
        "n-pref": "名詞接頭詞", "n-suf": "名詞接尾詞", "aux-v": "助動詞", "pn": "代名詞",
    },
    "zh-CN": {
        "n": "名词", "v1": "一段动词", "v5": "五段动词", "vs": "する动词", "vk": "来る动词", "vt": "他动词",
        "vi": "自动词", "adj-i": "い形容词", "adj-na": "な形容词", "adj-no": "の形容词", "adj-pn": "连体词",
        "adv": "副词", "adv-to": "と副词", "exp": "惯用表达", "prt": "助词", "int": "感叹词",
        "conj": "接续词", "num": "数词", "ctr": "量词", "pref": "接头词", "suf": "接尾词",
        "n-pref": "名词接头词", "n-suf": "名词接尾词", "aux-v": "助动词", "pn": "代词",
    },
    "ko": {
        "n": "명사", "v1": "1단 동사", "v5": "5단 동사", "vs": "する 동사", "vk": "来る 동사", "vt": "타동사",
        "vi": "자동사", "adj-i": "い형용사", "adj-na": "な형용사", "adj-no": "の형용사", "adj-pn": "연체사",
        "adv": "부사", "adv-to": "と부사", "exp": "관용 표현", "prt": "조사", "int": "감탄사",
        "conj": "접속사", "num": "수사", "ctr": "조수사", "pref": "접두사", "suf": "접미사",
        "n-pref": "명사 접두사", "n-suf": "명사 접미사", "aux-v": "조동사", "pn": "대명사",
    },
}
_DICTIONARY_FORM = {
    "en": "dictionary form: ", "zh-TW": "辭書形：", "zh-CN": "辞书形：", "ko": "사전형: ",
}


def pos_label(pos: str, language: str) -> str:
    """A JMdict word type for display; codes without a label are shown as they are."""
    labels = _POS[language]
    # v5m, v5r…, v1-s and vs-i are kinds of godan, ichidan and する verb
    return labels.get(pos) or labels.get(pos[:2] if pos[:2] in ("v1", "v5", "vs") else pos, pos)


def dictionary_form(word: str, language: str) -> str:
    return _DICTIONARY_FORM[language] + word


def resolve(value) -> str:
    """A valid language id: the given one, or English for anything unknown."""
    return value if isinstance(value, str) and value in LANGUAGES else DEFAULT


def prompt_name(language: str) -> str:
    return LANGUAGES[language]["prompt"]


def session_done(language: str) -> str:
    return LANGUAGES[language]["session_done"]


def catalog() -> list:
    return [{"id": i, "label": info["label"]} for i, info in LANGUAGES.items()]
