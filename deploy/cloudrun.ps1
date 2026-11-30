<#
Saathi on Google Cloud Run - low-cost setup (Windows PowerShell 5.1+, needs the gcloud CLI).

    .\deploy\cloudrun.ps1 setup    -Project my-saathi-123     # once: APIs, registry, bucket, secrets, budget
    .\deploy\cloudrun.ps1 deploy   -Project my-saathi-123     # build in Cloud Build + deploy (~20 min)
    .\deploy\cloudrun.ps1 deploy   -Project my-saathi-123 -FromImage docker.io/<user>/saathi:latest   # deploy a built image
    .\deploy\cloudrun.ps1 set-news-key -Project my-saathi-123  # Currents news key from .env -> Secret Manager
    .\deploy\cloudrun.ps1 status   -Project my-saathi-123     # URL, settings, what is costing money
    .\deploy\cloudrun.ps1 backup   -Project my-saathi-123     # download your chats/notes/docs from the bucket
    .\deploy\cloudrun.ps1 teardown -Project my-saathi-123     # delete EVERYTHING this script created

Cost design (see deploy\cloudrun.md):
  * request-based billing, min-instances 0: you pay only while a request (an open Saathi tab) is active;
  * max-instances 1: it can never scale up and multiply the bill;
  * the app disconnects idle tabs after IDLE_DISCONNECT_MIN minutes;
  * bucket without soft-delete, registry keeps only the newest image.
Secrets are typed in (hidden) and go straight to Secret Manager; nothing is written to the repo.
#>
param(
    [Parameter(Position = 0, Mandatory = $true)][ValidateSet("setup", "deploy", "set-key", "set-news-key", "status", "backup", "teardown")]
    [string]$Action,
    [Parameter(Mandatory = $true)][string]$Project,
    [string]$Region = "asia-south1",          # Mumbai: closest to India, Tier 1 (cheapest) pricing
    [string]$Service = "saathi",
    [string]$Cpu = "2",
    [string]$Memory = "4Gi",                  # measured peak 2.24 GiB with both STT models
    [int]$IdleMinutes = 10,
    [double]$Budget = 0,                      # 0 = 200 for INR accounts, 3 for USD accounts
    [string]$FromImage = ""                   # deploy this image instead of building one (e.g. from Docker Hub)
)

$ErrorActionPreference = "Stop"
$Repo = "saathi"
$Image = "$Region-docker.pkg.dev/$Project/$Repo/${Service}:latest"
$SaName = "saathi-run"
$Sa = "$SaName@$Project.iam.gserviceaccount.com"
$Bucket = "$Project-saathi-data"
$Secrets = @{ gemini = "saathi-gemini-key"; password = "saathi-app-password"; session = "saathi-session-secret"
             news = "saathi-currents-key" }   # news is optional (set-news-key)

function Run {
    # run gcloud, stop on failure (native commands don't throw in PowerShell)
    param([Parameter(ValueFromRemainingArguments = $true)]$Args_)
    & gcloud @Args_
    if ($LASTEXITCODE -ne 0) { throw "gcloud $($Args_ -join ' ') failed (exit $LASTEXITCODE)" }
}

function Try-Run {
    # run gcloud, ignore "already exists" style failures
    param([Parameter(ValueFromRemainingArguments = $true)]$Args_)
    & gcloud @Args_ 2>$null | Out-Null
    return ($LASTEXITCODE -eq 0)
}

function Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }

function Read-Secret($prompt) {
    # Hidden input. Ctrl+V does NOT paste here in some terminals (it types a 0x16 control character),
    # so control characters are rejected: type it, or right-click to paste.
    while ($true) {
        $s = Read-Host -AsSecureString $prompt
        $b = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($s)
        try { $v = ([Runtime.InteropServices.Marshal]::PtrToStringBSTR($b)).Trim() }
        finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($b) }
        if ($v -match '[\x00-\x1F\x7F]') {
            Write-Host "That contained a control character (Ctrl+V doesn't paste here). Type it, or right-click to paste." -ForegroundColor Yellow
            continue
        }
        return $v
    }
}

function Test-GeminiKey($key) {
    # one free "list models" call: proves the key is valid before it is stored
    try {
        $r = Invoke-RestMethod -Uri "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1" `
            -Headers @{ "x-goog-api-key" = $key } -TimeoutSec 20
        return [bool]$r.models
    } catch { return $false }
}

function Read-GeminiKey {
    # Preferred: copy the key in AI Studio, the script reads it from the clipboard (nothing typed or pasted).
    $clip = ""
    try { $clip = ((Get-Clipboard -Raw) -as [string]).Trim() } catch { }
    if ($clip -match '^[A-Za-z0-9_\-\.]{30,}$') {
        $masked = $clip.Substring(0, 4) + "..." + $clip.Substring($clip.Length - 4)
        if ((Read-Host "Use the Gemini key on your clipboard ($masked)? [Y/n]") -notmatch '^[nN]') { $k = $clip }
    }
    if (-not $k) { $k = Read-Secret "Gemini API key (type it, or right-click to paste)" }
    while (-not (Test-GeminiKey $k)) {
        Write-Host "Google rejected that key (or it was mistyped). Copy it again from https://aistudio.google.com/apikey" -ForegroundColor Yellow
        Read-Host "Then press Enter to read it from the clipboard" | Out-Null
        try { $k = ((Get-Clipboard -Raw) -as [string]).Trim() } catch { $k = Read-Secret "Gemini API key" }
    }
    Write-Host "Key OK (checked with Google)." -ForegroundColor Green
    try { Set-Clipboard -Value " " } catch { }   # don't leave the key on the clipboard
    return $k
}

function Set-Secret($name, $value) {
    # write via a temp file (UTF-8, no BOM) so non-ASCII passwords survive; delete it right after
    $tmp = [IO.Path]::GetTempFileName()
    try {
        [IO.File]::WriteAllText($tmp, $value)
        if (Try-Run secrets describe $name --project $Project) {
            Run secrets versions add $name --data-file=$tmp --project $Project | Out-Null
        } else {
            Run secrets create $name --replication-policy=automatic --data-file=$tmp --project $Project | Out-Null
        }
    } finally { Remove-Item $tmp -Force -ErrorAction SilentlyContinue }
    Run secrets add-iam-policy-binding $name --member="serviceAccount:$Sa" `
        --role=roles/secretmanager.secretAccessor --project $Project --condition=None | Out-Null
}

if (-not (Get-Command gcloud -ErrorAction SilentlyContinue)) {
    throw "gcloud not found. Install it:  winget install Google.CloudSDK   then open a new terminal and run:  gcloud init"
}
Run config set project $Project | Out-Null

switch ($Action) {
    # ------------------------------------------------------------------------------------------ setup
    "setup" {
        Step "Checking billing is linked"
        $acct = (& gcloud billing projects describe $Project --format="value(billingAccountName)").Trim()
        if (-not $acct) { throw "Project $Project has no billing account. Link one in the console (Billing) first." }

        Step "Enabling APIs (free)"
        Run services enable run.googleapis.com artifactregistry.googleapis.com cloudbuild.googleapis.com `
            secretmanager.googleapis.com storage.googleapis.com billingbudgets.googleapis.com --project $Project

        Step "Artifact Registry repo '$Repo' in $Region (keeps only the newest image)"
        if (-not (Try-Run artifacts repositories describe $Repo --location $Region --project $Project)) {
            Run artifacts repositories create $Repo --repository-format=docker --location $Region `
                --description="Saathi images" --project $Project
        }
        $policy = [IO.Path]::GetTempFileName()
        [IO.File]::WriteAllText($policy, '[{"name":"keep-newest","action":{"type":"Keep"},"mostRecentVersions":{"keepCount":1}},{"name":"delete-rest","action":{"type":"Delete"},"condition":{"tagState":"any"}}]')
        Run artifacts repositories set-cleanup-policies $Repo --location $Region --policy=$policy --no-dry-run --project $Project | Out-Null
        Remove-Item $policy -Force

        Step "Service account $SaName (the app runs as this, with only the access it needs)"
        if (-not (Try-Run iam service-accounts describe $Sa --project $Project)) {
            Run iam service-accounts create $SaName --display-name="Saathi Cloud Run" --project $Project
            Start-Sleep -Seconds 10   # IAM needs a moment before the new account can be used
        }

        Step "Cloud Build can push images (default build service account)"
        $num = (& gcloud projects describe $Project --format="value(projectNumber)").Trim()
        Run projects add-iam-policy-binding $Project --member="serviceAccount:$num-compute@developer.gserviceaccount.com" `
            --role=roles/cloudbuild.builds.builder --condition=None | Out-Null

        Step "Bucket gs://$Bucket for chats/notes/docs (no soft-delete = no paying for old copies)"
        if (-not (Try-Run storage buckets describe "gs://$Bucket")) {
            Run storage buckets create "gs://$Bucket" --location $Region --uniform-bucket-level-access `
                --public-access-prevention --soft-delete-duration=0 --project $Project
        }
        Run storage buckets add-iam-policy-binding "gs://$Bucket" --member="serviceAccount:$Sa" `
            --role=roles/storage.objectUser | Out-Null

        Step "Secrets (typed input is hidden, stored only in Secret Manager)"
        $k = Read-GeminiKey
        Set-Secret $Secrets.gemini $k
        $p = Read-Secret "Choose the app login password (12+ characters)"
        while ($p.Length -lt 12) {
            Write-Host "Too short, try again." -ForegroundColor Yellow
            $p = Read-Secret "Choose the app login password (12+ characters)"
        }
        Set-Secret $Secrets.password $p
        $rand = -join ((1..48) | ForEach-Object { [char[]]"abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789" | Get-Random })
        Set-Secret $Secrets.session $rand
        $k = $null; $p = $null; $rand = $null

        Step "Budget alert (emails you; note: alerts do NOT stop spending)"
        $acctId = $acct -replace "^billingAccounts/", ""
        $cur = (& gcloud billing accounts describe $acctId --format="value(currencyCode)" 2>$null)
        if (-not $cur) { $cur = "INR" }
        $cur = $cur.Trim()
        $amt = if ($Budget -gt 0) { $Budget } elseif ($cur -eq "INR") { 200 } else { 3 }
        $exists = & gcloud billing budgets list --billing-account=$acctId --format="value(displayName)" 2>$null |
            Where-Object { $_ -eq "saathi-5-days" }
        if (-not $exists) {
            Run billing budgets create --billing-account=$acctId --display-name="saathi-5-days" `
                --budget-amount="$amt$cur" --filter-projects="projects/$Project" `
                --threshold-rule=percent=0.10 --threshold-rule=percent=0.50 --threshold-rule=percent=0.90 `
                --threshold-rule=percent=1.0 | Out-Null
        }
        Write-Host "Budget: $amt $cur with e-mails at 10/50/90/100 %."
        Write-Host "`nSetup done. Next:  .\deploy\cloudrun.ps1 deploy -Project $Project" -ForegroundColor Green
    }

    # ------------------------------------------------------------------------------------------ deploy
    "deploy" {
        $root = Split-Path -Parent $PSScriptRoot
        if ($FromImage) {
            $Image = $FromImage
            # Cloud Run pulls Docker Hub images through mirror.gcr.io, which can keep serving an old ":latest".
            # Pin the digest Docker Hub has right now, so the deploy always gets the image just pushed.
            if ($Image -match '^(?:docker\.io/)?([\w.-]+)/([\w.-]+):([\w.-]+)$') {
                $tag = Invoke-RestMethod "https://hub.docker.com/v2/repositories/$($Matches[1])/$($Matches[2])/tags/$($Matches[3])" -TimeoutSec 20
                if ($tag.digest) { $Image = "docker.io/$($Matches[1])/$($Matches[2])@$($tag.digest)" }
                Write-Host "  Docker Hub $($Matches[3]) = $($tag.digest) (pushed $($tag.last_updated))"
            }
            Step "Using the image $Image (no build)"
        } else {
            Step "Building the image in Cloud Build (~15-25 min: installs packages and bakes ~2 GB of models)"
            Push-Location $root
            try { Run builds submit --tag $Image --timeout=3600s --project $Project . }
            finally { Pop-Location }
        }

        Step "Deploying to Cloud Run ($Cpu vCPU / $Memory, scale 0..1, request-based billing)"
        $envs = "^;^STORAGE_BACKEND=gcs;GCS_BUCKET=$Bucket;IDLE_DISCONNECT_MIN=$IdleMinutes;CPU_THREADS=$Cpu;" +
                "STT_ENGINE=hybrid;TIMEZONE=Asia/Kolkata;DEFAULT_CITY=Bangalore;LOG_LEVEL=INFO"
        $sec = "GEMINI_API_KEY=$($Secrets.gemini):latest,APP_PASSWORD=$($Secrets.password):latest," +
               "SESSION_SECRET=$($Secrets.session):latest"
        if (Try-Run secrets describe $Secrets.news --project $Project) { $sec += ",CURRENTS_API_KEY=$($Secrets.news):latest" }
        Run run deploy $Service --image $Image --region $Region --service-account $Sa `
            --cpu $Cpu --memory $Memory --min-instances 0 --max-instances 1 --concurrency 10 `
            --timeout 3600 --cpu-boost --cpu-throttling --port 8080 --allow-unauthenticated `
            --set-env-vars $envs --set-secrets $sec --project $Project
        $url = (& gcloud run services describe $Service --region $Region --format="value(status.url)").Trim()
        Write-Host "`nLive at: $url   (sign in with your app password)" -ForegroundColor Green
        Write-Host "Check:   $url/healthz"
    }

    # ------------------------------------------------------------------------------------- set-news-key
    "set-news-key" {
        Step "Store the Currents news key from .env in Secret Manager (used from the next deploy)"
        $envFile = Join-Path (Split-Path -Parent $PSScriptRoot) ".env"
        $line = if (Test-Path $envFile) { Get-Content $envFile | Where-Object { $_ -match '^\s*CURRENTS_API_KEY\s*=' } | Select-Object -Last 1 }
        $k = if ($line) { ($line -split '=', 2)[1].Trim().Trim('"') } else { "" }
        if (-not $k) { throw "No CURRENTS_API_KEY in .env. Add it there first." }
        Set-Secret $Secrets.news $k
        $k = $null
        Write-Host "Saved. Now run:  .\deploy\cloudrun.ps1 deploy -Project $Project" -ForegroundColor Green
    }

    # ------------------------------------------------------------------------------------------ set-key
    "set-key" {
        Step "Replace the Gemini key (copy it in AI Studio first)"
        $k = Read-GeminiKey
        Set-Secret $Secrets.gemini $k
        $k = $null
        # disable older versions so only the new key is ever used (and old ones stop counting toward the free 6)
        $latest = (& gcloud secrets versions list $Secrets.gemini --filter="state=enabled" --sort-by="~createTime" --format="value(name)" --project $Project) | Select-Object -Skip 1
        foreach ($v in $latest) { if ($v) { Try-Run secrets versions disable $v --secret $Secrets.gemini --project $Project | Out-Null } }
        Step "Restarting the service so it reads the new key (new revision, ~1 min, no rebuild)"
        if (Try-Run run services describe $Service --region $Region --project $Project) {
            Run run services update $Service --region $Region --project $Project `
                --update-env-vars "KEY_UPDATED=$(Get-Date -Format yyyyMMddHHmmss)" | Out-Null
            Write-Host "Done. Reload the Saathi page and try again." -ForegroundColor Green
        } else {
            Write-Host "Saved. The service isn't deployed yet; run 'deploy' next." -ForegroundColor Green
        }
    }

    # ------------------------------------------------------------------------------------------ status
    "status" {
        & gcloud run services describe $Service --region $Region `
            --format="table(status.url,spec.template.spec.containers[0].resources.limits.cpu,spec.template.spec.containers[0].resources.limits.memory,spec.template.metadata.annotations['autoscaling.knative.dev/maxScale'])"
        Write-Host "`nImages in the registry (storage is billed after 0.5 GB):"
        & gcloud artifacts docker images list "$Region-docker.pkg.dev/$Project/$Repo" --include-tags --format="table(package,tags,createTime)"
        Write-Host "`nBucket size:"
        & gcloud storage du "gs://$Bucket" --summarize
        Write-Host "`nSpend so far: https://console.cloud.google.com/billing  (Reports, filter by project $Project)"
    }

    # ------------------------------------------------------------------------------------------ backup
    "backup" {
        $dest = Join-Path (Split-Path -Parent $PSScriptRoot) ("backup-" + (Get-Date -Format "yyyyMMdd-HHmm"))
        Step "Downloading gs://$Bucket to $dest"
        Run storage cp -r "gs://$Bucket/*" $dest
        Write-Host "Saved. The database is $dest\saathi\db\assistant.db (put it in data\ to use it locally)."
    }

    # ------------------------------------------------------------------------------------------ teardown
    "teardown" {
        Write-Host "This deletes the Cloud Run service, images, bucket (your saved chats/notes/docs), secrets," -ForegroundColor Yellow
        Write-Host "service account and budget in project $Project. Run 'backup' first if you want your data." -ForegroundColor Yellow
        if ((Read-Host "Type DELETE to continue") -ne "DELETE") { Write-Host "Cancelled."; return }
        Step "Cloud Run service";   Try-Run run services delete $Service --region $Region --quiet | Out-Null
        Step "Image registry";      Try-Run artifacts repositories delete $Repo --location $Region --quiet | Out-Null
        Step "Data bucket";         Try-Run storage rm -r "gs://$Bucket" | Out-Null
        Step "Cloud Build source uploads"; Try-Run storage rm -r "gs://${Project}_cloudbuild" | Out-Null
        Step "Secrets";             foreach ($s in $Secrets.Values) { Try-Run secrets delete $s --quiet | Out-Null }
        Step "Service account";     Try-Run iam service-accounts delete $Sa --quiet | Out-Null
        $acct = (& gcloud billing projects describe $Project --format="value(billingAccountName)" 2>$null)
        if ($acct) {
            $acctId = $acct.Trim() -replace "^billingAccounts/", ""
            $b = & gcloud billing budgets list --billing-account=$acctId --format="value(name,displayName)" 2>$null |
                Where-Object { $_ -match "saathi-5-days" } | ForEach-Object { ($_ -split "\s+")[0] }
            foreach ($n in $b) { Step "Budget"; Try-Run billing budgets delete $n --billing-account=$acctId --quiet | Out-Null }
        }
        Write-Host "`nDone. Nothing from Saathi is left running or stored." -ForegroundColor Green
        if ($Project -like "gen-lang-client-*") {
            Write-Host "Do NOT delete this project: it holds your Gemini API key (AI Studio created it)." -ForegroundColor Yellow
        } else {
            Write-Host "Surest way to stop ALL charges:  gcloud projects delete $Project   (recoverable for 30 days)"
        }
    }
}
