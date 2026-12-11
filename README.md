# Daily Social Manager — phone-managed, open-source starter

This repository template builds two original vertical shorts each day (slot 1 at 13:30 IST and slot 2 at 19:30 IST) and can publish it to YouTube Shorts and Instagram Reels using their official APIs.

## What it does

1. Selects a different topic for each of two daily slots from a 60-topic evergreen bank covering language, science, technology, geography, history, mathematics, nature, and practical knowledge.
2. Uses a small local Qwen instruct model (no paid AI API) to draft a Hindi-English script and post metadata.
3. Creates Hindi narration with Piper TTS.
4. Makes original 1080 × 1920 slides and a cover image with Pillow; FFmpeg renders an MP4.
5. Uploads each daily video to YouTube through the YouTube Data API.
6. Deploys a rolling seven-day media library to GitHub Pages, then publishes each Reel through Meta's official Instagram API.
7. Refreshes and re-encrypts the Instagram long-lived token when needed; stores encrypted token state and a daily run heartbeat.

The phone is only the control panel. Video generation and publishing run on GitHub's cloud runners; your Redmi does not need to stay on or run the model.

## Important limits

- This is a configurable project template, not an already-connected manager. It cannot publish until you create/authorize the platform apps and add the required GitHub secrets and variables.
- Do not treat this as guaranteed unattended service. GitHub, Google, Meta, network, account-permission, token, or API changes can interrupt publishing. Check failed workflow notifications and the Actions page periodically.
- Use a **public GitHub repository** for free standard Actions runners and GitHub Pages. That also makes the source code public. Never put passwords, API tokens, OAuth files, or personal information in the code. Secrets are stored in GitHub Actions Secrets; the Instagram token file in `data/` is encrypted.
- GitHub automatically disables scheduled workflows in public repositories after 60 days with no repository activity. The heartbeat job makes a small commit after each daily run, but if the workflow itself stops running, you must re-enable it manually.
- The project makes mixed-topic evergreen educational Shorts by default. It does not generate breaking-news or trend-based claims; the supplied topic facts are the source material. The current local model is small; review every early output for factual and language quality before enabling public posting. The system uses a curated evergreen topic bank, not live web research. Automated verification confirms platform processing and returns a post ID/permalink; it cannot judge whether the lesson is accurate, useful, or policy-safe. It does not research current events or fact-check the web.
- The generated image is also used as the Instagram Reel cover and the first video frame. YouTube Shorts cover-frame selection is not guaranteed by the upload API on every client. The verification receipt proves API processing and media-object retrieval, not that a post is publicly visible to every viewer.
- No stock clips, commercial music, scraped Instagram login, private Instagram endpoints, or unofficial auto-like/follow/comment actions are used.

## Free components

- GitHub Actions: standard hosted runners are free for public repositories.
- GitHub Pages: free for public repositories; it hosts the current and recent MP4s so Instagram can fetch a public `video_url`.
- Qwen2.5 1.5B Instruct GGUF: local CPU inference, Apache-2.0 model license.
- Piper TTS: local neural speech (the current upstream runtime is GPL-3.0); the Hindi Rohan voice model is supplied separately. Check its individual model-card/dataset terms before commercial monetization.
- FFmpeg + Python/Pillow: video and cover rendering.
- YouTube Data API and Instagram publishing API: API access is free, subject to each platform's rules and quotas.

No subscription or paid AI API is required by this design. For predictable zero Actions charges, use a public repository with standard runners; GitHub Free private repositories include 2,000 Actions minutes/month, which two daily model builds could exceed. Public repository source is visible to everyone, so never commit secrets or private data. GitHub Pages also has a 1 GB site-size limit and a soft 100 GB/month bandwidth limit. A phone data connection is still required for setup and account/API operations. Free-service policies can change.

## First-time setup (Android phone)

**Age/account note:** account ownership, developer agreements, and platform age requirements must be handled by an eligible account holder with a parent/guardian where required. Never falsify age or share credentials in chat. This project does not bypass age checks or platform rules.

### 1. Create the GitHub repository

1. Open GitHub in your mobile browser and create a **new public repository** named `daily-social-manager`.
2. Upload all files from this folder, preserving their paths, or upload the ZIP and extract it into the repository.
3. In **Settings → Pages → Build and deployment**, choose **GitHub Actions** as the source.
4. In **Settings → Secrets and variables → Actions → Variables**, add:
   - `PAGES_BASE_URL` = `https://YOUR-GITHUB-USERNAME.github.io/daily-social-manager`
   - `YT_ENABLED` = `false` initially
   - `IG_ENABLED` = `false` initially
   - `IG_API_VERSION` = a currently supported Meta Graph API version, checked in Meta documentation when setting up
5. Keep the repository public. The `data/ig_token.enc` file is encrypted; do not upload any plaintext token.

### 2. Configure YouTube (one-time account authorization)

Because you are under 18, involve a parent/guardian for developer-account agreements, account ownership, and permissions where the platform requires an adult account holder. Do not enter a false birth date or bypass an age rule. Do not share passwords or tokens in chat.

1. In Google Cloud Console, create a project and enable **YouTube Data API v3**.
2. Configure the OAuth consent screen as External. For long-term refresh tokens, the app must not remain in **Testing** mode; Google documents that external apps left in Testing normally receive refresh tokens that expire after 7 days. Use the app only for your own channel and request the narrow `youtube.upload` scope.
3. Create an OAuth client and complete the one-time authorization for the YouTube channel. Obtain the refresh token using a local OAuth helper of your choice. Store the following as **Actions Secrets**:
   - `YOUTUBE_CLIENT_ID`
   - `YOUTUBE_CLIENT_SECRET`
   - `YOUTUBE_REFRESH_TOKEN`
4. Set variable `YT_ENABLED` to `true` only after a private/unlisted test upload has succeeded. Set secret `YOUTUBE_PRIVACY_STATUS` to `public` only when you are ready for public daily posting. It defaults to `private` for safety.

### 3. Configure Instagram Reels

This uses the official Instagram API with Instagram Login, not password automation. It requires an eligible Professional (Business or Creator) Instagram account and the `instagram_business_basic` and `instagram_business_content_publishing` permissions. Meta's Instagram Login API does not require a Facebook Page link.

1. In Meta for Developers, create an app and add the Instagram API with Instagram Login product.
2. Authorize an eligible target Instagram Professional account and obtain a **long-lived** Instagram User access token. Record the numeric Instagram User ID. Set `IG_API_VERSION` to the currently supported version; the workflow intentionally fails closed if it is missing.
3. Install Python 3 and `cryptography` in a private local environment (for example, a trusted local Python environment). Run:

   ```bash
   python -m pip install cryptography
   python tools/secure_ig_token.py
   ```

   The tool prompts privately for the long-lived token, creates `data/ig_token.enc` and `data/ig_token_meta.json`, and prints one Fernet key. Do not paste the token into a public file or a workflow log.
4. Commit the two generated `data/` files to your repository. Add the printed key as the Actions Secret `IG_TOKEN_FERNET_KEY` and the account ID as the Actions Variable `IG_USER_ID`.
5. Set `IG_ENABLED` to `true` only after YouTube and Pages deployment are working. Confirm `PAGES_BASE_URL` is correct and publicly accessible.

Meta may ask for app review or additional permission checks depending on the account and app setup. Access can be revoked or expire; automatic refresh cannot recover from revoked permissions or a disabled app.

### 4. Run a controlled test

1. Open **Actions → Daily Social Manager → Run workflow** and choose slot 1 or slot 2.
2. Keep `YT_ENABLED=false` and `IG_ENABLED=false` for the first build. Confirm the video, cover, and post metadata artifacts are created and the Pages site contains the MP4.
3. Enable YouTube with `YOUTUBE_PRIVACY_STATUS=private` or `unlisted`, run again, and inspect the uploaded video in YouTube Studio.
4. After a successful test, set YouTube privacy to `public` and `YT_ENABLED=true`.
5. Enable Instagram only after the Reel container and media URL test succeeds. Then set `IG_ENABLED=true`.

## Change the channel topic or language

- Edit `topics/english_lessons.json` to add, remove, or replace topic seeds.
- Edit `config.json` for duration, video quality, voice model, and the text shown on each slide.
- The default is Hindi narration with English terms/examples and a mixed evergreen topic bank. Edit `topics/english_lessons.json` to change the mix. The same Hindi voice model is used for both daily slots.

## Daily schedule and monitoring

The workflow runs twice daily at 13:30 and 19:30 India Standard Time (08:00 and 14:00 UTC). Each run builds and publishes one unique video to both selected platforms. This means two YouTube Shorts and two Instagram Reels per day, using two distinct videos. You can change the UTC cron in `.github/workflows/daily.yml`. A heartbeat commit is written after each run. A failed publishing job remains visible in GitHub Actions. Publisher jobs create a verification receipt only after the platform API confirms the media is processed and retrievable; receipts are retained as Actions artifacts for 14 days. Enable GitHub email notifications for failed workflow runs.

## Storage and data

GitHub Pages keeps up to seven days of media (14 videos and 14 covers). The workflow prunes older media on the next successful build. At a conservative 15–20 MB per 45-second video, 14 videos should stay around 210–280 MB plus covers, below the GitHub Pages 1 GB published-site limit, but file sizes and bandwidth must be checked in practice.

## License and responsibility

The code in this starter is MIT-licensed. Dependencies, model weights, fonts, and voice models keep their own licenses. You are responsible for checking platform policies, account eligibility, music/image rights, and local rules before publishing or monetizing content.
