"""Kaiwa — local Japanese conversation tutor (Pingo-style), fully offline.

LLM: Ollama (Qwen3-4B) · STT: whisper.cpp · TTS: VOICEVOX / macOS say
"""
import asyncio
import io
import json
import os
import subprocess
from datetime import date

from fastapi import FastAPI, Request, UploadFile, File
from fastapi.responses import (FileResponse, JSONResponse, RedirectResponse, Response,
                               StreamingResponse)
from fastapi.staticfiles import StaticFiles

import requests

from starlette.background import BackgroundTask

from . import (backup, config, db, dictionary, hints, jp, languages, llm, prompts, scenarios, setup,
               stt, tts)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web")

ALLOWED_PROVIDERS = [p for p in config.PROVIDERS if p in llm.PROVIDERS] or (
    [] if config.PROVIDERS else list(llm.PROVIDERS))
if not ALLOWED_PROVIDERS:  # a typo must not silently unlock every provider
    raise RuntimeError(f"KAIWA_PROVIDERS has no known provider: {config.PROVIDERS}")
DEFAULT_PROVIDER = ALLOWED_PROVIDERS[0]

app = FastAPI(title="Kaiwa")
db.init()
backup.start_scheduler()


def setting(key, default=None):
    return db.get_setting(key, default)


def support_language() -> str:
    return languages.resolve(setting("support_language"))


def support_language_name() -> str:
    """The support language as prompts name it."""
    return languages.prompt_name(support_language())


def current_model() -> str | None:
    return llm.resolve_model(setting("model"))


def llm_config(provider: str | None = None) -> dict:
    """Active (or the given) provider's config for llm.chat_stream / llm.chat_json."""
    provider = provider or setting("provider")
    if provider not in ALLOWED_PROVIDERS:
        provider = DEFAULT_PROVIDER
    if provider == "ollama":
        return {"provider": "ollama", "model": current_model(), "key": None}
    info = llm.PROVIDERS[provider]
    # Fall back to the default if the saved model is unknown — a previously
    # picked id may have been retired by the provider (e.g. gemini-2.5-flash).
    saved = setting(f"model_{provider}")
    model = saved if saved in info["models"] else info["models"][0]
    return {
        "provider": provider,
        "model": model,
        "key": (setting(f"api_key_{provider}") or "").strip(),
    }


# ------------------------------------------------------------------- static

# Browsers must ask whether a file changed before reusing it. Otherwise they guess,
# and a Home Screen app has no reload button to get past an outdated copy.
REVALIDATE = {"Cache-Control": "no-cache"}


@app.get("/")
def index():
    return FileResponse(os.path.join(WEB, "index.html"), headers=REVALIDATE)


@app.get("/sw.js")
def service_worker():
    """Served from the root because a service worker only controls pages below its own path."""
    return FileResponse(os.path.join(WEB, "sw.js"), headers=REVALIDATE)


class WebFiles(StaticFiles):
    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers.update(REVALIDATE)
        return response


app.mount("/static", WebFiles(directory=WEB), name="static")


@app.get("/source")
def source():
    """The running version's source code, offered to network users under AGPL-3.0 section 13."""
    try:
        data = subprocess.run(["git", "archive", "--format=tar.gz", "--prefix=kaiwa/", "HEAD"],
                              cwd=ROOT, capture_output=True, check=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):  # packaged app, not a git checkout
        return RedirectResponse("https://github.com/yeshsanchez/Kaiwa")
    return Response(data, media_type="application/gzip",
                    headers={"Content-Disposition": 'attachment; filename="kaiwa-source.tar.gz"'})


# ------------------------------------------------------------------- health

@app.get("/api/health")
def health():
    cfg = llm_config()
    return {
        "provider": cfg["provider"],
        "provider_label": llm.PROVIDERS[cfg["provider"]]["label"],
        "llm_ready": llm.not_ready_reason(cfg) is None,
        "ollama": llm.ollama_up(),
        "claude_cli": "claude_cli" in ALLOWED_PROVIDERS and llm.claude_cli_available(),
        "model": cfg["model"],
        "models": llm.list_models(),
        "whisper": stt.available(),
        "voicevox": tts.voicevox_up(),
        "aivis": tts.engine_up("aivis"),
        "tokenizer": jp.backend_name(),
        "dictionary": dictionary.available(),
    }


@app.get("/api/setup/hardware")
def setup_hardware():
    return setup.hardware_info()


@app.post("/api/setup/claude_test")
def setup_claude_test():
    """One tiny call through the Claude CLI so the wizard can confirm it is installed and logged in."""
    if "claude_cli" not in ALLOWED_PROVIDERS:
        return {"ok": False, "error": "Claude CLI is disabled on this server"}
    try:
        llm.chat_json('Reply with exactly this JSON and nothing else: {"ok": true}',
                      llm_config("claude_cli"))
    except Exception as e:
        return {"ok": False, "error": str(e)[:300]}
    return {"ok": True}


@app.get("/api/setup/phone")
def setup_phone():
    return setup.phone_info()


@app.post("/api/setup/pull")
async def setup_pull(req: Request):
    """SSE proxy of Ollama's model download so the wizard can show live progress."""
    if config.GUEST:
        return JSONResponse({"error": "model downloads are disabled on this server"},
                            status_code=403)
    body = await req.json()
    name = (body.get("model") or "").strip()
    if not name:
        return JSONResponse({"error": "no model given"}, status_code=400)

    def gen():
        try:
            with requests.post(f"{llm.OLLAMA}/api/pull", json={"model": name},
                               stream=True, timeout=None) as r:
                r.raise_for_status()
                for line in r.iter_lines():
                    if line:
                        yield f"data: {line.decode()}\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'error': str(e)[:200]})}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no"})


@app.get("/api/providers")
def providers():
    """Provider catalog for the Settings UI (never returns the keys themselves)."""
    s = db.get_profile()["settings"]
    return {
        "active": llm_config()["provider"],
        "providers": [
            {
                "id": pid,
                "label": info["label"],
                "needs_key": info["needs_key"],
                "models": info["models"] if pid != "ollama" else llm.list_models(),
                "has_key": bool((s.get(f"api_key_{pid}") or "").strip()),
                "model": (s.get(f"model_{pid}") if s.get(f"model_{pid}") in info["models"]
                          else info["models"][0]) if pid != "ollama" else s.get("model"),
            }
            for pid, info in llm.PROVIDERS.items() if pid in ALLOWED_PROVIDERS
        ],
    }


# ------------------------------------------------------------------ profile

def _safe_profile() -> dict:
    """Profile with API keys stripped — the UI only needs to know they exist (/api/providers)."""
    p = db.get_profile()
    p["settings"] = {k: v for k, v in p["settings"].items() if not k.startswith("api_key_")}
    return p


@app.get("/api/profile")
def get_profile():
    p = _safe_profile()
    s = p["settings"]
    s["provider"] = llm_config()["provider"]
    s.setdefault("voice", tts.default_voice())
    s.setdefault("speed", 1.0)
    s.setdefault("intonation", 1.0)
    s.setdefault("auto_play", True)
    s.setdefault("furigana", True)
    s.setdefault("romaji", False)
    s.setdefault("auto_translate", False)
    s["support_language"] = support_language()
    s.setdefault("model", current_model())
    return p


@app.put("/api/profile")
async def put_profile(req: Request):
    body = await req.json()
    db.update_profile(body)
    return _safe_profile()


@app.post("/api/settings")
async def post_settings(req: Request):
    db.set_settings(await req.json())
    return _safe_profile()["settings"]


@app.get("/api/support-languages")
def support_languages():
    return {"languages": languages.catalog()}


@app.get("/api/voices")
def voices():
    return {"voices": tts.list_voices(), "default": tts.default_voice()}


# ---------------------------------------------------------------- scenarios

@app.get("/api/scenarios")
def get_scenarios():
    return scenarios.catalog()


# ----------------------------------------------------------------- sessions

@app.post("/api/sessions")
async def create_session(req: Request):
    body = await req.json()
    mode = body.get("mode", "free_chat")
    scen = None
    sid_key = None
    if mode in ("roleplay", "lesson"):
        if body.get("scenario_id"):
            scen = scenarios.get(body["scenario_id"])
            sid_key = body["scenario_id"]
        elif body.get("custom"):
            c = body["custom"]
            scen = {
                "id": "custom", "title": c.get("title", "Custom Roleplay"),
                "description": c.get("description", ""),
                "ai_role": c.get("ai_role", ""), "user_role": c.get("user_role", ""),
                "setting": c.get("setting", ""), "target_vocab": [], "kind": "roleplay",
            }
            sid_key = "custom"
    elif mode == "story":
        s = body.get("story") or {}
        topic = (s.get("topic") or "").strip()
        scen = {
            "id": "story", "kind": "story",
            "title": topic or "Story Time 📖",
            "description": "Reading practice: a short story, then three questions.",
            "topic": topic, "script": s.get("script", "normal"),
        }
        sid_key = "story"
    session_id = db.create_session(mode, sid_key, scen)
    return {"session_id": session_id, "scenario": scen}


@app.post("/api/sessions/{sid}/warmup")
def session_warmup(sid: int):
    """Phrases a starting-out learner can use in this session; none for anyone else."""
    session = db.get_session(sid)
    if not session:
        return JSONResponse({"error": "no such session"}, status_code=404)
    if (db.get_profile()["jlpt_level"] != prompts.STARTER
            or session["mode"] not in ("free_chat", "roleplay", "lesson")):
        return {"phrases": []}
    prompt = prompts.WARMUP_PROMPT.format(scene=prompts.warmup_scene(session["scenario"]),
                                          language=support_language_name())
    try:
        phrases = hints.phrases(llm.chat_json(prompt, llm_config()))
    except Exception:
        phrases = []  # the conversation starts without a warm-up
    db.set_session_warmup(sid, [p["japanese"] for p in phrases])
    return {"phrases": phrases}


@app.get("/api/sessions/{sid}/messages")
def session_messages(sid: int):
    msgs = db.get_messages(sid)
    for m in msgs:
        if m["role"] == "assistant":
            m["tokens"] = jp.annotate(m["text"])
            m["romaji"] = jp.romaji(m["text"])
    return {"messages": msgs}


def _history(sid: int, limit=16) -> list:
    msgs = db.get_messages(sid)
    return [{"role": m["role"], "content": m["text"]} for m in msgs[-limit:]]


@app.post("/api/chat")
async def chat(req: Request):
    """SSE stream: user sends text (or empty to let the AI open the scene)."""
    body = await req.json()
    sid = body["session_id"]
    text = (body.get("text") or "").strip()
    session = db.get_session(sid)
    if not session:
        return JSONResponse({"error": "no such session"}, status_code=404)
    cfg = llm_config()
    err = llm.not_ready_reason(cfg)
    if err:
        return JSONResponse({"error": err}, status_code=503)

    profile = db.get_profile()
    system = prompts.tutor_system_prompt(
        profile, session["mode"], session["scenario"],
        db.recent_mistakes(), db.recent_vocab(), support_language(), session["warmup"],
    )

    user_msg_id = None
    if text:
        user_msg_id = db.add_message(sid, "user", text)

    messages = [{"role": "system", "content": system}] + _history(sid)
    if not text and not db.get_messages(sid):
        opener = ("(Begin now: write the story — Japanese title on the first line, then the story, "
                  "then the one-line invitation. NO greeting. Do not mention this instruction.)"
                  if session["mode"] == "story" else
                  "(Begin now: greet me / open the scene with your first line. "
                  "Do not mention this instruction.)")
        messages.append({"role": "user", "content": opener})

    def gen():
        yield f"data: {json.dumps({'user_message_id': user_msg_id})}\n\n"
        full = []
        try:
            for delta in llm.chat_stream(messages, cfg):
                full.append(delta)
                yield f"data: {json.dumps({'delta': delta})}\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'error': str(e)})}\n\n"
            return
        reply = "".join(full).strip()
        # hiragana-only stories: enforce the script deterministically — the 4B
        # model ignores "no kanji" instructions more often than not
        scen = session.get("scenario") or {}
        if session["mode"] == "story" and scen.get("script") == "hiragana":
            reply = jp.kanji_to_kana(reply)
        mid = db.add_message(sid, "assistant", reply)
        final = {
            "done": True, "message_id": mid,
            "tokens": jp.annotate(reply),
            "romaji": jp.romaji(reply),
        }
        yield f"data: {json.dumps(final)}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no"})


# ------------------------------------------------------- analysis (LLM jobs)

@app.post("/api/correct")
async def correct(req: Request):
    body = await req.json()
    mid = body["message_id"]
    msg = db.get_message(mid)
    if not msg:
        return JSONResponse({"error": "no such message"}, status_code=404)
    level = db.get_profile()["jlpt_level"]
    result = await asyncio.to_thread(llm.chat_json,
        prompts.CORRECTION_PROMPT.format(level=prompts.level_name(level), text=msg["text"],
                                         language=support_language_name()),
        llm_config(),
    )
    result.setdefault("has_errors", False)
    result.setdefault("errors", [])
    db.set_message_correction(mid, result)
    if result.get("has_errors"):
        for err in result["errors"][:3]:
            db.add_mistake(msg["session_id"], err)
    return result


@app.post("/api/translate")
async def translate(req: Request):
    body = await req.json()
    language = support_language()
    if body.get("message_id"):
        msg = db.get_message(body["message_id"])
        if msg and msg.get("translation") and msg["translation_lang"] == language:
            return {"translation": msg["translation"], "language": language}
        text = msg["text"] if msg else ""
    else:
        text = body.get("text", "")
    result = await asyncio.to_thread(
        llm.chat_json,
        prompts.TRANSLATE_PROMPT.format(text=text, language=languages.prompt_name(language)),
        llm_config(), num_predict=max(200, len(text) * 2))  # a whole story needs more room
    translation = result.get("translation", "")
    if body.get("message_id") and translation:
        db.set_message_translation(body["message_id"], translation, language)
    return {"translation": translation, "language": language}


@app.post("/api/hint")
async def hint(req: Request):
    """Teach the learner a reply: one of ours, or what they `say` they want to say."""
    body = await req.json()
    say = str(body.get("say") or "").strip()[:hints.MAX_SAY]
    seen = [r for r in body.get("avoid") or [] if isinstance(r, str)][-5:]
    level = db.get_profile()["jlpt_level"]
    prompt = (prompts.SAY_PROMPT if say else prompts.HINT_PROMPT).format(
        level=prompts.level_name(level), level_guide=prompts.LEVEL_GUIDE.get(level, ""), say=say,
        avoid=prompts.HINT_AVOID.format(replies=" / ".join(seen)) if seen else "",
        history=prompts.build_hint_history(db.get_messages(body["session_id"])),
        language=support_language_name())
    try:
        raw = await asyncio.to_thread(llm.chat_json, prompt, llm_config(), num_predict=800)
    except Exception:
        raw = {}  # the page offers to try again
    built = hints.build(raw)
    return {**hints.build({}), "reply": built["reply"], "pattern": built["pattern"]} if say else built


def _look_up(word: str, reading: str) -> dict | None:
    """JMdict entry for a word as written, else for its dictionary form; `form` says which."""
    entry = dictionary.lookup(word, reading)
    if entry:
        return {**entry, "form": word}
    lemma = jp.lemma_of(word)
    entry = dictionary.lookup(lemma) if lemma and lemma != word else None
    return {**entry, "form": lemma} if entry else None


@app.post("/api/word")
async def word(req: Request):
    body = await req.json()
    w = body.get("word", "").strip()
    sentence = body.get("sentence", "")
    info = jp.word_info(w)

    # 1) JMdict: instant + accurate.
    entry = _look_up(w, info["reading"])
    lemma = jp.lemma_of(w)
    if entry:
        # show reading of what they clicked, not the lemma
        reading = info["reading"] if entry["form"] != w else entry["reading"] or info["reading"]
        language = support_language()
        pos = entry.get("pos") or ""
        pos_label = ", ".join(languages.pos_label(p, language) for p in pos.split(",") if p)
        notes = pos_label
        if lemma and lemma != w:
            notes = languages.dictionary_form(lemma, language) + (f" · {pos_label}" if pos_label else "")
        return {
            "word": w, "reading": reading,
            "romaji": info["romaji"], "meaning": entry["meaning"],
            "dictionary_form": entry["form"], "dictionary_reading": entry["reading"],
            "translation": db.get_gloss_translation(entry["form"], entry["meaning"], language),
            "notes": notes, "example": "", "example_en": "",
        }

    # 2) LLM fallback for names/slang/phrases JMdict doesn't know.
    result = await asyncio.to_thread(llm.chat_json,
                                     prompts.WORD_PROMPT.format(
                                         word=w, sentence=sentence,
                                         language=support_language_name()),
                                     llm_config(), num_predict=250)
    return {
        "word": w,
        "reading": info["reading"],
        "romaji": info["romaji"],
        "meaning": result.get("meaning", ""),
        "notes": result.get("notes", ""),
        "example": result.get("example", ""),
        "example_en": result.get("example_translation", ""),
    }


GLOSS_BATCH = 10  # meanings translated per AI call


def _translate_glosses(words: list) -> list:
    """Add `translation` to dictionary words ({word, meaning}), asking the AI for unknown ones.

    Words that could not be translated are left out; the learner keeps the English.
    """
    language = support_language()
    if language == languages.DEFAULT:  # JMdict is already English
        return []
    words = [w for w in words if w.get("word") and w.get("meaning")][:GLOSS_BATCH]
    known = {(w["word"], w["meaning"]):
             db.get_gloss_translation(w["word"], w["meaning"], language) for w in words}
    missing = [key for key, translation in known.items() if not translation]
    if missing:
        lines = "\n".join(f"{n}. {word}: {gloss}" for n, (word, gloss) in enumerate(missing, 1))
        try:
            reply = llm.chat_json(
                prompts.GLOSS_PROMPT.format(words=lines, language=languages.prompt_name(language)),
                llm_config(), num_predict=max(200, len(lines) * 2)).get("translations")
        except Exception as e:
            print(f"[dictionary] translation failed: {e}")
            reply = None
        for n, (word, gloss) in enumerate(missing, 1):
            text = reply.get(str(n)) if isinstance(reply, dict) else None
            if isinstance(text, str) and text.strip():
                known[word, gloss] = text.strip()
                db.add_gloss_translation(word, gloss, language, text.strip())
    return [{**w, "translation": known[w["word"], w["meaning"]]}
            for w in words if known[w["word"], w["meaning"]]]


@app.post("/api/dictionary/translate")
async def dictionary_translate(req: Request):
    body = await req.json()
    return {"words": await asyncio.to_thread(_translate_glosses, body.get("words", []))}


def _add_dictionary_meanings(words: list):
    """Give a report's new words their dictionary meaning, and its translation when there is one."""
    entries = []
    for w in words:
        w.update(jp.word_info(w.get("word", "")))
        entry = _look_up(w.get("word", ""), w["reading"])
        if entry:  # prefer real dictionary glosses over LLM guesses
            w.update(meaning=entry["meaning"], reading=entry["reading"] or w["reading"],
                     dictionary_form=entry["form"], dictionary_reading=entry["reading"],
                     translation="")
            entries.append({"word": entry["form"], "meaning": entry["meaning"]})
    translated = {(t["word"], t["meaning"]): t["translation"] for t in _translate_glosses(entries)}
    for w in words:
        if "dictionary_form" in w:
            w["translation"] = translated.get((w["dictionary_form"], w["meaning"]), "")


@app.post("/api/sessions/{sid}/end")
def end_session(sid: int):
    session = db.get_session(sid)
    if not session:
        return JSONResponse({"error": "no such session"}, status_code=404)
    msgs = db.get_messages(sid)
    level = db.get_profile()["jlpt_level"]
    transcript = "\n".join(
        f"{'Tutor' if m['role'] == 'assistant' else 'Student'}: {m['text']}" for m in msgs
    )
    corrections = []
    for m in msgs:
        if m.get("correction") and m["correction"].get("has_errors"):
            for e in m["correction"]["errors"]:
                corrections.append(f"{e.get('wrong')} → {e.get('right')} ({e.get('explanation')})")
    language = support_language()
    summary = {}
    if any(m["role"] == "user" for m in msgs):
        summary = llm.chat_json(
            prompts.SUMMARY_PROMPT.format(level=prompts.level_name(level), transcript=transcript[-4000:],
                                          corrections="\n".join(corrections) or "none",
                                          language=languages.prompt_name(language)),
            llm_config(), num_predict=500,
        )
    summary.setdefault("summary", languages.session_done(language))
    summary.setdefault("strengths", [])
    summary.setdefault("areas_to_improve", [])
    summary.setdefault("new_words", [])
    _add_dictionary_meanings(summary["new_words"])
    user_turns = sum(1 for m in msgs if m["role"] == "user")
    summary["stats"] = {"turns": user_turns, "corrections": len(corrections)}
    db.end_session(sid, summary)
    return summary


@app.get("/api/backup/status")
def backup_status():
    return {
        "freq": setting("backup_freq", "off"),
        "dir": backup.backup_dir(),
        "last": float(setting("backup_last", 0) or 0),
    }


@app.post("/api/backup/now")
def backup_run():
    try:
        return backup.backup_now()
    except Exception as e:
        return JSONResponse({"error": f"Backup failed: {e}"}, status_code=500)


@app.get("/api/backup/export")
def backup_export():
    tmp = backup.export_snapshot()
    name = f"kaiwa-backup-{date.today().isoformat()}.db"
    return FileResponse(tmp, filename=name, media_type="application/octet-stream",
                        background=BackgroundTask(os.remove, tmp))


@app.post("/api/backup/import")
async def backup_import(file: UploadFile = File(...)):
    err = backup.restore_from(await file.read())
    if err:
        return JSONResponse({"error": err}, status_code=400)
    return {"ok": True}


@app.post("/api/reset")
def reset_all_data():
    """Wipe everything back to a fresh install (debug / start over)."""
    try:
        backup.reset_all()
        return {"ok": True}
    except Exception as e:
        return JSONResponse({"error": f"Reset failed: {e}"}, status_code=500)


@app.get("/api/dictionary")
def dictionary_search(q: str = ""):
    language = support_language()
    results = dictionary.search(q)
    for r in results:
        r["translation"] = db.get_gloss_translation(r["form"], r["meaning"], language)
    return {"results": results}


# -------------------------------------------------------------- voice (I/O)

@app.post("/api/stt")
async def api_stt(audio: UploadFile = File(...)):
    if not stt.available():
        return JSONResponse({"error": "whisper-cli or model missing"}, status_code=503)
    data = await audio.read()
    text = stt.transcribe(data)
    return {"text": text}


@app.get("/api/tts")
def api_tts(text: str, voice: str = "", speed: float = 1.0, intonation: float | None = None):
    v = voice or setting("voice") or tts.default_voice()
    into = intonation if intonation is not None else float(setting("intonation") or 1.0)
    try:
        wav = tts.synthesize(text, v, speed, into)
    except Exception:
        wav = tts.synthesize(text, "say:Kyoko", speed)  # engine fallback
    if not wav:
        return JSONResponse({"error": "tts failed"}, status_code=500)
    return Response(content=wav, media_type="audio/wav",
                    headers={"Cache-Control": "max-age=86400"})


# -------------------------------------------------------------- vocab & SRS

@app.get("/api/vocab")
def vocab_list():
    return {"vocab": db.list_vocab()}


def _root_form(b: dict) -> dict:
    """Store dictionary forms, not conjugations/particles (食べました → 食べる).

    Only swaps when JMdict confirms the lemma, so we never trade a real word
    for a bad tokenizer guess.
    """
    w = (b.get("word") or "").strip()
    b = {**b, "word": w}
    if b.get("dictionary_form") and b["dictionary_form"] != w:
        # A look-up already chose the entry the learner saw; choosing again could
        # pick a homograph (辛かった: からい "spicy" or つらい "painful").
        reading = b.get("dictionary_reading") or ""
        return {**b, "word": b["dictionary_form"], "reading": reading,
                "romaji": jp.romaji(reading)}
    if not w or dictionary.lookup(w):  # already a dictionary form
        return b
    # Conjugated verbs/adjectives want the lemma (食べました → 食べる); anything
    # else wants the first-token surface, which keeps the user's orthography
    # while shedding trailing particles (ご飯を → ご飯, not the lemma's 御飯).
    toks = jp.annotate(w)
    first = toks[0]["surface"] if toks else ""
    cands = (jp.lemma_of(w), first) if toks and toks[0]["pos"] in ("動詞", "形容詞") \
        else (first, jp.lemma_of(w))
    for cand in cands:
        if not cand or cand == w:
            continue
        info = jp.word_info(cand)
        entry = dictionary.lookup(cand, info["reading"])
        if entry:
            return {**b, "word": cand, "reading": entry["reading"] or info["reading"],
                    "romaji": info["romaji"], "meaning": entry["meaning"]}
    return b


@app.post("/api/vocab")
async def vocab_add(req: Request):
    b = _root_form(await req.json())
    meaning = b.get("meaning", "")
    meaning = (db.get_gloss_translation(b["word"], meaning, support_language())
               or b.get("translation") or meaning)
    row = db.add_vocab(b["word"], b.get("reading", ""), b.get("romaji", ""), meaning,
                       b.get("example", ""), b.get("example_en", ""))
    return row


@app.delete("/api/vocab/{vid}")
def vocab_delete(vid: int):
    db.delete_vocab(vid)
    return {"ok": True}


@app.get("/api/srs/due")
def srs_due():
    return {"due": db.srs_due()}


@app.post("/api/srs/review")
async def srs_review(req: Request):
    b = await req.json()
    return db.srs_review(b["vocab_id"], int(b["grade"]))


# ---------------------------------------------------------------- dashboard

@app.get("/api/dashboard")
def dashboard():
    return db.dashboard()
