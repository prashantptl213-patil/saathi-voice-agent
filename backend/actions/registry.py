"""Action registry: the single source of truth for everything the voice action layer can do.

Each action has a name, a description and JSON-schema parameters (what FunctionGemma sees), a risk level, the
platforms it runs on, who executes it, and a `cue`: words that must appear in what the user said before the
action may run (a cheap guard against the model inventing an action). Adding an action = one entry here plus
one handler (static/js/actions/executor.js for browser actions). See docs/actions.md.

Parameter spec keys: type (string|integer|number|boolean), description, enum, minimum, maximum,
format ("url"), grounded (True = the value must come from the user's own words).
"""
from __future__ import annotations

from dataclasses import dataclass, field

SAFE, CONFIRM, BLOCKED = "safe", "confirm", "blocked"
WEB, MOBILE, DESKTOP = "web", "mobile", "desktop"
# who runs it: the browser (web executor), the server (a Python tool in app/tools), the user's PC (desktop),
# the action layer itself (agent), or Gemini with page context (llm)
BROWSER, SERVER, PC, AGENT, LLM = "browser", "server", "desktop", "agent", "llm"


@dataclass(frozen=True)
class Action:
    name: str
    description: str
    params: dict[str, dict] = field(default_factory=dict)
    required: tuple[str, ...] = ()
    risk: str = SAFE
    platforms: tuple[str, ...] = (WEB, MOBILE)
    executor: str = BROWSER
    family: str = "ui"          # note | reminder | time | weather | cricket | ui | agent
    cue: str = ""               # regex on the lower-cased transcript; "" = no cue needed
    reversible: bool = False    # the web executor keeps an undo entry

    def declaration(self) -> dict:
        """JSON-schema function declaration for FunctionGemma's chat template."""
        props = {}
        for pname, spec in self.params.items():
            p = {"type": spec.get("type", "string"), "description": spec.get("description", "")}
            if "enum" in spec:
                p["enum"] = list(spec["enum"])
            props[pname] = p
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": props, "required": list(self.required)}}}


def _s(desc: str, *, grounded: bool = True, **kw) -> dict:
    return {"type": "string", "description": desc, "grounded": grounded, **kw}


def _enum(desc: str, values: list[str]) -> dict:
    return {"type": "string", "description": desc, "enum": values}


OPEN = r"\b(open|go to|goto|take me to|show|visit|launch|kholo|khol|dikhao|chalo)\b|खोल|दिखा|पर जाओ"
THEME_CUE = r"\b(dark|light|night)\s*(mode|theme)\b|\btheme\b|डार्क|लाइट|थीम"

_ACTIONS: list[Action] = [
    # -- navigation ---------------------------------------------------------------------------------------
    Action("open_page", "Open a page or section of this app by its name, e.g. settings, notes, documents, chats.",
           {"page_name": _s("Name of the page as the user said it.")}, ("page_name",), cue=OPEN),
    Action("open_url", "Open a website in a new browser tab.",
           {"url": _s("Website name or address, e.g. youtube or example.com.", format="url", grounded=False)},
           ("url",), cue=OPEN + r"|\.(com|in|org|net)\b|\bwebsite\b|वेबसाइट"),
    Action("go_back", "Go back to the previous page.", cue=r"\bgo back\b|\bback\b|\bprevious page\b|\bpeeche\b|"
           r"\bpichhe\b|\bwapas jao\b|पीछे"),
    Action("go_forward", "Go forward to the next page.", cue=r"\bforward\b|\bnext page\b|\baage\b|आगे"),
    Action("refresh_page", "Reload the current page.", cue=r"\brefresh\b|\breload\b|रिफ्रेश|रीलोड"),
    Action("switch_tab", "Switch to a tab inside the app by its name, e.g. Documents, Notes & Reminders, Settings.",
           {"tab_name": _s("Name of the tab.")}, ("tab_name",), cue=r"\btabs?\b|टैब"),
    # -- interaction -----------------------------------------------------------------------------------------
    Action("click_element", "Click a button, link or other element by its visible label.",
           {"label": _s("The element's label as the user said it.")}, ("label",),
           cue=r"\b(click|press|tap|hit|dabao|daba do)\b|क्लिक|दबा"),
    Action("fill_field", "Type a value into a text field.",
           {"field_name": _s("Label of the field, e.g. email."), "value": _s("Exact text to type.")},
           ("field_name", "value"), reversible=True,
           cue=r"\b(fill|type|enter|write|put|likho|daalo|bharo)\b|भरो|लिखो|डालो"),
    Action("clear_field", "Clear a text field.", {"field_name": _s("Label of the field.")}, ("field_name",),
           reversible=True, cue=r"\b(clear|erase|empty|hatao|mitao|saaf)\b|साफ़|साफ|हटा|मिटा"),
    Action("select_option", "Choose an option in a dropdown list.",
           {"field_name": _s("Label of the dropdown."), "option": _s("The option to choose.")},
           ("field_name", "option"), reversible=True,
           cue=r"\b(select|choose|pick|set|change|chuno)\b|चुन"),
    Action("toggle_checkbox", "Turn a checkbox or switch on or off.",
           {"field_name": _s("Label of the checkbox."), "state": _enum("on or off.", ["on", "off"])},
           ("field_name", "state"), reversible=True,
           cue=r"\b(check|uncheck|tick|untick|enable|disable|turn on|turn off|switch on|switch off|on|off)\b|"
               r"चालू|बंद"),
    Action("scroll", "Scroll the page up or down.",
           {"direction": _enum("up or down.", ["up", "down"]),
            "amount": _enum("How far: small, medium, large, or all the way to the top or bottom.",
                            ["small", "medium", "large", "top", "bottom"])},
           ("direction",), reversible=True,
           cue=r"\bscroll|\b(upar|oopar|neeche|niche)\b|\b(to the )?(top|bottom)\b|स्क्रॉल|ऊपर|नीचे"),
    Action("scroll_to_section", "Scroll to a section of the page by its heading.",
           {"section_name": _s("Heading of the section.")}, ("section_name",), reversible=True,
           cue=r"\b(scroll|go|jump|take me|move) (down |up )?to\b|\bsection\b|सेक्शन"),
    Action("submit_form", "Submit a form.", {"form_name": _s("Name of the form, e.g. message or login.")},
           ("form_name",), risk=CONFIRM, cue=r"\b(submit|send|bhejo)\b|सबमिट|भेज"),
    # -- search ----------------------------------------------------------------------------------------------
    Action("search", "Search in this app (for example your chats) for some text.",
           {"query": _s("What to search for.")}, ("query",), reversible=True,
           cue=r"\b(search|find|look for|dhundo|dhoondo|khojo)\b|खोज|ढूंढ|ढूँढ"),
    Action("filter_results", "Filter the results shown by a field and value.",
           {"field": _s("Field to filter by."), "value": _s("Value to keep.")}, ("field", "value"),
           reversible=True, cue=r"\bfilter|फ़िल्टर|फिल्टर|\bonly show\b"),
    Action("sort_results", "Sort the results by a field.",
           {"field": _s("Field to sort by."), "order": _enum("asc or desc.", ["asc", "desc"])},
           ("field",), reversible=True, cue=r"\bsort|\border by\b|सॉर्ट"),
    Action("clear_filters", "Remove all filters and the search text.",
           cue=r"\b(clear|remove|reset|hatao)\b.*\b(filters?|search)\b|फ़िल्टर हटा|फिल्टर हटा"),
    Action("open_result", "Open one of the results by its position (1 = first).",
           {"index": {"type": "integer", "description": "Position, starting at 1.", "minimum": 1, "maximum": 50}},
           ("index",), cue=r"\bresults?\b|\b(first|second|third|fourth|fifth|last|pehla|pahla|doosra|dusra|teesra)\b|"
                           r"\bnumber \d+\b|पहला|पहली|दूसरा|दूसरी|तीसरा|तीसरी"),
    # -- page ------------------------------------------------------------------------------------------------
    Action("read_page_aloud", "Read the visible content of the page aloud.",
           cue=r"\bread\b.*\b(page|aloud|out|screen)\b|\bpadh\w*\b|पढ़|पढ"),
    Action("summarize_page", "Summarize what is on the page.", executor=LLM,
           cue=r"\bsummar|\bsaar\b|सारांश|\bgist\b|\btl;?dr\b"),
    Action("zoom", "Zoom the page to a percentage.",
           {"level": {"type": "integer", "description": "Zoom level in percent, 50 to 200.", "minimum": 50,
                      "maximum": 200}}, ("level",), reversible=True, cue=r"\bzoom|ज़ूम|जूम"),
    # -- settings ---------------------------------------------------------------------------------------------
    Action("set_theme", "Switch the colour theme: dark mode, light mode, or follow the system setting.",
           {"mode": _enum("Theme.", ["light", "dark", "system"])}, ("mode",), reversible=True, cue=THEME_CUE),
    Action("set_language", "Change the language the assistant listens and replies in.",
           {"language": _enum("english, hindi, or auto to detect.", ["english", "hindi", "auto"])},
           ("language",), reversible=True,
           cue=r"\blanguage\b|\bbhasha\b|भाषा|\b(speak|talk|reply|answer|baat karo|bolo)\b.*\b(english|hindi)\b|"
               r"\b(english|hindi)\b.*\b(mein|me) (baat|bolo|jawab)"),
    Action("set_font_size", "Change the text size.", {"size": _enum("small, medium or large.",
                                                                 ["small", "medium", "large"])},
           ("size",), reversible=True,
           cue=r"\bfont|\btext size\b|\b(bigger|larger|smaller) (text|font)\b|\bakshar\b|फ़ॉन्ट|फॉन्ट"),
    # -- agent control -------------------------------------------------------------------------------------------
    Action("confirm_action", "Say yes to the action that is waiting for confirmation.", executor=AGENT,
           family="agent", cue=r"\b(yes|yeah|yep|confirm|sure|ok|okay|haan|han|ha|ji|go ahead|kar do)\b|हाँ|हां|जी"),
    Action("cancel_action", "Say no to the action that is waiting for confirmation.", executor=AGENT,
           family="agent", cue=r"\b(no|nope|cancel|stop|don'?t|nahi|nahin|mat|ruko|rehne do)\b|नहीं|मत|रहने दो"),
    Action("undo_last_action", "Undo the last action.", family="agent",
           cue=r"\bundo\b|\brevert\b|\bwapas karo\b|\bpehle jaisa\b|अनडू|पहले जैसा"),
    Action("get_help", "Explain what the assistant can do.",
           {"topic": _s("Optional topic, e.g. reminders or settings.", grounded=True)}, executor=AGENT,
           family="agent", cue=r"\bhelp\b|\bwhat can you do\b|\bmadad\b|मदद|\bkya kar sakti\b"),
    Action("escalate_to_cloud_model", "Use this for anything the other functions can't do: questions, chat, "
           "explanations, news, or several steps at once.", {"query": _s("The user's request.", grounded=False)},
           ("query",), executor=AGENT, family="agent"),
    # -- Saathi's own controls --------------------------------------------------------------------------------------
    Action("open_panel", "Open a panel of the app: notes (notes and reminders), documents, settings, latency, or "
           "chats (the conversation list). Use close to close the panel.",
           {"panel": _enum("Panel to open.", ["notes", "documents", "settings", "latency", "chats", "close"])},
           ("panel",), cue=OPEN + r"|\bclose\b|\bpanel\b|\bsidebar\b|पैनल"),
    Action("new_chat", "Start a new, empty chat.", cue=r"\bnew (chat|conversation)\b|\bfresh chat\b|"
           r"\bnay[ai] (chat|baat)\b|नई चैट|नया चैट|नई बातचीत"),
    Action("set_mute", "Mute or unmute the assistant's spoken voice replies (muted = text only).",
           {"muted": {"type": "boolean", "description": "true to mute, false to unmute."}}, ("muted",),
           reversible=True, cue=r"\b(un)?mute\b|\bawaa?z\b|आवाज़|आवाज|\bsilent\b|\bvoice (on|off)\b|\bstop speaking\b"),
    Action("voice_mode", "Open or close the full-screen voice mode.",
           {"open": {"type": "boolean", "description": "true to open, false to close."}}, ("open",),
           cue=r"\bvoice mode\b|वॉइस मोड|\bconversation mode\b"),
    Action("open_app", "Open a program on the user's computer: notepad, calculator, paint, file_explorer or "
           "windows_settings.",
           {"app": _enum("Program to open.", ["notepad", "calculator", "paint", "file_explorer", "windows_settings"])},
           ("app",), platforms=(DESKTOP,), executor=PC,
           cue=r"\bnotepad\b|नोटपैड|\bcalculator\b|\bcalc\b|कैलकुलेटर|\bpaint\b|पेंट|\bexplorer\b|\bmy computer\b|"
               r"\bthis pc\b|\b(windows|pc|computer|laptop) settings?\b|विंडोज़? सेटिंग"),
    Action("write_in_notepad", "Open Notepad on the user's computer with the given text written in it.",
           {"text": _s("Exact text to write."), "title": _s("Optional short file name.")}, ("text",),
           platforms=(DESKTOP,), executor=PC, cue=r"\bnotepad\b|नोटपैड"),
    # -- personal data and live info (Python tools in app/tools/builtin.py; params come from there) -------------------
    Action("add_note", "", executor=SERVER, family="note", platforms=(WEB, MOBILE, DESKTOP),
           cue=r"\bnotes?\b|\blikh\s*lo\b|\blikho\b|write (this|it) down|\bjot\b|yaad rakh|नोट|लिख"),
    Action("list_notes", "", executor=SERVER, family="note", platforms=(WEB, MOBILE, DESKTOP),
           cue=r"\bnotes?\b|नोट"),
    Action("add_reminder", "", executor=SERVER, family="reminder", platforms=(WEB, MOBILE, DESKTOP),
           cue=r"\bremind|\breminders?\b|\balarm\b|yaad dila|याद दिला|रिमाइंडर|अलार्म"),
    Action("list_reminders", "", executor=SERVER, family="reminder", platforms=(WEB, MOBILE, DESKTOP),
           cue=r"\bremind|\breminders?\b|\balarm\b|रिमाइंडर|अलार्म"),
    Action("cancel_reminder", "", executor=SERVER, family="reminder", platforms=(WEB, MOBILE, DESKTOP),
           cue=r"\breminders?\b|\balarm\b|रिमाइंडर|अलार्म"),
    Action("get_current_datetime", "", executor=SERVER, family="time", platforms=(WEB, MOBILE, DESKTOP),
           cue=r"\btime\b|\bdate\b|\bday\b|\bbaje\b|\bsamay\b|\btarikh\b|\btareekh\b|\bwaqt\b|समय|तारीख|बजे|टाइम|दिन"),
    Action("get_weather", "", executor=SERVER, family="weather", platforms=(WEB, MOBILE, DESKTOP),
           cue=r"\bweather\b|\brain|\btemperature\b|\bmausam\b|\bbaarish\b|\bbarish\b|\bumbrella\b|\bgarmi\b|"
               r"\bthand\b|\bforecast\b|मौसम|बारिश|तापमान"),
    Action("get_cricket_scores", "", executor=SERVER, family="cricket", platforms=(WEB, MOBILE, DESKTOP),
           cue=r"\bcricket\b|\bscores?\b|\bmatch\b|\bipl\b|\bwickets?\b|क्रिकेट|स्कोर|मैच"),
]


def _with_tool_schema(a: Action) -> Action:
    """Server actions take their description and parameters from the Python tool (app/tools/builtin.py)."""
    if a.executor != SERVER:
        return a
    from backend.tools.registry import registry

    t = registry.tools[a.name]
    params = {k: {**v, "grounded": k in ("text", "query", "location")} for k, v in t.params.items()}
    return Action(**{**a.__dict__, "description": t.description, "params": params, "required": tuple(t.required)})


def _load() -> dict[str, Action]:
    from backend import tools  # noqa: F401  (registers the Python tools)

    return {a.name: _with_tool_schema(a) for a in _ACTIONS}


ACTIONS: dict[str, Action] = _load()
WEB_ACTIONS = [  # the 30 generic web actions (docs/actions.md)
    "open_page", "open_url", "go_back", "go_forward", "refresh_page", "switch_tab", "click_element", "fill_field",
    "clear_field", "select_option", "toggle_checkbox", "scroll", "scroll_to_section", "submit_form", "search",
    "filter_results", "sort_results", "clear_filters", "open_result", "read_page_aloud", "summarize_page", "zoom",
    "set_theme", "set_language", "set_font_size", "confirm_action", "cancel_action", "undo_last_action", "get_help",
    "escalate_to_cloud_model"]


def get(name: str) -> Action | None:
    return ACTIONS.get(name)


def available(names: list[str], platform: str = WEB, desktop: bool = False) -> list[Action]:
    """Actions FunctionGemma is offered: allowed by config, not blocked, and runnable on this platform."""
    out = []
    for n in names:
        a = ACTIONS.get(n)
        if a is None or a.risk == BLOCKED:
            continue
        if a.executor == PC and not desktop:
            continue
        if a.executor != PC and platform not in a.platforms:
            continue
        out.append(a)
    return out
