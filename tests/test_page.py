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
