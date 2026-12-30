"""The page in a real browser, used the way a learner uses it.

Only behaviour that lives in the page is tested here; server rules have their own tests.
"""
import os
import socket
import threading

import pytest
import uvicorn
from playwright.sync_api import Error, expect, sync_playwright

# each tab, and something that appears once it has loaded
TABS = {"home": ".scen-card", "review": "#fc", "vocab": "#vocab-list >> text=寿司", "dict": "#dict-search",
        "progress": "#progress-stats > *", "settings": "#phone-setup:not(:has-text('Checking…'))"}


@pytest.fixture(scope="module")
def chrome():
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="chrome")
        except Error as e:
            if os.environ.get("CI") or "is not found" not in str(e):
                raise
            pytest.skip("Google Chrome is not installed")
        yield browser
        browser.close()


@pytest.fixture
def kaiwa(start_instance, ai, jmdict, monkeypatch):
    """A running instance, as an API client whose `url` a browser can open."""
    client = start_instance(KAIWA_OLLAMA_URL=ai.url)
    jmdict()
    from server import tts
    monkeypatch.setattr(tts, "ENGINES", {k: (label, "http://127.0.0.1:9") for k, (label, _) in tts.ENGINES.items()})
    client.post("/api/settings", json={"auto_play": False})

    sock = socket.create_server(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(client.app, log_level="warning"))
    thread = threading.Thread(target=server.run, args=([sock],), daemon=True)
    thread.start()
    client.url = f"http://127.0.0.1:{sock.getsockname()[1]}"
    yield client
    server.should_exit = True
    thread.join(10)
    sock.close()


@pytest.fixture
def open_page(chrome, kaiwa):
    """Open Kaiwa. Any script error or failed request fails the test."""
    contexts, problems = [], []

    def open_(**context_options):
        # a service worker could answer with a cached page and hide a change
        context = chrome.new_context(service_workers="block", **context_options)
        contexts.append(context)
        page = context.new_page()
        page.on("pageerror", lambda e: problems.append(f"script error: {e}"))
        page.on("response", lambda r: r.status >= 400 and problems.append(f"{r.status} {r.url}"))
        page.clock.install()
        page.goto(kaiwa.url)
        expect(page.locator("#health")).to_contain_text("LLM")
        return page
    yield open_
    for context in contexts:
        context.close()
    assert problems == []


@pytest.fixture
def learner(kaiwa):
    """The instance after the welcome questions, reading in Korean."""
    kaiwa.put("/api/profile", json={"name": "Aki", "jlpt_level": "N5", "interests": "", "goals": ""})
    kaiwa.post("/api/settings", json={"support_language": "ko"})
    return kaiwa


def tab(page, view):
    page.locator(f".nav-btn[data-view={view}]").click()
    expect(page.locator(f"#view-{view}")).to_be_visible()


def search(page, text, *, found):
    page.locator("#dict-search").fill(text)
    page.clock.run_for(250)  # the pause before a search starts
    expect(page.locator(".dict-form").first).to_have_text(found)


def record_translated(page):
    """A list that grows with each word the page sends to be translated."""
    words = []
    page.on("request", lambda r: r.url.endswith("/api/dictionary/translate")
            and words.extend(w["word"] for w in r.post_data_json["words"]))
    return words


def test_a_new_learner_gets_from_the_welcome_questions_to_home(kaiwa, open_page):
    page = open_page()
    page.locator("#ob-name").fill("Aki")
    page.locator("#ob-start").click()
    expect(page.locator("#onboard-modal")).to_be_hidden()
    expect(page.locator("#greeting")).to_contain_text("Aki")
    assert kaiwa.get("/api/profile").json()["name"] == "Aki"


@pytest.mark.parametrize("size", [{"width": 1280, "height": 800}, {"width": 360, "height": 740}], ids=["desktop", "phone"])
def test_every_tab_opens_and_fits_the_screen(learner, open_page, size):
    learner.post("/api/vocab", json={"word": "寿司", "reading": "すし", "meaning": "sushi"})
    page = open_page(viewport=size)
    for view, loaded in TABS.items():
        tab(page, view)
        expect(page.locator(loaded).first).to_be_visible()
        for part in ("html", "#main", f"#view-{view}"):
            wide, room = page.locator(part).evaluate("e => [e.scrollWidth, e.clientWidth]")
            assert wide <= room, f"{part} scrolls sideways in {view}"


def test_a_chat_message_is_translated_again_after_the_language_changes(learner, ai, open_page):
    page = open_page()
    ai.reply = "寿司が好きですか。"
    page.locator("#card-free").click()
    message = page.locator("#messages .msg.ai")
    expect(message.locator(".act-trans")).to_be_visible()

    ai.reply = {"translation": "초밥을 좋아해요?"}
    message.locator(".act-trans").click()
    expect(message.locator(".trans-line")).to_have_text("초밥을 좋아해요?")
    message.locator(".act-trans").click()
    expect(message.locator(".trans-line")).to_be_hidden()

    tab(page, "settings")
    expect(page.locator(TABS["settings"])).to_be_visible()
    expect(page.locator("#set-support-language")).to_have_value("ko")
    page.locator("#set-support-language").select_option("zh-TW")
    page.locator("#save-settings").click()
    expect(page.locator("#settings-saved")).to_be_visible()

    page.locator("#resume-pill").click()
    ai.reply = {"translation": "你喜歡壽司嗎？"}
    message.locator(".act-trans").click()
    expect(message.locator(".trans-line")).to_have_text("你喜歡壽司嗎？")


def test_a_reply_answers_what_the_learner_typed(learner, ai, open_page):
    page = open_page()
    ai.reply = "こんにちは。"
    page.locator("#card-free").click()
    expect(page.locator(".act-trans")).to_have_count(1)
    ai.reply = lambda request: {"has_errors": False} if request.get("format") == "json" else "いいですね。"
    page.locator("#chat-input").fill("寿司が好きです")
    page.locator("#send-btn").click()
    expect(page.locator("#messages .msg.user")).to_contain_text("寿司が好きです")
    expect(page.locator(".act-trans")).to_have_count(2)
    expect(page.locator("#messages .msg.ai .bubble").last).to_contain_text("いいですね")


def test_a_translation_is_kept_when_the_search_is_cleared_while_it_loads(learner, ai, open_page):
    release = threading.Event()

    def slowly(request):
        release.wait(10)
        return {"translations": {"1": "초밥"}}
    ai.reply = slowly
    page = open_page()
    translated = record_translated(page)
    tab(page, "dict")
    search(page, "寿司", found="寿司")
    expect(page.locator(".dict-meaning")).to_have_text("sushi")  # the English doesn't wait
    page.clock.run_for(750)
    expect(page.locator("#dict-translate-more")).to_have_text("Translating…")

    page.locator("#dict-search").fill("")
    page.clock.run_for(250)
    expect(page.locator(".dict-entry")).to_have_count(0)
    with page.expect_response("**/api/dictionary/translate"):
        release.set()

    search(page, "寿司", found="寿司")
    expect(page.locator(".dict-meaning")).to_contain_text("초밥")
    page.clock.run_for(750)
    assert translated == ["寿司"]


def test_only_the_word_the_learner_finished_typing_is_translated(learner, ai, open_page):
    ai.reply = {"translations": {"1": "먹다"}}
    page = open_page()
    translated = record_translated(page)
    tab(page, "dict")
    search(page, "寿司", found="寿司")
    page.clock.run_for(600)  # not yet the pause that sends it to the AI
    search(page, "食べる", found="食べる")
    page.clock.run_for(750)
    expect(page.locator(".dict-meaning")).to_contain_text("먹다")
    assert translated == ["食べる"]


def test_reading_in_english_never_asks_the_ai(learner, ai, open_page):
    learner.post("/api/settings", json={"support_language": "en"})
    page = open_page()
    translated = record_translated(page)
    tab(page, "dict")
    search(page, "寿司", found="寿司")
    page.clock.run_for(5000)
    assert translated == [] and ai.requests == []


HINT = {
    "meaning": "좋아하는 음식이 뭐예요?", "words": [{"word": "食べ物", "meaning": "음식"}],
    "reply": {"japanese": "寿司が好きです。", "translation": "초밥을 좋아해요.",
              "parts": [{"japanese": "寿司", "meaning": "초밥"}, {"japanese": "が", "meaning": "을"},
                        {"japanese": "好きです", "meaning": "좋아해요"}]},
    "pattern": {"japanese": "〜が好きです", "meaning": "〜을 좋아해요", "swaps": [{"japanese": "ラーメン", "meaning": "라면"}]},
    "others": [{"japanese": "何でも好きです。", "translation": "뭐든지 좋아해요."}],
}


@pytest.fixture
def chat(learner, ai, open_page):
    """Open a chat in which the tutor has asked something."""
    def open_(**context_options):
        page = open_page(**context_options)
        ai.reply = lambda request: HINT if request.get("format") == "json" else "好きな食べ物は何ですか。"
        page.locator("#card-free").click()
        expect(page.locator(".act-trans")).to_have_count(1)
        return page
    return open_


def ask_for_hint(page):
    page.get_by_role("button", name="Not sure what to say?").click()


def test_a_hint_explains_the_question_and_teaches_a_reply(learner, ai, chat):
    page = chat()
    ask_for_hint(page)
    hints = page.locator("#hints")
    expect(hints).to_contain_text("좋아하는 음식이 뭐예요?")
    expect(hints.locator(".hint-main").first).to_contain_text("sushi ga suki desu.")
    expect(hints.locator(".hint-reply .hint-piece")).to_have_count(3)
    expect(hints.get_by_text("뭐든지 좋아해요.")).to_be_hidden()  # folded until asked for
    hints.get_by_text("Other ways to answer").click()
    expect(hints.get_by_text("뭐든지 좋아해요.")).to_be_visible()

    hints.get_by_role("button", name="Use this").click()
    expect(page.locator("#chat-input")).to_have_value("寿司が好きです。")
    expect(hints).to_be_hidden()
    expect(page.locator(".msg.user")).to_have_count(0)  # the learner decides when to send


def test_a_hint_is_kept_until_the_conversation_moves_on(learner, ai, chat):
    page = chat()
    ask_for_hint(page)
    expect(page.locator(".hint-reply")).to_be_visible()
    asked = len(ai.requests)
    page.get_by_role("button", name="Close", exact=True).click()
    ask_for_hint(page)
    expect(page.locator(".hint-reply")).to_be_visible()
    assert len(ai.requests) == asked

    ai.reply = lambda request: ({**HINT, "meaning": "언제 먹어요?"} if request.get("format") == "json" else "いつ食べますか。")
    page.locator("#chat-input").fill("寿司です")
    page.locator("#send-btn").click()
    expect(page.locator("#hints")).to_be_hidden()
    expect(page.locator(".act-trans")).to_have_count(2)
    ask_for_hint(page)
    expect(page.locator("#hints")).to_contain_text("언제 먹어요?")


def test_a_learner_is_taught_what_they_want_to_say(learner, ai, chat):
    page = chat()
    ask_for_hint(page)
    expect(page.locator(".hint-reply")).to_be_visible()
    ai.reply = {"reply": {"japanese": "昨日ラーメンを食べました。", "translation": "어제 라면을 먹었어요."}}
    page.get_by_label("Want to say something else?").fill("어제 라면을 먹었어요")
    page.get_by_role("button", name="Teach me").click()
    expect(page.locator(".hint-reply")).to_contain_text("어제 라면을 먹었어요.")
    expect(page.locator("#hints")).to_contain_text("좋아하는 음식이 뭐예요?")  # what the tutor said stays
    assert "어제 라면을 먹었어요" in ai.last_prompt


def test_another_hint_teaches_a_different_reply(learner, ai, chat):
    page = chat()
    ask_for_hint(page)
    expect(page.locator(".hint-reply")).to_contain_text("초밥을 좋아해요.")
    ai.reply = {**HINT, "reply": {"japanese": "カレーです。", "translation": "카레예요."}}
    page.get_by_role("button", name="Try another").click()
    expect(page.locator(".hint-reply")).to_contain_text("카레예요.")
    assert "寿司が好きです。" in ai.last_prompt


def test_a_failed_hint_can_be_tried_again(learner, ai, chat):
    page = chat()
    ai.reply = {}
    ask_for_hint(page)
    expect(page.get_by_role("alert").filter(has_text="Couldn't make a hint")).to_be_visible()
    ai.reply = HINT
    page.get_by_role("button", name="Try again").click()
    expect(page.locator(".hint-reply")).to_contain_text("초밥을 좋아해요.")


def test_a_key_word_can_be_saved(learner, ai, chat):
    page = chat()
    ask_for_hint(page)
    page.locator("#hints").get_by_title("Save to My Words").click()
    expect(page.locator("#hints [data-act=save] use")).to_have_attribute("href", "/static/icons.svg#check")
    [word] = learner.get("/api/vocab").json()["vocab"]
    assert (word["word"], word["reading"], word["meaning"]) == ("食べ物", "たべもの", "음식")


def test_the_hint_button_lights_up_only_for_a_learner_who_is_stuck(learner, ai, chat):
    page = chat()
    button = page.locator("#hint-btn")
    page.clock.run_for(19_000)
    assert "nudge" not in button.get_attribute("class")
    page.clock.run_for(1_000)
    assert "nudge" in button.get_attribute("class")
    expect(page.locator("#hints")).to_be_hidden()
    page.locator("#chat-input").fill("す")
    assert "nudge" not in button.get_attribute("class")
    page.clock.run_for(60_000)
    assert "nudge" not in button.get_attribute("class")


def test_a_hint_fits_a_phone_and_leaves_the_question_visible(learner, ai, chat):
    page = chat(viewport={"width": 360, "height": 640}, has_touch=True, is_mobile=True)
    ask_for_hint(page)
    expect(page.locator(".hint-reply")).to_be_visible()
    page.evaluate("document.querySelectorAll('#hints details').forEach(d => d.open = true)")
    for part in ("html", "#hints"):
        wide, room = page.locator(part).evaluate("e => [e.scrollWidth, e.clientWidth]")
        assert wide <= room, part
    expect(page.locator(".msg.ai .bubble")).to_be_in_viewport()
    expect(page.locator("#send-btn")).to_be_in_viewport()
    page.get_by_role("button", name="Use this").click()
    expect(page.locator("#chat-input")).not_to_be_focused()


WARMUP = {"phrases": [{"japanese": "コーヒーをください。", "meaning": "커피 주세요."}, {"japanese": "はい。", "meaning": "네."}]}


@pytest.fixture
def newcomer(learner, ai):
    learner.put("/api/profile", json={"jlpt_level": "starter"})
    ai.reply = lambda request: WARMUP if request.get("format") == "json" else "コーヒーですか。"
    return learner


def test_a_new_learner_can_choose_starting_out(kaiwa, open_page):
    page = open_page()
    page.locator("#ob-level").get_by_text("Starting out").click()
    page.locator("#ob-start").click()
    expect(page.locator("#onboard-modal")).to_be_hidden()
    profile = kaiwa.get("/api/profile").json()
    assert profile["jlpt_level"] == "starter"
    assert (profile["settings"]["auto_translate"], profile["settings"]["romaji"]) == (True, True)


def test_switching_to_starting_out_shows_what_it_turns_on(learner, open_page):
    page = open_page()
    tab(page, "settings")
    expect(page.locator(TABS["settings"])).to_be_visible()
    page.locator("#set-level").get_by_text("Starting out").click()
    expect(page.locator("#set-autotranslate")).to_be_checked()
    expect(page.locator("#set-romaji")).to_be_checked()
    page.locator("#set-autotranslate").uncheck()  # their choice wins
    page.locator("#save-settings").click()
    expect(page.locator("#settings-saved")).to_be_visible()
    settings = learner.get("/api/profile").json()["settings"]
    assert (settings["auto_translate"], settings["romaji"]) == (False, True)


def test_reading_aids_are_remembered(learner, ai, open_page):
    ai.reply = "こんにちは。"
    page = open_page()
    page.locator("#card-free").click()
    expect(page.locator(".act-trans")).to_have_count(1)
    with page.expect_response("**/api/settings"):
        page.locator("#tgl-romaji").check()
    page.reload()
    tab(page, "settings")
    expect(page.locator(TABS["settings"])).to_be_visible()
    page.locator("#save-settings").click()
    expect(page.locator("#settings-saved")).to_be_visible()
    settings = learner.get("/api/profile").json()["settings"]
    assert (settings["romaji"], settings["furigana"]) == (True, True)


def test_a_warm_up_comes_before_the_conversation(newcomer, open_page):
    page = open_page()
    page.locator("#card-free").click()
    expect(page.locator(".warmup")).to_contain_text("koohii o kudasai.")
    expect(page.locator(".msg")).to_have_count(0)
    expect(page.locator(".composer")).to_be_hidden()
    page.get_by_role("button", name="Start talking").click()
    expect(page.locator(".msg.ai .act-trans")).to_have_count(1)
    expect(page.locator(".composer")).to_be_visible()
    expect(page.locator(".warmup")).to_contain_text("커피 주세요.")  # still there to look back at


def test_a_warm_up_can_be_skipped_while_it_loads(newcomer, ai, open_page):
    release = threading.Event()

    def slowly(request):
        if request.get("format") == "json":
            release.wait(10)
            return WARMUP
        return "コーヒーですか。"
    ai.reply = slowly
    page = open_page()
    page.locator("#card-free").click()
    page.get_by_role("button", name="Skip").click()
    with page.expect_response("**/warmup"):
        release.set()
    expect(page.locator(".msg.ai .act-trans")).to_have_count(1)
    expect(page.locator(".warmup")).to_have_count(0)


def test_a_failed_warm_up_goes_straight_to_the_conversation(newcomer, ai, open_page):
    ai.reply = lambda request: {} if request.get("format") == "json" else "コーヒーですか。"
    page = open_page()
    page.locator("#card-free").click()
    expect(page.locator(".msg.ai .act-trans")).to_have_count(1)
    expect(page.locator(".composer")).to_be_visible()


def test_other_levels_start_talking_at_once(learner, ai, open_page):
    ai.reply = "こんにちは。"
    page = open_page()
    asked = []
    page.on("request", lambda r: asked.append(r.url) if r.url.endswith("/warmup") else None)
    page.locator("#card-free").click()
    expect(page.locator(".msg.ai .act-trans")).to_have_count(1)
    assert asked == []


def test_a_warm_up_fits_a_phone(newcomer, open_page):
    page = open_page(viewport={"width": 360, "height": 640}, has_touch=True, is_mobile=True)
    page.locator("#card-free").click()
    expect(page.get_by_role("button", name="Start talking")).to_be_visible()
    wide, room = page.locator("#messages").evaluate("e => [e.scrollWidth, e.clientWidth]")
    assert wide <= room
