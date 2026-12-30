"""The starting-out level, for learners who can't read Japanese yet, and its warm-up."""
import sqlite3

import pytest

WARMUP = {"phrases": [{"japanese": "コーヒーをください。", "meaning": "커피 주세요."},
                      {"japanese": "はい。", "meaning": "네."}, {"japanese": "いいえ。", "meaning": "아니요."}]}


@pytest.fixture
def learner(start_instance, ai):
    client = start_instance(KAIWA_OLLAMA_URL=ai.url)
    client.put("/api/profile", json={"jlpt_level": "starter"})
    client.post("/api/settings", json={"support_language": "ko"})
    return client


def start(client, mode="free_chat", **options):
    return client.post("/api/sessions", json={"mode": mode, **options}).json()["session_id"]


def warm_up(client, sid):
    r = client.post(f"/api/sessions/{sid}/warmup")
    assert r.status_code == 200
    return r.json()["phrases"]


def tutor_opens(client, ai, sid):
    """What the tutor is told before its first message."""
    ai.reply = "コーヒーですか。"
    client.post("/api/chat", json={"session_id": sid})
    return ai.last_prompt


def test_the_tutor_asks_only_what_a_new_learner_can_answer(learner, ai):
    told = tutor_opens(learner, ai, start(learner))
    assert "cannot read Japanese yet" in told
    assert "はい／いいえ" in told
    assert "1-3 sentences" not in told
    learner.put("/api/profile", json={"jlpt_level": "N5"})
    told = tutor_opens(learner, ai, start(learner))
    assert "はい／いいえ" not in told and "1-3 sentences" in told


@pytest.mark.parametrize("ask", [
    lambda c, sid, message: c.post("/api/hint", json={"session_id": sid}),
    lambda c, sid, message: c.post("/api/correct", json={"message_id": message}),
    lambda c, sid, message: c.post(f"/api/sessions/{sid}/end")], ids=["hint", "correction", "report"])
def test_other_help_describes_the_level_in_words(learner, ai, ask):
    sid = start(learner)
    ai.reply = "はい。"
    learner.post("/api/chat", json={"session_id": sid, "text": "はい"})
    message = learner.get(f"/api/sessions/{sid}/messages").json()["messages"][0]["id"]
    ai.reply = {}
    ask(learner, sid, message)
    assert "complete beginner" in ai.last_prompt
    assert "starter" not in ai.last_prompt


def test_a_warm_up_teaches_phrases_for_the_scene(learner, ai):
    ai.reply = WARMUP
    phrases = warm_up(learner, start(learner, "roleplay", scenario_id="cafe"))
    assert [(p["japanese"], p["romaji"], p["meaning"]) for p in phrases] == [
        ("コーヒーをください。", "koohii o kudasai.", "커피 주세요."), ("はい。", "hai.", "네."), ("いいえ。", "iie.", "아니요.")]
    assert phrases[0]["tokens"]
    assert "At a Café" in ai.last_prompt and "한국어" in ai.last_prompt


def test_the_tutor_opens_with_something_the_phrases_answer(learner, ai):
    sid = start(learner)
    ai.reply = WARMUP
    warm_up(learner, sid)
    assert "コーヒーをください。" in tutor_opens(learner, ai, sid)
    assert "コーヒーをください。" not in tutor_opens(learner, ai, start(learner))


@pytest.mark.parametrize("reply", ["not json", {}, [], {"phrases": "はい"}, {"phrases": [{"japanese": "はい"}, None]}])
def test_an_unusable_warm_up_is_empty_and_the_conversation_still_starts(learner, ai, reply):
    sid = start(learner)
    ai.reply = reply
    assert warm_up(learner, sid) == []
    assert "just practised" not in tutor_opens(learner, ai, sid)


def test_an_unreachable_ai_gives_no_warm_up(start_instance):
    client = start_instance()
    client.put("/api/profile", json={"jlpt_level": "starter"})
    assert warm_up(client, start(client)) == []


@pytest.mark.parametrize("level, mode", [("N5", "free_chat"), ("starter", "story"), ("starter", "call")])
def test_only_starting_out_chats_have_a_warm_up(learner, ai, level, mode):
    learner.put("/api/profile", json={"jlpt_level": level})
    ai.reply = WARMUP
    assert warm_up(learner, start(learner, mode)) == []
    assert ai.requests == []


def test_a_warm_up_needs_a_session(learner):
    assert learner.post("/api/sessions/999/warmup").status_code == 404


def test_a_database_from_before_warm_ups_is_upgraded(learner, start_instance, ai, tmp_path):
    ai.reply = "こんにちは。"
    sid = start(learner)
    learner.post("/api/chat", json={"session_id": sid})
    old = tmp_path / "older" / "kaiwa.db"
    old.parent.mkdir()
    old.write_bytes(learner.get("/api/backup/export").content)
    con = sqlite3.connect(old)
    con.execute("ALTER TABLE sessions DROP COLUMN warmup")
    con.commit()
    con.close()
    client = start_instance("older", KAIWA_OLLAMA_URL=ai.url)
    assert client.get(f"/api/sessions/{sid}/messages").json()["messages"][0]["text"] == "こんにちは。"
    ai.reply = WARMUP
    assert len(warm_up(client, start(client))) == 3
