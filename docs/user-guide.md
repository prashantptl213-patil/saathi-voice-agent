# User guide

## The screen

- **Left sidebar**: *New chat*, search, and your chats grouped as Pinned / Today / Yesterday / Last 7 days / Older.
  Hover over a chat to pin, rename or delete it. On phones the sidebar slides over the page.
- **Header**: connection status, current Gemini model, language (Auto / English / हिंदी-Hinglish), voice mode,
  theme, and the panel button.
- **Messages**: your messages are on the right, Saathi's on the left.
  - Tool chips (for example, 🌦 Weather · Bengaluru ✓) open to show what was looked up.
  - Answers from your documents show citations (📄 file.pdf p.2).
  - Each reply has ⏱ latency details. Hover over a reply to copy it, replay its audio, regenerate it, or rate it 👍/👎.
- **Message box**:
  - **Enter** sends, and **Shift+Enter** adds a new line.
  - 📎 adds a file to your documents.
  - The send button turns into **Stop** while Saathi is answering.
- **Panel**:
  - *Documents* (upload or delete)
  - *Notes & Reminders*
  - *Settings*: voices with preview, speed, language, microphone sensitivity, silence timeout, barge-in, echo guard,
    speech engine, Gemini model, theme, and clear all data
  - *Latency* (per-turn timings)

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

## Your documents

Put PDF, DOCX, TXT, MD, CSV or JSON files in `data/docs/` (or upload them from the panel), then ask about them.
Answers cite the file and page. `data/docs/about-me.md` is a sample to edit or delete.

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
