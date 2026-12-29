"""Dictionary meanings in the learner's support language."""
import re

import pytest

SUSHI = {"word": "寿司", "meaning": "sushi"}


@pytest.fixture
def learner(start_instance, ai, jmdict):
    client = start_instance(KAIWA_OLLAMA_URL=ai.url)
    jmdict()
    client.post("/api/settings", json={"support_language": "ko"})
    return client


def translations(*texts):
    return {"translations": {str(n): text for n, text in enumerate(texts, 1)}}


def translate(client, *words):
    r = client.post("/api/dictionary/translate", json={"words": list(words)})
    assert r.status_code == 200
    return [w["translation"] for w in r.json()["words"]]


def look_up(client, word):
    return client.post("/api/word", json={"word": word, "sentence": word}).json()


def test_a_meaning_is_translated_once_and_then_known(learner, ai):
    first = look_up(learner, "寿司")
    assert (first["meaning"], first["translation"]) == ("sushi", "")
    assert ai.requests == []  # the English answer never waits for the AI

    ai.reply = translations("초밥")
    assert translate(learner, SUSHI) == ["초밥"]
    assert "한국어" in ai.last_prompt and "sushi" in ai.last_prompt

    again = look_up(learner, "寿司")
    assert (again["meaning"], again["translation"]) == ("sushi", "초밥")
    assert translate(learner, SUSHI) == ["초밥"]
    assert len(ai.requests) == 1


def test_each_language_has_its_own_translation(learner, ai):
    ai.reply = translations("초밥")
    translate(learner, SUSHI)
    learner.post("/api/settings", json={"support_language": "zh-TW"})
    assert look_up(learner, "寿司")["translation"] == ""
    ai.reply = translations("壽司")
    assert translate(learner, SUSHI) == ["壽司"]


def test_a_conjugated_word_is_translated_as_its_dictionary_form(learner, ai):
    found = look_up(learner, "食べました")
    assert (found["dictionary_form"], found["meaning"]) == ("食べる", "to eat")
    ai.reply = translations("먹다")
    translate(learner, {"word": "食べる", "meaning": "to eat"})
    assert look_up(learner, "食べました")["translation"] == "먹다"


def test_english_never_asks_the_ai(learner, ai):
    learner.post("/api/settings", json={"support_language": "en"})
    assert translate(learner, SUSHI) == []
    assert look_up(learner, "寿司")["translation"] == ""
    assert ai.requests == []


@pytest.mark.parametrize("reply", [
    "not json", {}, {"translations": []}, {"translations": {"1": ""}}, {"translations": {"1": 5}},
    {"translations": {"2": "extra"}}])
def test_a_failed_translation_is_left_out_and_can_be_retried(learner, ai, reply):
    ai.reply = reply
    assert translate(learner, SUSHI) == []
    ai.reply = translations("초밥")
    assert translate(learner, SUSHI) == ["초밥"]


def test_an_unreachable_ai_leaves_the_english_meaning(start_instance, jmdict):
    client = start_instance()
    jmdict()
    client.post("/api/settings", json={"support_language": "ko"})
    assert translate(client, SUSHI) == []


def test_known_meanings_are_not_sent_again_in_a_batch(learner, ai):
    ai.reply = translations("초밥")
    translate(learner, SUSHI)
    ai.reply = translations("먹다")
    assert translate(learner, SUSHI, {"word": "食べる", "meaning": "to eat"}) == ["초밥", "먹다"]
    assert "sushi" not in ai.last_prompt


def test_one_request_translates_at_most_ten_meanings(learner, ai):
    def reply(request):
        numbers = re.findall(r"^(\d+)\. ", request["messages"][0]["content"], re.M)
        return {"translations": {n: f"생선 {n}" for n in numbers}}
    ai.reply = reply
    words = [{"word": f"魚{n}", "meaning": f"fish number {n}"} for n in range(12)]
    assert len(translate(learner, *words)) == 10
    assert len(ai.requests) == 1


def test_search_results_include_known_translations(learner, ai):
    ai.reply = translations("초밥")
    translate(learner, SUSHI)
    calls = len(ai.requests)
    found = learner.get("/api/dictionary", params={"q": "寿司"}).json()["results"][0]
    assert (found["meaning"], found["translation"]) == ("sushi", "초밥")
    unknown = learner.get("/api/dictionary", params={"q": "食べる"}).json()["results"][0]
    assert (unknown["meaning"], unknown["translation"]) == ("to eat", "")
    assert len(ai.requests) == calls  # searching itself never asks the AI


def saved_meanings(client):
    return {v["word"]: v["meaning"] for v in client.get("/api/vocab").json()["vocab"]}


def test_a_word_is_saved_with_its_translated_meaning(learner, ai):
    ai.reply = translations("초밥")
    translate(learner, SUSHI)
    learner.post("/api/vocab", json=look_up(learner, "寿司"))
    assert saved_meanings(learner) == {"寿司": "초밥"}


def test_a_word_saved_early_is_updated_without_touching_its_review_schedule(learner, ai):
    popup = look_up(learner, "食べました")
    saved = learner.post("/api/vocab", json=popup).json()
    assert saved_meanings(learner) == {"食べる": "to eat"}
    learner.post("/api/srs/review", json={"vocab_id": saved["id"], "grade": 2})

    ai.reply = translations("먹다")
    translate(learner, {"word": "食べる", "meaning": "to eat"})
    learner.post("/api/vocab", json=popup)

    [word] = learner.get("/api/vocab").json()["vocab"]
    assert (word["word"], word["meaning"], word["reps"]) == ("食べる", "먹다", 1)


def test_saved_words_keep_their_language(learner, ai):
    ai.reply = translations("초밥")
    translate(learner, SUSHI)
    learner.post("/api/vocab", json=look_up(learner, "寿司"))
    learner.post("/api/settings", json={"support_language": "zh-TW"})
    ai.reply = translations("壽司")
    translate(learner, SUSHI)
    assert saved_meanings(learner) == {"寿司": "초밥"}


def finish_session(client, ai, gloss_reply):
    ai.reply = "はい。"
    sid = client.post("/api/sessions", json={"mode": "free_chat"}).json()["session_id"]
    client.post("/api/chat", json={"session_id": sid, "text": "寿司"})
    report = {"summary": "좋아요", "new_words": [{"word": "寿司", "meaning": "스시"}]}
    ai.reply = lambda request: (
        report if "end-of-session" in request["messages"][0]["content"] else gloss_reply)
    [word] = client.post(f"/api/sessions/{sid}/end").json()["new_words"]
    return word["meaning"], word["translation"]


def test_new_words_in_a_report_are_translated(learner, ai):
    assert finish_session(learner, ai, translations("초밥")) == ("sushi", "초밥")


def test_a_report_keeps_the_english_when_word_translation_fails(learner, ai):
    assert finish_session(learner, ai, "not json") == ("sushi", "")


@pytest.mark.parametrize("language", ["en", "ko"])
def test_the_saved_word_is_the_one_the_popup_showed(learner, ai, language):
    # 辛い is both からい "spicy" and つらい "painful"
    learner.post("/api/settings", json={"support_language": language})
    popup = look_up(learner, "辛かった")
    ai.reply = translations("맵다")
    translate(learner, {"word": "辛い", "meaning": popup["meaning"]})
    saved = learner.post("/api/vocab", json=popup).json()
    shown = {"からい": "spicy", "つらい": "painful"}[saved["reading"]]
    assert popup["meaning"] == shown
    assert saved["word"] == "辛い"
    assert saved["meaning"] == (shown if language == "en" else "맵다")


def test_detailed_word_types_are_named_too(learner):
    assert look_up(learner, "飲む")["notes"] == "5단 동사, 타동사"


def test_word_types_are_in_the_support_language(learner):
    assert look_up(learner, "寿司")["notes"] == "명사"
    assert look_up(learner, "食べました")["notes"] == "사전형: 食べる · 1단 동사"
    learner.post("/api/settings", json={"support_language": "zh-TW"})
    assert look_up(learner, "食べました")["notes"] == "辭書形：食べる · 一段動詞"
    learner.post("/api/settings", json={"support_language": "en"})
    assert look_up(learner, "食べました")["notes"] == "dictionary form: 食べる · ichidan verb"


def test_a_report_survives_a_new_word_without_a_word(learner, ai):
    ai.reply = "はい。"
    sid = learner.post("/api/sessions", json={"mode": "free_chat"}).json()["session_id"]
    learner.post("/api/chat", json={"session_id": sid, "text": "寿司"})
    ai.reply = {"summary": "좋아요", "new_words": [{"meaning": "스시"}]}
    assert learner.post(f"/api/sessions/{sid}/end").json()["summary"] == "좋아요"


def test_the_dictionary_works_in_a_checkout_without_a_data_folder(learner, tmp_path):
    assert not (tmp_path / "data").exists()  # learner data lives in KAIWA_DATA_DIR instead
    found = learner.get("/api/dictionary", params={"q": "寿司"}).json()["results"]
    assert [r["meaning"] for r in found] == ["sushi"]
