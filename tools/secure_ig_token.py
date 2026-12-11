from __future__ import annotations
import getpass
import json
import time
from pathlib import Path
from cryptography.fernet import Fernet

ROOT = Path(__file__).resolve().parents[1]
TOKEN_FILE = ROOT / "data" / "ig_token.enc"
META_FILE = ROOT / "data" / "ig_token_meta.json"


def main() -> None:
    print("This tool encrypts your long-lived Instagram token locally. It does not upload anything.")
    token = getpass.getpass("Paste the long-lived Instagram User token (input hidden): ").strip()
    if len(token) < 30:
        raise SystemExit("That token looks too short; nothing was written.")
    key = Fernet.generate_key()
    expires = input("Token lifetime in days [60]: ").strip() or "60"
    days = int(expires)
    if days < 7 or days > 90:
        raise SystemExit("Enter a token lifetime between 7 and 90 days.")
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_bytes(Fernet(key).encrypt(token.encode("utf-8")))
    META_FILE.write_text(json.dumps({
        "expires_at": int(time.time()) + days * 24 * 60 * 60,
        "refreshed_at": None,
        "note": "Encrypted token; Fernet key belongs in GitHub Actions Secrets only."
    }, indent=2), encoding="utf-8")
    print("\nCreated data/ig_token.enc and data/ig_token_meta.json")
    print("Add this value as the GitHub Actions Secret named IG_TOKEN_FERNET_KEY:")
    print(key.decode("utf-8"))
    print("Never add the token or this key to a public code file or share them in chat.")


if __name__ == "__main__":
    main()
