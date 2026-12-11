from __future__ import annotations
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from cryptography.fernet import Fernet
import requests

ROOT = Path(__file__).resolve().parents[1]
TOKEN_FILE = ROOT / "data" / "ig_token.enc"
META_FILE = ROOT / "data" / "ig_token_meta.json"


def env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required GitHub Actions variable/secret: {name}")
    return value


def load_token(key: bytes) -> tuple[str, dict]:
    if not TOKEN_FILE.exists() or not META_FILE.exists():
        raise RuntimeError("Missing encrypted Instagram token. Follow the setup guide.")
    token = Fernet(key).decrypt(TOKEN_FILE.read_bytes()).decode("utf-8")
    meta = json.loads(META_FILE.read_text(encoding="utf-8"))
    return token, meta


def save_token(key: bytes, token: str, expires_in: int) -> None:
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_bytes(Fernet(key).encrypt(token.encode("utf-8")))
    META_FILE.write_text(json.dumps({"expires_at": int(time.time()) + int(expires_in),
        "refreshed_at": datetime.now(timezone.utc).isoformat(),
        "note": "Encrypted token; Fernet key belongs in GitHub Actions Secrets only."}, indent=2), encoding="utf-8")


def refresh_if_needed(key: bytes, token: str, meta: dict) -> str:
    if int(meta.get("expires_at", 0)) - int(time.time()) > 14 * 24 * 60 * 60:
        return token
    response = requests.get("https://graph.instagram.com/refresh_access_token",
        params={"grant_type": "ig_refresh_token", "access_token": token}, timeout=45)
    response.raise_for_status()
    result = response.json()
    new_token = result.get("access_token")
    expires_in = int(result.get("expires_in", 0))
    if not new_token or expires_in < 7 * 24 * 60 * 60:
        raise RuntimeError("Instagram token refresh returned an unexpected response")
    save_token(key, new_token, expires_in)
    print("Instagram access token refreshed and encrypted.")
    return new_token


def publish_reel(token: str, user_id: str, api_version: str, video_url: str, cover_url: str, caption: str) -> dict:
    base = f"https://graph.instagram.com/{api_version}/{user_id}"
    head = requests.head(video_url, allow_redirects=True, timeout=45)
    if head.status_code >= 400:
        raise RuntimeError(f"Instagram video URL is not publicly reachable: HTTP {head.status_code}")
    if "video" not in head.headers.get("Content-Type", "").lower() and not video_url.lower().endswith(".mp4"):
        raise RuntimeError("Instagram source URL does not appear to be an MP4 video")
    create = requests.post(f"{base}/media", data={"media_type": "REELS", "video_url": video_url,
        "cover_url": cover_url, "caption": caption[:2200], "share_to_feed": "true", "access_token": token}, timeout=60)
    create.raise_for_status()
    creation_id = create.json().get("id")
    if not creation_id:
        raise RuntimeError("Instagram did not return a media container ID")
    status = "IN_PROGRESS"
    for _ in range(60):
        time.sleep(10)
        check = requests.get(f"https://graph.instagram.com/{api_version}/{creation_id}",
            params={"fields": "status_code", "access_token": token}, timeout=45)
        check.raise_for_status()
        status = check.json().get("status_code", "UNKNOWN")
        if status == "FINISHED": break
        if status in {"ERROR", "EXPIRED"}:
            raise RuntimeError(f"Instagram media processing failed: {status}")
    if status != "FINISHED":
        raise TimeoutError(f"Instagram media container was not ready; last state={status}")
    publish = requests.post(f"{base}/media_publish", data={"creation_id": creation_id, "access_token": token}, timeout=60)
    publish.raise_for_status()
    media_id = publish.json().get("id")
    if not media_id:
        raise RuntimeError("Instagram publish response did not contain a media ID")
    # Confirm that the new media object is readable and has a permalink.
    verify = requests.get(f"https://graph.instagram.com/{api_version}/{media_id}",
        params={"fields": "id,permalink,timestamp,media_type,caption", "access_token": token}, timeout=45)
    verify.raise_for_status()
    media = verify.json()
    if str(media.get("id")) != str(media_id) or not media.get("permalink"):
        raise RuntimeError("Instagram returned a publish ID but the media permalink could not be verified")
    return media


def main(post_path: str) -> None:
    key = env("IG_TOKEN_FERNET_KEY").encode("utf-8")
    user_id = env("IG_USER_ID")
    api_version = env("IG_API_VERSION")
    if not api_version.startswith("v"):
        raise RuntimeError("IG_API_VERSION must be an explicit Meta version such as vXX.X")
    base_url = env("PAGES_BASE_URL").rstrip("/")
    token, meta = load_token(key)
    token = refresh_if_needed(key, token, meta)
    post = json.loads(Path(post_path).read_text(encoding="utf-8"))
    video_url = f"{base_url}/media/{post['video_filename']}"
    cover_url = f"{base_url}/media/{post['cover_filename']}"
    media = publish_reel(token, user_id, api_version, video_url, cover_url, post["caption"])
    receipt = {"platform": "instagram", "status": "verified_published", "media_id": media["id"],
        "permalink": media["permalink"], "media_type": media.get("media_type"), "date": post["date"],
        "verified_at": datetime.now(timezone.utc).isoformat()}
    receipt_dir = Path("out/receipts")
    receipt_dir.mkdir(parents=True, exist_ok=True)
    (receipt_dir / "instagram.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    print(f"VERIFIED: Instagram Reel {media['permalink']}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python src/publish_instagram.py POST.json")
    main(sys.argv[1])
