# Daily Social Manager — System Map

This document describes the implementation in this repository. It distinguishes existing functionality from features that are not implemented yet.

## 1. End-to-end architecture

```mermaid
flowchart TD
    A[GitHub Actions schedule] --> B[Resolve slot 1 or 2]
    B --> C[Load config.json and topic bank]
    C --> D[Select today's topic]
    D --> E[Qwen 2.5 1.5B writes a four-slide script]
    E --> F[Piper creates Hindi speech audio]
    E --> G[Pillow draws four vertical slides]
    F --> H[FFmpeg renders four slide segments]
    G --> H
    H --> I[Concatenate segments into final MP4]
    I --> J[Create cover JPG and post JSON]
    J --> K[Copy current and recent media to public/media]
    K --> L[Deploy GitHub Pages]
    J --> M[YouTube upload job]
    L --> N[Instagram Reel publishing job]
    M --> O[YouTube processing verification receipt]
    N --> P[Instagram permalink verification receipt]
    O --> Q[Heartbeat and token-state finalizer]
    P --> Q
```

The phone is a control panel only. GitHub-hosted runners perform the scheduled work. The phone does not need to stay on during a run.

## 2. Schedule and volume

- Slot 1 is scheduled for 08:00 UTC, which is 13:30 in India Standard Time.
- Slot 2 is scheduled for 14:00 UTC, which is 19:30 in India Standard Time.
- Each run makes one new video and attempts to send that same video to each enabled platform.
- With both platforms enabled, the target is two YouTube uploads and two Instagram Reels per day: two distinct videos, syndicated to two platforms each.
- `workflow_dispatch` allows a manual run and requires choosing slot 1 or slot 2.

Cron scheduling is not an exact-time delivery guarantee. GitHub may queue a scheduled run, and a workflow can fail or be disabled. The active schedule is defined in `.github/workflows/daily.yml`; the `daily_videos` and `daily_slots` fields in `config.json` are descriptive at present and do not control the scheduler.

## 3. File-by-file map

| Path | Purpose |
|---|---|
| `.github/workflows/daily.yml` | Scheduler and cloud job orchestration. Installs tools, runs the builder, deploys Pages, runs enabled publisher jobs, saves receipts and writes a heartbeat. |
| `config.json` | Main content and rendering settings: channel label, topic scope, language, voice, dimensions, frame rate, duration limit, compression, retention, daily slots and slide branding. |
| `topics/english_lessons.json` | Curated bank of 60 topic records. First 30 focus on English learning; remaining 30 cover general knowledge subjects. Each record supplies a topic, a meaning/fact seed and an example. |
| `src/build.py` | Selects topic; asks the local language model for script JSON; draws slides; creates voice audio; renders and joins video segments; creates cover, post metadata and public media archive. |
| `src/publish_youtube.py` | Exchanges the stored OAuth refresh token for a temporary access token, uploads the MP4 using YouTube's resumable upload flow, polls processing status, and writes a receipt. |
| `src/publish_instagram.py` | Decrypts the Instagram token, refreshes it when near expiry, submits a Reel using a public Pages MP4 URL, polls container processing, publishes, checks for a permalink, and writes a receipt. |
| `tools/secure_ig_token.py` | Runs locally to encrypt a long-lived Instagram token and generate the Fernet key. The token is not printed; the key must be stored as a GitHub Actions Secret. |
| `tests/test_pipeline.py` | Automated checks for the topic selection, slide rendering, 1080×1920 video segment, schedule text and simulated publisher verification. These tests do not contact real YouTube or Meta accounts. |
| `requirements.txt` | Python libraries: Pillow (images), requests (HTTP/API calls), huggingface-hub (model retrieval), llama-cpp-python (local language-model inference), Piper TTS (speech), cryptography (token encryption). |
| `.gitignore` | Excludes local virtual environments, Python bytecode, model files, work files, generated outputs and public media from normal Git commits. |
| `README.md` | Setup instructions, credentials/variables, platform requirements, testing and limitations. |
| `data/` | Holds the encrypted Instagram token and expiry metadata after setup. The Fernet key must not be committed here. |

## 4. What happens inside the build stage

1. The workflow checks out the repository and sets up Python 3.11.
2. It restores cached model and voice files where available. It installs FFmpeg, fonts, native build tools and the Python packages.
3. The builder reads `config.json` and the topic bank.
4. `SLOT=1` or `SLOT=2` is used with the India-local date to choose a different topic for each slot. The topic index advances by two per day and wraps around when it reaches the end of the 60-topic bank.
5. Qwen 2.5 1.5B Instruct runs on the GitHub runner's CPU. It is not an external paid AI API. It generates a four-slide Hindi-English script in JSON.
6. Piper converts each slide's narration text into a WAV audio file using the `hi_IN-rohan-medium` voice model.
7. Pillow draws four 1080×1920 slide images using the same dark background, border, progress bar, headline and text-panel design.
8. FFmpeg turns each still slide plus its narration into an H.264/AAC MP4 segment, then concatenates the four segments.
9. The builder checks that the final video is no longer than 60 seconds, creates a JPG cover from slide one, and writes a JSON post record containing title, caption, hashtags, filenames and duration.
10. It retrieves recent media from the existing GitHub Pages site, adds the new video and cover, and refuses to deploy if the media folder exceeds a 750 MiB safety ceiling.

## 5. Output files

| Output | What it contains | Why it exists |
|---|---|---|
| `out/video-DATE-slotN.mp4` | Final narrated vertical video | Input to both publishing jobs. |
| `out/cover-DATE-slotN.jpg` | First slide as a JPG | Instagram Reel cover and first video frame. |
| `out/post-N.json` | Title, caption, hashtags, topic, date, duration and filenames | One source of metadata for both platforms. |
| `out/topic_index.txt` | Selected topic index and name | Small diagnostic record. |
| `public/media/` | Current and recent MP4/JPG files | Publicly accessible media URLs for Instagram and a seven-day rolling archive. |
| `public/index.html` | Minimal landing page | Makes the Pages site a simple public media host. |
| `out/receipts/youtube.json` | YouTube video ID, privacy and processing state | Evidence that the API accepted and processed the upload. |
| `out/receipts/instagram.json` | Instagram media ID and permalink | Evidence that the API published the Reel and returned a permalink. |

The workflow retains the daily-content artifact for one day and publisher receipts for 14 days. GitHub Pages is intended to keep seven dates of media: up to 14 videos and 14 covers.

## 6. Publishing job dependencies

### YouTube

- Runs only when the repository Actions Variable `YT_ENABLED` is exactly `true`.
- Reads `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET` and `YOUTUBE_REFRESH_TOKEN` from Actions Secrets.
- `YOUTUBE_PRIVACY_STATUS` controls `private`, `unlisted` or `public`; the code defaults to `private` when the secret is absent or blank.
- Upload is followed by polling the YouTube API until processing succeeds or an error/timeout occurs.
- A processed video is not proof that the video is public: privacy can still be private or unlisted.

### Instagram

- Runs only when `IG_ENABLED` is exactly `true`.
- Requires an eligible Instagram Professional account, the appropriate Meta API permissions, an Instagram User ID and a supported Graph API version.
- Reads `IG_USER_ID` and `IG_API_VERSION` from Actions Variables; reads `IG_TOKEN_FERNET_KEY` from Actions Secrets.
- The encrypted token and metadata are stored in `data/`. A refreshed encrypted token state is passed to the heartbeat job and committed back to the repository.
- The MP4 and cover must be reachable through `PAGES_BASE_URL`; Instagram fetches these files from the public URL.
- The publisher waits for Instagram's media container to finish processing, publishes it, then requests the media permalink.

## 7. GitHub settings required

### Actions Variables

- `PAGES_BASE_URL`: exact public Pages base URL, including the repository path where applicable.
- `YT_ENABLED`: `false` until a private/unlisted test passes; then `true` when ready.
- `IG_ENABLED`: `false` until a Reel test passes; then `true` when ready.
- `IG_USER_ID`: numeric Instagram Professional account ID.
- `IG_API_VERSION`: currently supported Meta Graph API version, checked at setup time.

### Actions Secrets

- `YOUTUBE_CLIENT_ID`
- `YOUTUBE_CLIENT_SECRET`
- `YOUTUBE_REFRESH_TOKEN`
- `YOUTUBE_PRIVACY_STATUS`
- `IG_TOKEN_FERNET_KEY`

Do not paste tokens, passwords or secret keys into chat, source files, commits, issue reports or workflow logs. Public repositories expose their source code to everyone.

## 8. Current implementation limits

- Visuals are a repeated four-slide text-card format. The selected "mixed styles" preference is not implemented yet: there are no rotating templates, b-roll scenes, character animation or generated illustrations.
- The topic bank is curated and finite. There is no live web research, current-news discovery, or source-linked fact-checking in the build process.
- The language model is small and can produce factual, grammatical or pronunciation errors. The prompt asks it to use supplied facts, but a prompt is not a verification system.
- Some `config.json` fields are not wired into runtime yet: `channel_name`, `niche`, `script_language`, `cta`, `daily_videos` and `daily_slots`. The active topic bank, hard-coded generation prompt and workflow cron determine those behaviours. `slide_brand_line`, voice, video dimensions, frame rate, encoding values, duration limit and media retention are active settings.
- The same Hindi voice is used for both daily slots. Narration quality, pronunciation and timing require real-output review.
- The cover is the first slide. The YouTube API does not guarantee the exact cover frame will be selected as the Shorts thumbnail in every client.
- The duplicate-post guard checks files in the current runner's `out/` folder. Since each scheduled run uses a fresh runner, that check does not provide a durable cross-run duplicate ledger. Avoid manually rerunning a slot after a successful publish unless you intend to publish the same topic/video again.
- The receipt confirms API processing or permalink retrieval, not viewer reach, engagement, recommendation eligibility or public visibility to every account.
- No real account upload has been tested by the repository's unit tests. End-to-end publishing remains unverified until each platform is authorized and a controlled test succeeds.
- Free platform policies, quotas, workflow availability, account permissions and token validity can change. This is not guaranteed to run unattended forever.

## 9. Failure diagnosis

| Symptom | First place to inspect | Common causes |
|---|---|---|
| No scheduled run | GitHub Actions tab | Actions disabled, invalid workflow, scheduled workflow disabled, queued run or repository issue. |
| Build fails | Build job log | Package/native compilation error, model download failure, insufficient time/memory, malformed model JSON, missing voice model or FFmpeg error. |
| Instagram skipped | Job condition and `IG_ENABLED` | Variable is missing or is not exactly `true`. |
| YouTube skipped | Job condition and `YT_ENABLED` | Variable is missing or is not exactly `true`. |
| YouTube auth/upload fails | YouTube job log | Missing secret, expired/revoked consent, OAuth client mismatch, API not enabled, quota or upload error. |
| Instagram fails before publishing | Instagram job log | Missing/invalid encrypted token or key, expired/revoked permissions, unsupported API version, professional-account eligibility or inaccessible Pages URL. |
| Instagram container does not finish | Instagram job log | Meta processing failure, unsupported media details, media fetch issue or timeout. |
| No verification receipt | Actions artifacts | Publisher did not reach its successful verification step; inspect the publisher log. |
| Old videos disappear | GitHub Pages site | A previous media archive could not be retrieved, Pages deployment failed, or retention/size settings changed. |

## 10. Privacy, age and operational safety

Account ownership, developer agreements and platform age requirements must be handled by an eligible account holder, with parent/guardian involvement where required. Do not falsify age or work around platform restrictions. Use official APIs only. Keep the repository public only with secrets stored in GitHub Actions Secrets and never committed as plain text.
