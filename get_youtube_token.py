import json
from pathlib import Path
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/youtube"]
SECRET_FILE = Path("client_secret.json")


def main():
    if not SECRET_FILE.exists():
        print("ERROR: 'client_secret.json' is folder mein nahi mila!")
        print("Google Cloud Console -> APIs & Services -> Credentials -> OAuth Desktop Client JSON download karein")
        print("aur us file ka naam 'client_secret.json' rakh kar is folder mein paste karein.")
        return

    flow = InstalledAppFlow.from_client_secrets_file(str(SECRET_FILE), SCOPES)
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")

    with open(SECRET_FILE, "r", encoding="utf-8") as f:
        raw = json.load(f)
    client_info = raw.get("installed") or raw.get("web") or {}

    print("\n" + "=" * 60)
    print("SUCCESS! Ye 3 values GitHub Repo -> Settings -> Secrets mein add karein:")
    print("=" * 60)
    print(f"YT_CLIENT_ID     = {client_info.get('client_id', '')}")
    print(f"YT_CLIENT_SECRET = {client_info.get('client_secret', '')}")
    print(f"YT_REFRESH_TOKEN = {creds.refresh_token}")
    print("=" * 60)


if __name__ == "__main__":
    main()
