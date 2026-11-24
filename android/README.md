# Saathi for Android

A small native app (Kotlin, no extra UI libraries) around your own Saathi server:

- the full Saathi screen in a WebView: chat, voice, notes, lists, settings
- the microphone, file uploads and links handled like a real app
- **reminders ring from the phone itself.** The app copies your pending reminders from the server every
  15 minutes (and whenever you change one) and sets Android alarms. They ring even when the server is asleep,
  e.g. Cloud Run with zero instances. *Snooze 10 min* works from the notification.

Everything else (speech-to-text, Gemini, voices) still runs on the server.

## Build

You need Android Studio (or the Android SDK command-line tools) and JDK 17+.

1. Android Studio → **Open** → this `android/` folder. Let it sync (it downloads Gradle and the build plugins).
2. **Build → Build APK(s)**. The APK lands in `app/build/outputs/apk/debug/`.
3. Copy it to the phone and install it (allow installs from that source when Android asks).

From a terminal with the SDK installed: `.\gradlew.bat assembleDebug` (Windows) or `./gradlew assembleDebug`.

## Connect it to your server

The microphone only works over **https** (an Android/Chrome rule), so:

- **Saathi on Cloud Run** (or any https host): enter its `https://…` address. Done.
- **USB cable** (no network needed, good on office networks): turn on *USB debugging* on the phone, plug it in,
  run `.\phone-usb.ps1` on the PC, then enter `http://localhost:8000`. The mic works because `localhost` counts
  as secure.
- **Saathi on your PC, same Wi-Fi:**
  1. `python scripts\setup\make_cert.py`, which makes a certificate and prints two lines for `.env` plus a fingerprint
  2. in `.env`: those two lines and `HOST=0.0.0.0`
  3. start the server (`.\run.ps1`) and allow it through the Windows firewall if asked
  4. in the app enter `https://<PC's Wi-Fi IP>:8000` (find the IP with `ipconfig`)
  5. the app shows the certificate's fingerprint; tap **Trust** only if it matches what the script printed

  Plain `http://<IP>:8000` also connects, but without the microphone (typing still works).

If you set `APP_PASSWORD`, log in once in the app; reminder sync uses the same login.

## How it fits together

| File | What it does |
|---|---|
| `MainActivity.kt` | the WebView: mic permission, file picker, external links, offline page |
| `SetupActivity.kt` | server address, connection check, trusting a self-signed certificate |
| `Tls.kt` | certificate fingerprints and pinning |
| `ReminderSync.kt` | WorkManager job: `GET /api/reminders` → alarms |
| `Reminders.kt` | parsing, alarms, the notification |
| `ReminderReceiver.kt` | alarm fired / snooze tapped; tells the server (`POST /api/reminders/{id}/rung` or `/snooze`) |
| `AppBridge.kt` | `window.SaathiApp` for the page (`frontend/js/features/android.js`) |

The page knows it is inside the app from the `SaathiAndroid/<version>` user-agent suffix: it hides the browser
push-notification card (the app rings reminders itself) and shows a *Change server* button in Settings.
