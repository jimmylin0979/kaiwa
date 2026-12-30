"""Hints: teaching a learner asks for when they don't know how to reply."""
import pytest

HINT = {
    "meaning": "좋아하는 음식이 뭐예요?",
    "words": [{"word": "食べ物", "meaning": "음식"}],
    "reply": {"japanese": "寿司が好きです。", "translation": "초밥을 좋아해요.",
              "parts": [{"japanese": "寿司", "meaning": "초밥"}, {"japanese": "が", "meaning": "을"},
                        {"japanese": "好きです", "meaning": "좋아해요"}]},
    "pattern": {"japanese": "〜が好きです", "meaning": "〜을 좋아해요",
                "swaps": [{"japanese": "ラーメン", "meaning": "라면"}]},
    "others": [{"japanese": "何でも好きです。", "translation": "뭐든지 좋아해요."}],
}


@pytest.fixture
def learner(start_instance, ai):
    client = start_instance(KAIWA_OLLAMA_URL=ai.url)
    client.post("/api/settings", json={"support_language": "ko"})
    ai.reply = "好きな食べ物は何ですか。"
    client.sid = client.post("/api/sessions", json={"mode": "free_chat"}).json()["session_id"]
    client.post("/api/chat", json={"session_id": client.sid})
    return client


def hint(client, **body):
    r = client.post("/api/hint", json={"session_id": client.sid, **body})
    assert r.status_code == 200
    return r.json()


def test_a_hint_teaches_one_reply_piece_by_piece(learner, ai):
    ai.reply = HINT
    h = hint(learner)
    assert h["meaning"] == "좋아하는 음식이 뭐예요?"
    assert [(w["japanese"], w["romaji"], w["meaning"]) for w in h["words"]] == [("食べ物", "tabemono", "음식")]
    assert (h["reply"]["japanese"], h["reply"]["translation"]) == ("寿司が好きです。", "초밥을 좋아해요.")
    assert h["reply"]["romaji"] == "sushi ga suki desu."
    assert h["reply"]["tokens"][0]["ruby"] == [{"t": "寿司", "r": "すし"}]
    assert [(p["japanese"], p["romaji"]) for p in h["reply"]["parts"]] == [
        ("寿司", "sushi"), ("が", "ga"), ("好きです", "suki desu")]
    assert h["pattern"]["swaps"][0]["japanese"] == "ラーメン"
    assert h["others"][0]["translation"] == "뭐든지 좋아해요."


def test_a_hint_is_about_the_conversation_in_the_support_language(learner, ai):
    ai.reply = HINT
    before = len(ai.requests)
    hint(learner)
    assert len(ai.requests) == before + 1  # the whole hint is one AI call
    assert "好きな食べ物は何ですか。" in ai.last_prompt
    assert "한국어" in ai.last_prompt and "English" not in ai.last_prompt


def test_a_learner_can_be_taught_what_they_want_to_say(learner, ai):
    ai.reply = HINT  # even if the AI explains the question again
    h = hint(learner, say="저는 초밥을 좋아해요")
    assert "저는 초밥을 좋아해요" in ai.last_prompt
    assert "好きな食べ物は何ですか。" in ai.last_prompt
    assert h["reply"]["japanese"] == "寿司が好きです。"
    assert (h["meaning"], h["words"], h["others"]) == ("", [], [])


def test_what_the_learner_wants_to_say_is_limited(learner, ai):
    ai.reply = HINT
    hint(learner, say="가" * 300 + "나")
    assert "가" * 300 in ai.last_prompt and "나" not in ai.last_prompt


def test_another_hint_avoids_replies_already_shown(learner, ai):
    ai.reply = HINT
    hint(learner)
    assert "寿司が好きです。" not in ai.last_prompt
    hint(learner, avoid=["寿司が好きです。"])
    assert "寿司が好きです。" in ai.last_prompt


def test_a_breakdown_that_does_not_match_the_reply_is_left_out(learner, ai):
    wrong = {**HINT["reply"], "parts": [{"japanese": "ラーメン", "meaning": "라면"}]}
    ai.reply = {**HINT, "reply": wrong}
    h = hint(learner)
    assert h["reply"]["japanese"] == "寿司が好きです。"
    assert h["reply"]["parts"] == []


@pytest.mark.parametrize("broken", [
    {"words": "食べ物"}, {"words": [None, {"word": 5, "meaning": "x"}, {"word": "食べ物"}]},
    {"pattern": []}, {"pattern": {"japanese": "", "meaning": "x"}}, {"others": [{"japanese": "はい"}, 3]},
    {"meaning": ["x"]}])
def test_unusable_extras_are_left_out(learner, ai, broken):
    ai.reply = {**HINT, **broken}
    h = hint(learner)
    [name] = broken
    assert not h[name]
    assert h["reply"]["japanese"] == "寿司が好きです。"


@pytest.mark.parametrize("reply", ["not json", {}, [], {"reply": "寿司"}, {"reply": {"japanese": "はい"}},
                                   {"reply": {"japanese": 5, "translation": "x"}}])
def test_a_hint_without_a_usable_reply_is_empty(learner, ai, reply):
    ai.reply = reply
    assert hint(learner)["reply"] is None


def test_an_unreachable_ai_gives_an_empty_hint(learner, ai):
    ai.close()
    assert hint(learner)["reply"] is None
    ai.close = lambda: None


def test_greetings_are_spelled_as_they_are_said(learner, ai):
    for text, said in (("こんにちは。", "konnichiwa."), ("こんばんは。", "konbanwa.")):
        ai.reply = {"reply": {"japanese": text, "translation": "안녕하세요"}}
        assert hint(learner)["reply"]["romaji"] == said


@pytest.mark.parametrize("text, said", [("何がありますか。", "nani ga arimasu ka."), ("何にしますか。", "nani ni shimasu ka."),
                                        ("何を食べますか。", "nani o tabemasu ka."), ("何ですか。", "nan desu ka.")])
def test_what_is_read_as_it_is_said(learner, ai, text, said):
    ai.reply = {"reply": {"japanese": text, "translation": "?"}}
    assert hint(learner)["reply"]["romaji"] == said
