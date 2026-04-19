"""
One-time Strava OAuth authorisation helper.

Run this script once in an interactive terminal to get a token with
activity:read_all scope. The token is saved to strava_token.json and
subsequent syncs will use it automatically (auto-refreshing as needed).

Usage:
    python strava_auth.py
"""

import json
import os
import webbrowser
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from dotenv import load_dotenv
from stravalib import Client

load_dotenv()

TOKEN_FILE = Path(__file__).parent / "strava_token.json"


def main():
    client_id = int(os.environ["STRAVA_CLIENT_ID"])
    client_secret = os.environ["STRAVA_CLIENT_SECRET"]
    redirect_uri = os.getenv("STRAVA_REDIRECT_URI", "http://localhost/")

    client = Client()

    auth_url = client.authorization_url(
        client_id=client_id,
        redirect_uri=redirect_uri,
        scope=["read", "activity:read_all"],
    )

    print("\n=== Strava OAuth Authorisation ===\n")
    print("1. Open this URL in your browser:\n")
    print(f"   {auth_url}\n")
    print("2. Click 'Authorize' on the Strava page.")
    print("3. Your browser will redirect to localhost (it will show an error — that's fine).")
    print("4. Copy the FULL URL from your browser address bar and paste it below.\n")

    try:
        webbrowser.open(auth_url)
    except Exception:
        pass

    redirect_response = input("Paste the full redirect URL here: ").strip()

    code = parse_qs(urlparse(redirect_response).query).get("code", [None])[0]
    if not code:
        print("\nError: could not find 'code' in the URL. Make sure you copied the full redirect URL.")
        return

    print("\nExchanging code for tokens...")
    token_response = client.exchange_code_for_token(
        client_id=client_id,
        client_secret=client_secret,
        code=code,
    )

    tokens = {
        "access_token": token_response["access_token"],
        "refresh_token": token_response["refresh_token"],
        "expires_at": token_response["expires_at"],
    }
    TOKEN_FILE.write_text(json.dumps(tokens, indent=2))

    print(f"\nSuccess! Token saved to {TOKEN_FILE}")
    print(f"Scope granted: {token_response.get('scope', 'unknown')}")
    print("\nYou can now run: python main.py sync --strava --limit 5\n")


if __name__ == "__main__":
    main()
