"""Bilingual reply templates for turns answered by the action layer (English, or Devanagari Hindi for Hindi/Hinglish input).

render() returns (display_text, speech_text), or None when a template can't say it well (the action layer then hands
read-only turns to Gemini). Free text the user dictated (note contents) is shown on screen but not read out
in Hindi, because romanized text sounds wrong in the Hindi voice.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from backend.core.config import settings

HI_DAYS = ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"]
HI_MONTHS = ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]
HI_WEATHER = {
    "clear sky": "आसमान साफ़ है", "mainly clear": "आसमान ज़्यादातर साफ़ है", "partly cloudy": "हल्के बादल हैं",
    "overcast": "घने बादल हैं", "fog": "कोहरा है", "rime fog": "कोहरा है", "light drizzle": "हल्की बूंदाबांदी है",
    "drizzle": "बूंदाबांदी है", "heavy drizzle": "तेज़ बूंदाबांदी है", "freezing drizzle": "ठंडी बूंदाबांदी है",
    "light rain": "हल्की बारिश है", "rain": "बारिश है", "heavy rain": "तेज़ बारिश है", "freezing rain": "ठंडी बारिश है",
    "light snow": "हल्की बर्फ़बारी है", "snow": "बर्फ़बारी है", "heavy snow": "भारी बर्फ़बारी है",
    "snow grains": "बर्फ़ गिर रही है", "light showers": "हल्की बौछारें हैं", "showers": "बौछारें हैं",
    "violent showers": "तेज़ बौछारें हैं", "snow showers": "बर्फ़ की बौछारें हैं", "heavy snow showers": "भारी बर्फ़बारी है",
    "thunderstorm": "आंधी-तूफ़ान है", "thunderstorm with hail": "ओलों के साथ आंधी-तूफ़ान है",
    "thunderstorm with heavy hail": "भारी ओलों के साथ आंधी-तूफ़ान है",
}
HI_CITIES = {
    "bengaluru": "बेंगलुरु", "mumbai": "मुंबई", "delhi": "दिल्ली", "new delhi": "नई दिल्ली", "kolkata": "कोलकाता",
    "chennai": "चेन्नई", "hyderabad": "हैदराबाद", "pune": "पुणे", "ahmedabad": "अहमदाबाद", "jaipur": "जयपुर",
    "lucknow": "लखनऊ", "patna": "पटना", "bhopal": "भोपाल", "indore": "इंदौर", "nagpur": "नागपुर", "surat": "सूरत",
    "kochi": "कोच्चि", "goa": "गोवा", "chandigarh": "चंडीगढ़", "gurugram": "गुरुग्राम", "noida": "नोएडा",
    "varanasi": "वाराणसी", "mysuru": "मैसूरु", "agra": "आगरा", "kanpur": "कानपुर", "nashik": "नासिक",
}


def _now() -> datetime:
    return datetime.now(ZoneInfo(settings.timezone))


# -- time phrases ---------------------------------------------------------------
def _clock_en(dt: datetime) -> str:
    return dt.strftime("%I:%M %p").lstrip("0")


def _clock_hi(dt: datetime) -> str:
    h = dt.hour
    part = "सुबह" if 4 <= h < 12 else "दोपहर" if 12 <= h < 16 else "शाम" if 16 <= h < 20 else "रात"
    h12 = h % 12 or 12
    return f"{part} {h12}:{dt.minute:02d} बजे" if dt.minute else f"{part} {h12} बजे"


def _day_en(dt: datetime, now: datetime) -> str:
    d = (dt.date() - now.date()).days
    return "today" if d == 0 else "tomorrow" if d == 1 else f"on {dt.strftime('%A')}, {dt.day} {dt.strftime('%B')}"


def _day_hi(dt: datetime, now: datetime) -> str:
    d = (dt.date() - now.date()).days
    return "आज" if d == 0 else "कल" if d == 1 else f"{HI_DAYS[dt.weekday()]}, {dt.day} {HI_MONTHS[dt.month - 1]} को"


def when_en(dt: datetime, now: datetime | None = None) -> str:
    return f"{_day_en(dt, now or _now())} at {_clock_en(dt)}"


def when_hi(dt: datetime, now: datetime | None = None) -> str:
    return f"{_day_hi(dt, now or _now())} {_clock_hi(dt)}"


def _city(place: str, lang: str) -> str:
    name = (place or "").split(",")[0].strip()
    return HI_CITIES.get(name.lower(), name) if lang == "hi" else name


def _r(x: Any) -> str:
    try:
        return str(round(float(x)))
    except (TypeError, ValueError):
        return "?"


# -- per tool -------------------------------------------------------------------
def _add_note(args, result, lang, extra):
    if lang == "hi":
        return f"नोट सेव कर दिया: “{args['text']}”", "ठीक है, आपका नोट सेव कर दिया।"
    return f"Saved your note: “{args['text']}”.", f"Got it. I saved your note: {args['text']}."


def _list_notes(args, result, lang, extra):
    notes = result.get("notes") or []
    if not notes:
        msg = "अभी कोई नोट नहीं है।" if lang == "hi" else "You don't have any notes yet."
        return msg, msg
    lines = "\n".join(f"- {n['text']}" for n in notes[:10])
    if lang == "hi":
        return f"आपके {len(notes)} नोट्स:\n{lines}", f"आपके {len(notes)} नोट्स हैं, स्क्रीन पर दिख रहे हैं।"
    spoken = "; ".join(n["text"] for n in notes[:3])
    more = f", and {len(notes) - 3} more on screen" if len(notes) > 3 else ""
    return f"Your notes:\n{lines}", f"You have {len(notes)} notes: {spoken}{more}."


def _add_reminder(args, result, lang, extra):
    due = extra.get("due")
    if not due:
        return None
    if lang == "hi":
        w = when_hi(due)
        return f"रिमाइंडर लगा दिया, {w}: “{args['text']}”", f"ठीक है, {w} याद दिला दूँगी।"
    w = when_en(due)
    return f"Reminder set for {w}: “{args['text']}”.", f"Done. I'll remind you {w} to {args['text']}."


def _list_reminders(args, result, lang, extra):
    items = result.get("reminders") or []
    if not items:
        msg = "अभी कोई रिमाइंडर नहीं है।" if lang == "hi" else "You have no upcoming reminders."
        return msg, msg
    now = _now()
    rows = []
    for r in items[:10]:
        try:
            due = datetime.fromisoformat(r["due_at"])
            due = due if due.tzinfo else due.replace(tzinfo=now.tzinfo)
            w = when_hi(due, now) if lang == "hi" else when_en(due, now)
        except (KeyError, TypeError, ValueError):
            w = str(r.get("due_at", ""))
        rows.append(f"- #{r['id']} {r['text']} ({w})")
    lines = "\n".join(rows)
    if lang == "hi":
        return f"आपके रिमाइंडर:\n{lines}", f"आपके {len(items)} रिमाइंडर हैं, स्क्रीन पर दिख रहे हैं।"
    first = items[0]
    return f"Your reminders:\n{lines}", f"You have {len(items)} reminder{'s' if len(items) > 1 else ''}. " \
                                        f"The next one is {first['text']}."


def _cancel_reminder(args, result, lang, extra):
    if not result.get("cancelled"):
        return None
    if lang == "hi":
        return f"रिमाइंडर #{args['reminder_id']} रद्द कर दिया।", "ठीक है, रिमाइंडर रद्द कर दिया।"
    msg = f"Cancelled reminder #{args['reminder_id']}."
    return msg, msg


def _datetime(args, result, lang, extra):
    try:
        dt = datetime.fromisoformat(result["datetime"])
    except (KeyError, TypeError, ValueError):
        return None
    if lang == "hi":
        msg = f"अभी {_clock_hi(dt)} हैं, {HI_DAYS[dt.weekday()]}, {dt.day} {HI_MONTHS[dt.month - 1]}।"
    else:
        msg = f"It's {_clock_en(dt)}, {dt.strftime('%A')}, {dt.day} {dt.strftime('%B')}."
    return msg, msg


def _weather(args, result, lang, extra):
    days = int(args.get("days") or 1)
    fc = result.get("forecast") or []
    city = _city(result.get("place", ""), lang)
    if days == 1:
        now = result.get("now") or {}
        today = fc[0] if fc else {}
        if lang == "hi":
            cond = HI_WEATHER.get(now.get("condition"), "")
            msg = f"{city} में अभी {_r(now.get('temp_c'))} डिग्री है{', ' + cond if cond else ''}।"
            if today:
                msg += f" आज {_r(today.get('min_c'))} से {_r(today.get('max_c'))} डिग्री रहेगा, " \
                       f"बारिश की संभावना {_r(today.get('rain_chance_pct'))} प्रतिशत।"
            return msg, msg
        msg = f"In {city} it's {_r(now.get('temp_c'))}°C and {now.get('condition', 'unknown')}" \
              f" (feels like {_r(now.get('feels_like_c'))}°C)."
        if today:
            msg += f" Today: {_r(today.get('min_c'))} to {_r(today.get('max_c'))}°C, " \
                   f"{_r(today.get('rain_chance_pct'))}% chance of rain."
        return msg, msg.replace("°C", " degrees")
    if days == 2 and len(fc) >= 2:
        t = fc[1]
        if lang == "hi":
            cond = HI_WEATHER.get(t.get("condition"), "").replace(" है", "").replace(" हैं", "")
            msg = f"कल {city} में {cond + ', ' if cond else ''}{_r(t.get('min_c'))} से {_r(t.get('max_c'))} डिग्री, " \
                  f"बारिश की संभावना {_r(t.get('rain_chance_pct'))} प्रतिशत।"
            return msg, msg
        msg = f"Tomorrow in {city}: {t.get('condition', 'unknown')}, {_r(t.get('min_c'))} to {_r(t.get('max_c'))}°C, " \
              f"{_r(t.get('rain_chance_pct'))}% chance of rain."
        return msg, msg.replace("°C", " degrees")
    return None  # multi-day summaries read better from Gemini


def _cricket(args, result, lang, extra):
    matches = result.get("matches")
    if not matches:
        return None  # web-search results need Gemini to summarise
    m = matches[0]
    score = "; ".join(m.get("score") or [])
    status = m.get("status") or ""
    display = "\n".join(f"- {x.get('match')}: {'; '.join(x.get('score') or [])} ({x.get('status', '')})"
                        for x in matches[:3])
    if lang == "hi":
        return display, f"{m.get('match')}: {score}. {status}"
    return display, f"{m.get('match')}: {score}. {status}".strip()


RENDERERS = {"add_note": _add_note, "list_notes": _list_notes, "add_reminder": _add_reminder,
             "list_reminders": _list_reminders, "cancel_reminder": _cancel_reminder,
             "get_current_datetime": _datetime, "get_weather": _weather, "get_cricket_scores": _cricket}


# -- app / PC actions ---------------------------------------------------------------
_HI_PANELS = {"notes": "नोट्स और रिमाइंडर", "documents": "डॉक्यूमेंट्स", "settings": "सेटिंग्स", "latency": "लेटेंसी",
              "chats": "चैट लिस्ट"}
_EN_PANELS = {"notes": "your notes and reminders", "documents": "your documents", "settings": "settings",
              "latency": "the latency panel", "chats": "your chats"}
_HI_APPS = {"notepad": "नोटपैड", "calculator": "कैलकुलेटर", "paint": "पेंट", "file_explorer": "फ़ाइल एक्सप्लोरर",
            "windows_settings": "विंडोज़ सेटिंग्स"}


def _same(s: str) -> tuple[str, str]:
    return s, s


def _set_theme(args, result, lang, extra):
    mode = result.get("mode")
    if lang == "hi":
        return _same({"dark": "डार्क मोड चालू कर दिया।", "light": "लाइट मोड चालू कर दिया।",
                      "system": "थीम अब सिस्टम के हिसाब से रहेगी।"}[mode])
    return _same({"dark": "Dark mode on.", "light": "Light mode on.", "system": "The theme now follows your system."}[mode])


def _open_panel(args, result, lang, extra):
    p = result.get("panel")
    if p == "close":
        return _same("पैनल बंद कर दिया।" if lang == "hi" else "Panel closed.")
    if lang == "hi":
        return _same(f"{_HI_PANELS[p]} खोल दिए।")
    return _same(f"Here are {_EN_PANELS[p]}." if p in ("notes", "documents", "chats") else f"Opened {_EN_PANELS[p]}.")


def _new_chat(args, result, lang, extra):
    return _same("नई चैट शुरू कर रही हूँ।" if lang == "hi" else "Starting a new chat.")


def _set_mute(args, result, lang, extra):
    if result.get("muted"):
        return _same("ठीक है, अब सिर्फ़ लिखकर जवाब दूँगी।" if lang == "hi" else "Okay, voice replies are muted.")
    return _same("आवाज़ फिर से चालू कर दी।" if lang == "hi" else "Voice replies are back on.")


def _voice_mode(args, result, lang, extra):
    if result.get("open"):
        return _same("वॉइस मोड खोल दिया, बोलिए।" if lang == "hi" else "Voice mode is on. Go ahead.")
    return _same("वॉइस मोड बंद कर दिया।" if lang == "hi" else "Voice mode closed.")


def _open_app(args, result, lang, extra):
    app = result.get("app", "")
    return _same(f"{_HI_APPS.get(app, result.get('name'))} खोल दिया।" if lang == "hi" else f"Opened {result.get('name')}.")


def _write_in_notepad(args, result, lang, extra):
    if lang == "hi":
        return f"नोटपैड में लिख दिया: {args.get('text', '')}", "नोटपैड में लिख दिया।"
    return f"Written in Notepad: {args.get('text', '')}", "Done, it's written in Notepad."


# -- web actions (results come back from the browser executor) --------------------------------
# name -> (English, Hindi); {placeholders} are filled from the action's arguments and result.
# Typed values (fill_field's value) are never read out: they may be personal.
WEB = {
    "open_page": ("Opened {page_name}.", "{page_name} खोल दिया।"),
    "open_url": ("Opening {name}.", "{name} खोल रही हूँ।"),
    "go_back": ("Went back.", "पिछले पेज पर ले गई।"),
    "go_forward": ("Went forward.", "अगले पेज पर ले गई।"),
    "refresh_page": ("Reloading the page.", "पेज रीलोड कर रही हूँ।"),
    "switch_tab": ("Switched to {tab_name}.", "{tab_name} टैब खोल दिया।"),
    "click_element": ("Clicked {label}.", "{label} पर क्लिक कर दिया।"),
    "fill_field": ("Filled in {field_name}.", "{field_name} भर दिया।"),
    "clear_field": ("Cleared {field_name}.", "{field_name} साफ़ कर दिया।"),
    "select_option": ("Selected {option}.", "{option} चुन लिया।"),
    "scroll_to_section": ("Here's {section_name}.", "{section_name} पर पहुँच गए।"),
    "submit_form": ("Submitted.", "सबमिट कर दिया।"),
    "filter_results": ("Showing only {value}.", "सिर्फ़ {value} दिखा रही हूँ।"),
    "sort_results": ("Sorted by {field}.", "{field} के हिसाब से लगा दिया।"),
    "clear_filters": ("Filters cleared.", "फ़िल्टर हटा दिए।"),
    "open_result": ("Opened result {index}.", "{index} नंबर वाला खोल दिया।"),
    "zoom": ("Zoom is now {level} percent.", "ज़ूम {level} प्रतिशत कर दिया।"),
}
_HI_SIZE = {"small": "अक्षर छोटे कर दिए।", "medium": "अक्षर सामान्य कर दिए।", "large": "अक्षर बड़े कर दिए।"}
_LANG_REPLY = {"english": ("I'll use English now.", "अब मैं इंग्लिश में बात करूँगी।"),
               "hindi": ("I'll speak Hindi now.", "अब मैं हिंदी में बात करूँगी।"),
               "auto": ("I'll reply in whichever language you speak.", "आप जिस भाषा में बोलेंगे, उसी में जवाब दूँगी।")}


def _web(name):
    def fn(args, result, lang, extra):
        en, hi = WEB[name]
        return _same((hi if lang == "hi" else en).format(**{**args, **extra, **result}))
    return fn


def _toggle(args, result, lang, extra):
    f, on = args["field_name"], args["state"] == "on"
    if lang == "hi":
        return _same(f"{f} {'चालू' if on else 'बंद'} कर दिया।")
    return _same(f"Turned {'on' if on else 'off'} {f}.")


def _scroll(args, result, lang, extra):
    up = args.get("direction") == "up"
    edge = args.get("amount") in ("top", "bottom")
    if lang == "hi":
        return _same(("सबसे " if edge else "") + ("ऊपर" if up else "नीचे") + " स्क्रॉल कर दिया।")
    return _same(f"Scrolled {'to the ' + args['amount'] if edge else 'up' if up else 'down'}.")


def _search(args, result, lang, extra):
    n, q = result.get("count"), args["query"]
    if lang == "hi":
        return _same(f"{q} के {n} नतीजे मिले।" if n is not None else f"{q} खोज रही हूँ।")
    return _same(f"Found {n} result{'s' * (n != 1)} for {q}." if n is not None else f"Searching for {q}.")


def _read_page(args, result, lang, extra):
    text = (result.get("text") or "").strip()
    if not text:
        return _same("इस पेज पर पढ़ने के लिए कुछ नहीं है।" if lang == "hi" else "There's nothing to read on this page.")
    return text, text


def _font(args, result, lang, extra):
    return _same(_HI_SIZE[args["size"]] if lang == "hi" else f"Text size set to {args['size']}.")


def _language(args, result, lang, extra):
    en, hi = _LANG_REPLY[args["language"]]
    return _same(hi if lang == "hi" else en)


def _undo(args, result, lang, extra):
    if result.get("nothing"):
        return _same("वापस करने के लिए कुछ नहीं है।" if lang == "hi" else "There's nothing to undo.")
    return _same("पिछला काम वापस कर दिया।" if lang == "hi" else "Undone.")


HELP = ("I can change the theme, text size or language, scroll, click buttons, fill in fields, search your chats, "
        "open websites, read the page aloud, save notes and reminders, and tell you the time, weather or cricket "
        "scores. Just say it.",
        "मैं थीम, अक्षरों का साइज़ या भाषा बदल सकती हूँ, स्क्रॉल कर सकती हूँ, बटन दबा सकती हूँ, फ़ील्ड भर सकती हूँ, "
        "चैट खोज सकती हूँ, वेबसाइट खोल सकती हूँ, पेज पढ़कर सुना सकती हूँ, नोट्स और रिमाइंडर सेव कर सकती हूँ, और "
        "समय, मौसम या क्रिकेट स्कोर बता सकती हूँ। बस बोलिए।")


def _help(args, result, lang, extra):
    return _same(HELP[1] if lang == "hi" else HELP[0])


RENDERERS.update(set_theme=_set_theme, open_panel=_open_panel, new_chat=_new_chat, set_mute=_set_mute,
                 voice_mode=_voice_mode, open_app=_open_app,
                 write_in_notepad=_write_in_notepad, toggle_checkbox=_toggle, scroll=_scroll, search=_search,
                 read_page_aloud=_read_page, set_font_size=_font, set_language=_language,
                 undo_last_action=_undo, get_help=_help, **{n: _web(n) for n in WEB})


# -- questions and short answers of the action layer -------------------------------------------
_SLOT = {"label": ("Which one should I click?", "किस पर क्लिक करूँ?"),
         "field_name": ("Which field?", "कौन-सा फ़ील्ड?"),
         "value": ("What should I type?", "क्या लिखूँ?"),
         "option": ("Which option?", "कौन-सा ऑप्शन?"),
         "query": ("What should I search for?", "क्या खोजूँ?"),
         "page_name": ("Which page?", "कौन-सा पेज?"),
         "tab_name": ("Which tab?", "कौन-सा टैब?"),
         "section_name": ("Which section?", "कौन-सा सेक्शन?"),
         "form_name": ("Which form?", "कौन-सा फ़ॉर्म?"),
         "text": ("What should I write?", "क्या लिखूँ?"),
         "level": ("What zoom level, in percent?", "ज़ूम कितने प्रतिशत करूँ?"),
         "index": ("Which number?", "कौन-सा नंबर?")}
LINES = {
    "cancelled": ("Okay, I won't.", "ठीक है, नहीं करूँगी।"),
    "nothing_pending": ("There's nothing waiting for a yes right now.", "अभी कुछ भी पुष्टि के लिए रुका नहीं है।"),
    "rate_limited": ("You've asked for that several times just now. Give it a moment.",
                     "यह अभी कई बार हो चुका है, थोड़ा रुकिए।"),
    "blocked": ("I'm not allowed to do that here.", "यह काम यहाँ करने की इजाज़त नहीं है।"),
}


def line(key: str, lang: str) -> tuple[str, str]:
    en, hi = LINES[key]
    return _same(hi if lang == "hi" else en)


def ask_slot(slot: str, lang: str) -> tuple[str, str]:
    en, hi = _SLOT.get(slot, (f"Which {slot.replace('_', ' ')}?", "कौन-सा?"))
    return _same(hi if lang == "hi" else en)


def _join(items: list[str], lang: str) -> str:
    items = [f"“{i}”" for i in items[:4]]
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + (" और " if lang == "hi" else " and ") + items[-1]


def ask_which(options: list[str], lang: str) -> tuple[str, str]:
    lst = _join(options, lang)
    return _same(f"मुझे {lst} मिले। कौन-सा?" if lang == "hi" else f"I found {lst}. Which one?")


def not_found(what: str, lang: str) -> tuple[str, str]:
    return _same(f"इस पेज पर “{what}” नहीं मिला।" if lang == "hi" else f"I couldn't find “{what}” on this page.")


def ask_confirm(name: str, args: dict, lang: str) -> tuple[str, str]:
    if name == "submit_form":
        f = args.get("form_name", "")
        return _same(f"{f} फ़ॉर्म सबमिट कर दूँ? हाँ या ना बोलिए।" if lang == "hi"
                     else f"Should I submit the {f} form? Say yes or no.")
    what = name.replace("_", " ")
    return _same(f"क्या मैं {what} करूँ? हाँ या ना बोलिए।" if lang == "hi" else f"Should I {what}? Say yes or no.")


def render(tool: str, args: dict, result: Any, lang: str, extra: dict | None = None) -> tuple[str, str] | None:
    fn = RENDERERS.get(tool)
    if fn is None or not isinstance(result, dict):
        return None
    try:
        return fn(args, result, "hi" if lang == "hi" else "en", extra or {})
    except (KeyError, TypeError, ValueError, IndexError):
        return None


def failure(lang: str) -> tuple[str, str]:
    msg = "माफ़ कीजिए, यह काम नहीं हो पाया।" if lang == "hi" else "Sorry, I couldn't do that."
    return msg, msg

