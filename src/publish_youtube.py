from __future__ import annotations
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
import requests

TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
VERIFY_URL = "https://www.googleapis.com/youtube/v3/videos"


def require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required GitHub Actions secret: {name}")
    return value


def verify_video(session: requests.Session, video_id: str, timeout_seconds: int = 600) -> dict:
    deadline = time.monotonic() + timeout_seconds
    last = {}
    while time.monotonic() < deadline:
        response = session.get(VERIFY_URL, params={"part": "status,processingDetails,snippet", "id": video_id}, timeout=45)
        response.raise_for_status()
        items = response.json().get("items", [])
        if not items:
            raise RuntimeError("YouTube upload returned an ID but the video is not visible to the authorized channel.")
        last = items[0]
        processing = last.get("processingDetails", {}).get("processingStatus", "unknown")
        upload_status = last.get("status", {}).get("uploadStatus", "unknown")
        if upload_status == "rejected":
            raise RuntimeError("YouTube rejected the uploaded video during processing.")
        if processing == "succeeded" and upload_status == "processed":
            return last
        if processing == "failed":
            raise RuntimeError("YouTube video processing failed.")
        time.sleep(15)
    raise TimeoutError(f"YouTube processing was not verified before timeout; last state={last.get('processingDetails', {}).get('processingStatus', 'unknown')}.")


def main(video_path: str, post_path: str) -> None:
    client_id = require_env("YOUTUBE_CLIENT_ID")
    client_secret = require_env("YOUTUBE_CLIENT_SECRET")
    refresh_token = require_env("YOUTUBE_REFRESH_TOKEN")
    privacy = os.environ.get("YOUTUBE_PRIVACY_STATUS", "private").strip().lower() or "private"
    if privacy not in {"private", "unlisted", "public"}:
        raise RuntimeError("YOUTUBE_PRIVACY_STATUS must be private, unlisted, or public")

    session = requests.Session()
    token_response = session.post(TOKEN_URL, data={
        "client_id": client_id, "client_secret": client_secret,
        "refresh_token": refresh_token, "grant_type": "refresh_token",
    }, timeout=45)
    token_response.raise_for_status()
    access_token = token_response.json()["access_token"]
    session.headers.update({"Authorization": f"Bearer {access_token}"})

    post = json.loads(Path(post_path).read_text(encoding="utf-8"))
    metadata = {"snippet": {"title": post["title"][:100], "description": post["caption"][:5000],
                            "tags": post.get("hashtags", []), "categoryId": "27"},
                "status": {"privacyStatus": privacy}}
    video = Path(video_path)
    size = video.stat().st_size
    headers = {"Content-Type": "application/json; charset=UTF-8", "X-Upload-Content-Type": "video/mp4",
               "X-Upload-Content-Length": str(size)}
    start = session.post(UPLOAD_URL, params={"uploadType": "resumable", "part": "snippet,status"},
                         headers=headers, json=metadata, timeout=60)
    start.raise_for_status()
    upload_url = start.headers.get("Location")
    if not upload_url:
        raise RuntimeError("YouTube did not return a resumable upload URL")
    with video.open("rb") as f:
        uploaded = requests.put(upload_url, data=f,
                                headers={"Content-Type": "video/mp4", "Content-Length": str(size)},
                                timeout=(60, 900))
    uploaded.raise_for_status()
    video_id = uploaded.json().get("id")
    if not video_id:
        raise RuntimeError("YouTube upload response did not contain a video ID")
    # Poll authenticated channel API until the server has processed the uploaded media.
    verified = verify_video(session, video_id)
    receipt = {"platform": "youtube", "status": "verified_processed", "video_id": video_id,
               "privacy": privacy, "title": post["title"], "date": post["date"],
               "verified_at": datetime.now(timezone.utc).isoformat(),
               "processing_status": verified.get("processingDetails", {}).get("processingStatus"),
               "upload_status": verified.get("status", {}).get("uploadStatus")}
    receipt_dir = Path("out/receipts")
    receipt_dir.mkdir(parents=True, exist_ok=True)
    (receipt_dir / "youtube.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    print(f"VERIFIED: YouTube video {video_id} is processed; privacy={privacy}.")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: python src/publish_youtube.py VIDEO.mp4 POST.json")
    main(sys.argv[1], sys.argv[2])
