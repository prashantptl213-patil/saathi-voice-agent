# User guide

## The screen

- **Left sidebar**: *New chat*, search (<kbd>Ctrl</kbd>+<kbd>K</kbd>), and your chats grouped as Pinned / Today /
  Yesterday / Last 7 days / Older. Each chat's **⋯** menu has *Rename*, *Pin*, *Export as Markdown* and *Delete*.
  A deleted chat can be brought back with **Undo** for a few seconds. On phones the sidebar slides over the page.
- **Header**: the chat's title (double-click to rename) and its **⋯** menu (*New chat*, *Rename*, *Pin*, *Export*,
  *Delete*, *Keyboard shortcuts*). The top bar has the **Hey Saathi** pill (wake word on/off) and **More**: new
  conversation, this chat's options, the panels (Timers, Lists & notes, Docs, Settings), full-screen voice mode,
  push-to-talk, mute, theme, translate mode and shortcuts. The speech language and **Preferences** are at the
  bottom of the sidebar. Model loading and reconnect messages show in a slim bar under the top bar.
- **Bottom bar**: a status pill (*Ready*, *Listening*, *Thinking*, *Speaking*… and the last thing you said), quick
  chips, then the round mic button, the message box and **Send**.
- **Messages**: your messages are on the right, Saathi's on the left. On a computer, hover over a message to see
  its actions; on a phone, tap the message.
  - **Your messages**: *Copy*, *Edit* (change it and press *Save & send*: the replies after it are replaced) and
    *Delete* (deletes it and its reply).
  - **Replies**: *Copy*, *Read aloud*, *Regenerate* (latest reply), 👍/👎, and **⋯** → *Delete reply*.
  - Tool chips (for example, 🌦 Weather · Bengaluru ✓) open to show what was looked up.
  - Answers from your documents show citations (📄 file.pdf p.2).
  - While Saathi works you see what it's doing ("Checking the weather in Pune…"), and the reply's avatar
    animates while it speaks.
  - **Cards**: weather shows today plus a 3-day strip; cricket shows a live scorecard that refreshes every 30 s
    (or tap *Refresh*); a new reminder or note shows a card with *Cancel it* / *Open notes*.
  - **Follow-ups**: one-tap suggestions under the latest reply ("Tomorrow's weather in Pune?").
  - **Sound cues**: soft tones when listening starts and stops, when a tool finishes, and for reminders (with a
    *Snooze 10 min* button). Turn them off in *Settings → Voice*.
  - Each reply has ⏱ latency details.
- **Message box**:
  - **Enter** sends, and **Shift+Enter** adds a new line.
  - 📎 adds a file to your documents.
  - The send button turns into **Stop** while Saathi is answering.
- **Quick chips**: *5 min chai timer*, *Add groceries*, *Quick note*, *Bengaluru weather*, *Brief me*. They step
  aside while you type.
- **Panel**:
  - *Timers*: running timers with one-tap 1/5/10/15/30 min starts, and your reminders (text, date and time, repeat)
  - *Lists & Notes*: your lists, then notes (search, pin, copy, edit, delete; deletes can be undone for a few seconds)
  - *Docs*: upload or delete documents
  - *Settings*: personality and memory, notifications, voices with preview, speed, language, microphone sensitivity,
    silence timeout, barge-in, echo guard, speech engine, Gemini model, theme, reset or clear data, and *Latency*
    (per-turn timings with p50/p95)

**Keyboard shortcuts** (press <kbd>?</kbd>): <kbd>Enter</kbd> send, <kbd>Shift</kbd>+<kbd>Enter</kbd> new line,
<kbd>Esc</kbd> stop or close, <kbd>Ctrl</kbd>+<kbd>K</kbd> search chats, <kbd>Ctrl</kbd>+<kbd>Alt</kbd>+<kbd>N</kbd> new chat,
<kbd>/</kbd> type a message. While editing, <kbd>Ctrl</kbd>+<kbd>Enter</kbd> saves and <kbd>Esc</kbd> cancels.

## Your day, lists, timers and quick commands

- **Morning brief**: say *"Good morning"*, *"Brief me"* or *"Aaj ka plan batao"*. Saathi tells you the date, the
  weather in your city, today's reminders, what's left on your lists and your latest note, and shows it as a card.
  It works even without Gemini.
- **Lists**: *"Add bread and eggs to my shopping list"*, *"What's on my to-do list?"*, *"Tick off milk"*. Lists also
  have their own tab in the panel: create lists, add items, tick them off, clear done items, delete a list (Undo).
- **Timers**: *"5 minute ka timer lagao"*, *"Set a timer for 1 hour 30 minutes for the cake"*. The timer floats above
  the message box with a progress ring and rings with a chime (and a vibration on phones). It keeps running if you
  reload the page. *"Cancel the timer"* stops it.
- **Quick commands** (instant, not saved in the chat):

  | Say | What happens |
  |---|---|
  | "Stop", "ruko", "bas" | Stops talking |
  | "Repeat that", "phir se bolo" | Says the last reply again |
  | "Louder", "awaaz badhao" / "softer", "awaaz kam karo" | Changes the reply volume |
  | "Slower", "dheere bolo" / "faster", "jaldi bolo" | Changes how fast Saathi speaks |
  | "Cancel the timer", "timer band karo" | Stops running timers |

## Memory, personality and notifications

- **Memory**: say *"Remember that I'm vegetarian"* or *"Remember my sister's birthday is 12 March"*, and Saathi
  uses it in later chats. *"Forget that…"* removes it. See, add, edit or delete memories in *Settings → Personality
  & memory*, or switch memory off. Memories stay on your Saathi server. Saathi won't store passwords or card numbers.
- **Personality**: *Settings → Personality*: Friendly (default), Professional, Funny, Didi (a caring elder sister)
  or Patient teacher. Only the tone changes.
- **Repeating reminders**: *"Remind me every day at 7 am to take my medicine"*, *"every Monday at 10"*,
  *"on weekdays at 9:30"*, or pick *Daily / Weekdays / Weekly / Monthly* when adding one in the panel.
- **Notifications when Saathi is closed**: *Settings → Notifications → Turn on notifications* (once per phone or
  computer). Reminders then arrive as normal notifications with **Snooze 10 min** and **Open Saathi** buttons.
  - The Saathi server sends them, so it must be running: on your PC, while `run.ps1` runs. On Cloud Run with the
    default settings the server sleeps when nobody uses it, so notifications only go out while it's awake.
  - On iPhone, install Saathi to the Home Screen first (Safari → Share → Add to Home Screen); Apple only allows
    notifications for installed web apps.

## Wake word and translate mode

- **Wake word "Hey Saathi"**: *Settings → Voice → Wake word*. With the mic on in hands-free mode, Saathi then only
  answers phrases that start (or end) with its name: *"Hey Saathi, what's the weather?"*, *"Saathi, timer lagao 5
  minute ka"*, *"what's the time, Saathi?"*. Say just *"Hey Saathi"* and it beeps and waits for your request. For 8
  seconds after a reply you can carry on without the name.
  - How it works: no extra model. Each phrase your voice detector picks up is transcribed by your own Saathi server
    and dropped (not saved, not shown) unless it is for Saathi. Long phrases are checked on their first 3 seconds only.
  - It only listens while the Saathi page or app is open with the mic on. Phones stop the mic when the screen locks.
  - If you renamed the assistant (`ASSISTANT_NAME`), that name works too.
- **Translate mode**: say *"translate mode"* (or *"be my interpreter"*, *"anuvad mode chalu karo"*), or pick
  *Translate mode* in the chat's **⋯** menu. Speak or type Hindi/Hinglish and Saathi says it in English; speak
  English and it says it in Hindi. *"Translate to English"* / *"Hindi mein translate karo"* fixes the direction.
  The bar above the message box shows the mode. Say *"stop translating"* or press **Exit** to finish.
  Translations use Gemini (the quick model) and stay in the chat with the original underneath.

## Talking to Saathi

- **Hands-free** (default): click the mic once, then just talk. Saathi detects when you start and stop speaking.
- **Push-to-talk**: hold the mic button, or hold **Space**.
- The mic changes colour with each state: listening (teal), hearing you, transcribing (amber), thinking (violet),
  and speaking (orange).
- **Interrupt** by talking over Saathi, or press **Esc**. 🔊 mutes voice replies if you only want text.
- **Voice mode** (the wave icon in the header) is a full-screen view for hands-free conversations. The screen stays
  on while it's active.
- Reminders ring as a pop-up plus a spoken message while Saathi is open in a tab or as an app. If it's closed, they
  ring the next time you open it.

Try: *"Kal Bangalore ka mausam?"*, *"Live India score"*, *"Remind me in 10 minutes to drink water"*,
*"Ek note save karo: doodh lana hai"*, *"Search my documents for rent"*.

### Controlling the app and your PC by voice

| Say | What happens |
|---|---|
| "Turn on dark mode", "light mode karo", "theme system pe rakho" | Changes the theme |
| "Open settings", "open my notes", "show my chats", "close the panel" | Opens or closes a panel |
| "Start a new chat", "naya chat shuru karo" | Starts a new chat after the reply finishes |
| "Mute your voice", "awaaz chalu karo" | Text-only replies, or voice back on |
| "Open voice mode", "close voice mode" | The full-screen voice view |
| "Open YouTube", "Gmail kholo", "open example.com" | Opens the site in a new tab. If the browser blocks the pop-up, tap **Open** on the notice |
| "Open calculator", "notepad kholo", "open file explorer" | Opens the program on your PC (*) |
| "Write in Notepad: buy milk and bread" | Opens Notepad with that text, saved in `data/notepad/` (*) |

(*) Only when Saathi runs on your own Windows PC (`.\run.ps1`). These actions are switched off on a deployed
server, and when the server is reachable from other devices, so nobody else can open programs on your computer
(`DESKTOP_ACTIONS` in [configuration](configuration.md)).

With the optional **voice actions** turned on ([actions.md](actions.md)), Saathi can also work the page for you:
"scroll down", "click save", "fill the search box with rent", "zoom to 150 percent", "make the font bigger",
"read this aloud", "undo that". Risky actions such as submitting a form wait for you to say "yes".

### Calls, messages, maps, rides, UPI and calendar

Saathi gets these ready on your phone or computer, and you finish them with one tap. Nothing is dialled, sent or
paid on its own.

| Say | The card |
|---|---|
| "Call Mom", "papa ko phone lagao", "call 98765 43210" | **Call** (opens the phone app) |
| "WhatsApp Rahul I'm running late", "rahul ko whatsapp karo ki main aa raha hoon" | **Send** opens WhatsApp with the text filled in |
| "Text mom I'll be home by 8", "send message to Amit: meeting moved to 4" | **Send** opens SMS with the text |
| "Email boss saying I'm on leave tomorrow", "email rahul@example.com about the invoice" | **Open email** |
| "Navigate to Indiranagar", "Koramangala ka rasta dikhao", "mujhe Majestic le chalo" | **Start** opens Google Maps |
| "Book an Uber to the airport", "HSR Layout ke liye rapido book karo", "call a cab" | Opens Uber, Ola or Rapido |
| "Pay ₹200 to Rahul", "rahul ko 500 rupaye bhejo", "pay 50 to chaiwala@ybl" | Phone: **Pay** opens your UPI app. Computer: a QR code to scan |
| "Add meeting with Rahul tomorrow at 5 pm to my calendar", "calendar mein kal shaam 6 baje party add karo" | **Add to calendar** (.ics file) or **Google Calendar** |
| "Copy that", "share this" | Copies or shares Saathi's last reply |

- **Contacts**: the first time you say "Call Mom" or "Pay Rahul", the card asks for the number or UPI ID once. It is
  kept **on this device only** (never sent to the server). "Mom", "mummy" and "maa" are the same person.
- **UPI**: Saathi can't see whether a payment went through. Check your UPI app.
- **Rides**: Uber's link fills in the drop-off. Ola and Rapido links only open the app, so the card copies the
  destination for you to paste.

### Offline

With no connection, typed commands still work on the device: timers, "add milk to grocery list", "note that…",
"open notes", "dark mode", and all the cards above. Notes and list items are saved on the device and sent when the
connection comes back. Questions for Saathi itself wait for the connection, because speech and answers come from
Saathi's own models on the server.

## Your documents

Put PDF, DOCX, TXT, MD, CSV or JSON files in `data/docs/` (or upload them from the panel), then ask about them.
Answers cite the file and page. `data/docs/about-me.md` is a sample to edit or delete.

## Android app

`android/` has a native app: the same Saathi screen, plus reminders that ring from the phone even when the server
is asleep. See [android/README.md](../android/README.md) to build it and connect it to your server (the mic needs
https: Cloud Run, or `scripts\setup\make_cert.py` for a server on your PC).

## Install as an app (phone or desktop)

Saathi is a Progressive Web App:

- **Android**: open your Saathi URL in Chrome, sign in, then choose ⋮ → **Install app** (or tap **Install app** at the
  bottom of the sidebar). It opens full-screen from your home screen, with its own icon.
- **Desktop**: click the install icon in the Chrome or Edge address bar.
- Long-press the app icon and choose **Voice mode** to start talking straight away.
- Without internet, the app shows an offline page. Listening, thinking and speaking all happen on the server.

The first time you tap the mic, Saathi explains why it needs the microphone. If you blocked it, the app shows the
steps to turn it back on. On Android: **Settings → Apps → Saathi (or Chrome) → Permissions → Microphone → Allow**.

## Troubleshooting

| Problem | Fix |
|---|---|
| "Didn't catch that" too often | Settings: lower *VAD sensitivity*, or raise *Ignore speech shorter than* |
| It cuts you off mid-sentence | Settings: raise *Silence to end a turn* to 700–900 ms |
| It interrupts itself | Wear headphones, keep *echo guard* on, or turn barge-in off |
| `429 RESOURCE_EXHAUSTED` | The free Gemini quota is used up. Saathi switches to the fallback model for 60 s. Quotas reset at midnight Pacific time (about 1:30 PM IST) |
| The mic doesn't start | Use Chrome or Edge, and allow the mic from the lock icon in the address bar |
| The first reply is slow | Models are still loading; the banner shows progress. On Cloud Run the first visit also wakes the server (15–30 s) |
| "Paused to save server cost" | The tab was idle (cloud deployments). Click anywhere to reconnect |
| The Kokoro fallback voice is silent in Hindi | Install espeak-ng. The default Supertonic voice doesn't need it |
