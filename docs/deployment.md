# Deployment

## Docker

```powershell
docker build -t saathi .                 # ~15 min the first time: models are baked into the image
docker run -p 8080:8080 --env-file .env -e HOST=0.0.0.0 -e APP_PASSWORD=change-me -v saathi-data:/data saathi
```

Then open http://localhost:8080.

The image:
- is based on `python:3.11-slim`, built in stages, with CPU-only PyTorch;
- includes all models, so there are no downloads at start-up;
- runs as a non-root user and listens on `$PORT` (default 8080);
- answers `/healthz` right away, while `/api/health` reports model loading;
- keeps your data in the `/data` volume.

## Security for public use

Set **`APP_PASSWORD`** whenever the app is reachable from the internet. Then:

- every page, API call and the WebSocket require a signed, HttpOnly login cookie;
- wrong passwords are rate-limited (5 per 5 minutes per IP);
- uploads (10 MB), audio length and turns per minute are capped;
- WebSocket connections from other sites are refused;
- standard security headers are sent, and errors never show stack traces.

Keep secrets (Gemini key, password) in the hosting platform's settings or secret manager, never in git.

## Google Cloud Run (recommended)

Cloud Run scales to zero, so light personal use fits in the monthly free tier: about 25 active hours at
2 vCPU / 4 GiB. The full guide is in [deploy/cloudrun.md](../deploy/cloudrun.md). The script
[deploy/cloudrun.ps1](../deploy/cloudrun.ps1) does everything:

```powershell
.\deploy\cloudrun.ps1 setup    -Project <PROJECT_ID>   # APIs, registry, bucket, secrets, budget alert
.\deploy\cloudrun.ps1 deploy   -Project <PROJECT_ID>   # build in Cloud Build and deploy
.\deploy\cloudrun.ps1 set-key  -Project <PROJECT_ID>   # replace the Gemini key (reads it from the clipboard)
.\deploy\cloudrun.ps1 status   -Project <PROJECT_ID>
.\deploy\cloudrun.ps1 backup   -Project <PROJECT_ID>   # download your chats/notes/docs
.\deploy\cloudrun.ps1 teardown -Project <PROJECT_ID>   # delete everything the script created
```

Built-in cost savers:
- `IDLE_DISCONNECT_MIN` closes idle tabs, because an open WebSocket is billed.
- `STORAGE_BACKEND=gcs` keeps data in a bucket instead of a paid disk.
- `--max-instances 1` stops the bill from multiplying.

## Docker Hub (optional)

[deploy/cloudbuild.dockerhub.yaml](../deploy/cloudbuild.dockerhub.yaml) builds the image in Cloud Build and pushes it
to Docker Hub. It needs a Docker Hub access token stored in Secret Manager as `saathi-dockerhub-token`:

```powershell
gcloud builds submit --config deploy/cloudbuild.dockerhub.yaml --substitutions _DH_USER=<dockerhub-user> .
```
