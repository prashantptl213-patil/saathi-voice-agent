# Deploy Saathi on Google Cloud Run (low cost, 5-day plan)

Goal: a public HTTPS link with a password, which costs about **₹0–20 in total** for 5 days of normal personal use
and is **fully deleted** afterwards.

## How it works

```
 Phone / laptop browser ──HTTPS + WebSocket──►  Cloud Run service "saathi" (Mumbai, asia-south1)
   (login cookie)                                 container from Artifact Registry, 2 vCPU / 4 GiB
                                                  scales 0 ↔ 1: no visitors = no instance = no cost
                                                      │ secrets (key, password)  ◄── Secret Manager
                                                      │ chats / notes / docs     ◄─► Cloud Storage bucket
                                                      ▼
                                                  Gemini API (your free-tier key)
```

* **Cloud Build** turns the `Dockerfile` into an image (models baked in) and stores it in **Artifact Registry**.
* **Cloud Run** starts the container when someone opens the URL and stops it about 15 minutes after the last
  request. With *request-based billing* you pay **only while a request is open**.
* An open Saathi tab keeps a WebSocket open, and that counts as an open request. That's why the app **disconnects
  after 10 idle minutes** (`IDLE_DISCONNECT_MIN`). Any click or key press reconnects.
* The container's disk is wiped when it stops, so the app copies its SQLite DB, documents and search index to a
  **Cloud Storage bucket** (`STORAGE_BACKEND=gcs`). It restores them at start, saves changes every 30 s, and saves
  again when a tab disconnects and at shutdown.
* **Secret Manager** holds the Gemini key, the app password and the cookie secret. They never touch git or the image.

## What it costs

Prices are Tier 1 (Mumbai is Tier 1). The free tier resets every month, per billing account.

| Item | Free each month | After the free part | Your 5 days |
|---|---|---|---|
| Cloud Run 2 vCPU + 4 GiB | 180,000 vCPU-s + 360,000 GiB-s ≈ **25 hours of active use** | ≈ $0.21/hour (₹18) | ₹0 if you use it < 25 h |
| Cold start | — | ~10–20 s of instance time each time it wakes | included above |
| Artifact Registry (image ≈ 2.5 GB) | 0.5 GB | $0.10 per GB-month | ≈ ₹3 |
| Cloud Build | ~2,500 build-minutes | — | ₹0 (each build ≈ 20 min) |
| Cloud Storage (a few MB) | — | $0.02 per GB-month | ≈ ₹0 |
| Secret Manager (3 secrets) | 6 versions, 10k reads | — | ₹0 |
| Network egress (spoken audio ≈ 0.3 GB per hour of talking) | — | ~$0.12/GB | ≈ ₹1–5 |

**Expected total: about ₹0–20.** Things that would cost more:
* Leaving many tabs open and active all day (more than ~5 hours a day).
* Setting `--min-instances 1`. That keeps an instance warm 24×7 at about ₹1,800/month, **don't**.
  The catch: with 0 instances nothing runs while the app is idle, so reminder notifications (Settings →
  Notifications) only go out while an instance happens to be awake. For reliable notifications run Saathi on
  your own always-on PC instead.
* Forgetting to run the teardown after day 5.

> **Free trial accounts** (the $300 credit): Google doesn't charge your card during the trial unless you click
> "Activate full account". Check this at console.cloud.google.com/billing. Spending comes out of the credit first.

## Step by step

### 0. Install the gcloud CLI (once)
```powershell
winget install Google.CloudSDK
# close and reopen the terminal, then:
gcloud init          # log in with your Google account
gcloud auth login    # if init didn't already open the browser
```

### 1. Create a separate project (so you can delete everything at once at the end)
Use the console: https://console.cloud.google.com/projectcreate. Name it `saathi`; the project ID becomes
something like `saathi-123456`. Then go to **Billing → Link a billing account** for that project.
Or from the CLI:
```powershell
gcloud projects create saathi-$(Get-Random -Maximum 999999) --name="Saathi"
gcloud projects list                                   # note the PROJECT_ID
gcloud billing accounts list                           # note the ACCOUNT_ID
gcloud billing projects link PROJECT_ID --billing-account=ACCOUNT_ID
```

### 2. Setup (about 3 minutes, free)
```powershell
cd D:\projects\voice-agent
.\deploy\cloudrun.ps1 setup -Project PROJECT_ID
```
It turns on the APIs and creates the image registry, the service account, the bucket, the 3 secrets (you type the
Gemini key and an app password; input is hidden) and a budget alert.

The **service account** `saathi-run` is the identity the app runs as. It can only read its 3 secrets and read or write
objects in its own bucket, nothing else in your project.

### 3. Build and deploy (about 20–25 minutes the first time)
```powershell
.\deploy\cloudrun.ps1 deploy -Project PROJECT_ID
```
At the end it prints `Live at: https://saathi-….run.app`. Open it, sign in, and allow the microphone.
Run the same command again after code changes; it rebuilds and replaces the service.

### 4. Check it works
* `https://…/healthz` shows `{"ok": true, "version": "1.0.0"}` (no login needed).
* In a private window, `https://…/api/config` returns 401, which proves the login works.
* Sign in and type "hello". The first visit after a sleep takes about 15–30 s (cold start: the container starts and
  loads the models); after that, replies come as on your laptop.
* Phone: open the URL in **Chrome on Android**, sign in, tap the mic and allow it.
* Leave the tab alone for 10 minutes: the banner says **"Paused … to save server cost"**. Click anywhere to reconnect.
* Add a note, close the tab, wait 20 minutes (the instance stops), reopen it: the note is still there (restored from the bucket).
* Logs: `gcloud run services logs read saathi --region asia-south1 --limit 50`, or Console → Cloud Run → saathi → Logs.

### Updating after you change the code

Redeploying the same `:latest` tag does **not** pick up new code: the image has to be rebuilt first.

```powershell
# optional, once: the Currents news key from .env -> Secret Manager
.\deploy\cloudrun.ps1 set-news-key -Project <PROJECT_ID>

# either: build in Cloud Build and deploy (Artifact Registry)
.\deploy\cloudrun.ps1 deploy -Project <PROJECT_ID>

# or: build once for Docker Hub + Artifact Registry, then deploy without building again
gcloud builds submit --config deploy/cloudbuild.dockerhub.yaml --substitutions _DH_USER=<dockerhub-user> .
.\deploy\cloudrun.ps1 deploy -Project <PROJECT_ID> -SkipBuild
```

Don't deploy `docker.io/...` images directly: Cloud Run pulls them through `mirror.gcr.io`, which can keep
serving an old `:latest`. An image that is only on Docker Hub can be copied over without rebuilding:

```powershell
gcloud builds submit --no-source --config deploy/cloudbuild.copy.yaml --substitutions _DH_USER=<dockerhub-user>
```

### 5. Watch the spending
```powershell
.\deploy\cloudrun.ps1 status -Project PROJECT_ID
```
Console → Billing → **Reports**, filtered to the project. Cost data appears with a delay of up to a day. The budget
e-mails you at 10 %, 50 %, 90 % and 100 % of ₹200. Budgets only **alert**; they don't stop anything.

### 6. Day 5: delete everything
```powershell
.\deploy\cloudrun.ps1 backup   -Project PROJECT_ID   # optional: downloads your chats/notes/docs to backup-<date>\
.\deploy\cloudrun.ps1 teardown -Project PROJECT_ID   # deletes service, images, bucket, secrets, account, budget
gcloud projects delete PROJECT_ID                    # surest stop: nothing in the project can bill any more
```
> ⚠️ **Never delete a `gen-lang-client-…` project.** AI Studio creates that project for your Gemini API key, and
> deleting it destroys the key. If you deployed into it, `teardown` alone is enough: it removes everything Saathi created.

## Settings the deploy uses (and why)

| Flag | Value | Why |
|---|---|---|
| `--region` | `asia-south1` | Mumbai: lowest latency from India and Tier 1 (cheapest) prices |
| `--cpu / --memory` | `2` / `4Gi` | Measured peak memory is 2.24 GiB with both STT models; 2 vCPU keeps replies fast |
| `--min-instances` | `0` | No visitors means no cost. Setting it to 1 removes the cold start but costs ≈ ₹1,800/month |
| `--max-instances` | `1` | The bill can't multiply, and only one writer touches the SQLite copy |
| `--cpu-throttling` | (request-based) | CPU is billed only while a request is open |
| `--timeout` | `3600` | A WebSocket can stay open up to 60 min; the page then reconnects by itself |
| `--concurrency` | `10` | Several tabs or devices share one instance |
| `--cpu-boost` | on | Extra CPU while starting, so cold starts are faster |
| `--allow-unauthenticated` | on | Lets browsers reach the login page; the app's password protects everything else |

## Troubleshooting

| Problem | Fix |
|---|---|
| `gcloud builds submit` permission error | Run `setup` again (it grants the build account `cloudbuild.builds.builder`) and wait 1 minute |
| Build fails while downloading models | Run `deploy` again; Hugging Face sometimes rate-limits |
| Service starts but replies say "GEMINI_API_KEY is missing" | Copy the key in AI Studio, then `.\deploy\cloudrun.ps1 set-key -Project PROJECT_ID` |
| Every reply fails with `400 Bad Request … <html>` | The stored key is malformed (for example, Ctrl+V typed a control character into the hidden prompt). Run `set-key`: it reads the key from the clipboard and checks it with Google first |
| Login works but chats vanish after a while | Logs should show `restored N file(s)` at start and `synced` lines. If they say "NOT syncing", restart the service: `gcloud run services update saathi --region asia-south1 --update-env-vars RESTARTED=2` (change the number each time) |
| "Paused" banner too often | Deploy with `-IdleMinutes 20` (costs more if you leave tabs open) |
| Memory limit exceeded | Deploy with `-Memory 6Gi`, or run one STT model only: change `STT_ENGINE=hybrid` to `hinglish-ct2` in the script |
