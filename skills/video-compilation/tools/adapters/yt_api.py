"""Publish adapter: the YouTube Data API, so there is no browser session to lose. The contract
every publish adapter meets is in adapters.md; this is the worked one.

    python3 yt_api.py auth               # once, by the channel's owner: consent as the channel
    python3 yt_api.py check              # token alive, right channel? prints CHANNEL <title>
    python3 yt_api.py upload <mp4> --title "..." --description "..."
    python3 yt_api.py delete <video-id>  # only a video this tool uploaded

Exit codes: 0 ok · 3 no or dead token, or a token for the wrong channel (the owner re-runs
`auth`) · 4 delete refused, not our upload · 5 uploaded but not in the playlist · 6 YouTube forced the upload to Private (the API
project has not passed Google's audit): that copy is deleted again, so fall back (youtube.md).

The channel and playlist are pinned in config.json ("publish": {"channel_id", "playlist_id",
"privacy"}). Beside it, mode 600 and never in a repo: youtube-client.json (the OAuth Desktop
client you download), youtube-token.json (written by `auth`) and uploads.json (what `delete`
may touch). Needs: pip install google-api-python-client google-auth-oauthlib
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

from common import HOME, config, write_private  # noqa: E402

CLIENT = os.path.join(HOME, "youtube-client.json")
TOKEN = os.path.join(HOME, "youtube-token.json")
UPLOADS = os.path.join(HOME, "uploads.json")
SCOPES = ["https://www.googleapis.com/auth/youtube"]  # upload + playlist edit + delete


def pinned() -> dict:
    p = config().get("publish") or {}
    if not str(p.get("channel_id") or "").startswith("UC"):
        sys.exit("config.json publish.channel_id is not set: pin the channel before anything uploads")
    return p


def creds():
    """The saved token, refreshed; None when it is missing or Google has revoked it."""
    if not os.path.exists(TOKEN):
        return None
    try:
        c = Credentials.from_authorized_user_file(TOKEN, SCOPES)
    except (ValueError, OSError):  # corrupt or unreadable token file: same as no token
        return None
    if not c.valid:
        try:
            c.refresh(Request())
        except RefreshError:
            return None
        write_private(TOKEN, c.to_json())
    return c


def auth() -> int:
    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_secrets_file(CLIENT, SCOPES)
    write_private(TOKEN, flow.run_local_server(port=0, prompt="consent", access_type="offline").to_json())
    return check()


def service():
    c = creds()
    if c is None:
        print("FAIL no working YouTube API token: the channel's owner runs `yt_api.py auth`")
        sys.exit(3)
    return build("youtube", "v3", credentials=c, cache_discovery=False)


def wrong_channel(yt) -> bool:
    """True (and says so) unless the token is for the pinned channel; `auth` can pick another one."""
    want = pinned()["channel_id"]
    items = yt.channels().list(part="snippet", mine=True).execute().get("items", [])
    if not items or items[0]["id"] != want:
        got = items[0]["snippet"]["title"] if items else "no channel"
        print(f"FAIL token is for {got}, not {want}: re-run `yt_api.py auth` and pick the pinned channel")
        return True
    print("CHANNEL", items[0]["snippet"]["title"])
    return False


def check() -> int:
    return 3 if wrong_channel(service()) else 0


def uploads() -> list:
    if not os.path.exists(UPLOADS):
        return []
    with open(UPLOADS) as f:
        return json.load(f)


def upload(mp4: str, title: str, description: str) -> int:
    p, yt = pinned(), service()
    if wrong_channel(yt):
        return 3
    want = p.get("privacy") or "unlisted"
    body = {
        "snippet": {"title": title, "description": description, "categoryId": str(p.get("category_id") or 22)},
        "status": {"privacyStatus": want, "selfDeclaredMadeForKids": False},
    }
    req = yt.videos().insert(part="snippet,status", body=body, notifySubscribers=False,
                             media_body=MediaFileUpload(mp4, chunksize=16 * 1024 * 1024, resumable=True))
    resp = None
    while resp is None:
        status, resp = req.next_chunk()
        if status:
            print(f"PROGRESS {int(status.progress() * 100)}%", flush=True)
    vid = resp["id"]
    if resp["status"]["privacyStatus"] != want:
        # An unaudited API project's uploads are locked to Private. Undo ours; the fallback takes over.
        yt.videos().delete(id=vid).execute()
        print(f"LOCKED_PRIVATE {vid} deleted: the API project needs Google's audit; see youtube.md")
        return 6
    write_private(UPLOADS, json.dumps(uploads() + [vid]))
    print("URL", f"https://youtu.be/{vid}")
    if not p.get("playlist_id"):
        print("IN_PLAYLIST none")
        return 0
    try:
        yt.playlistItems().insert(part="snippet", body={"snippet": {
            "playlistId": p["playlist_id"], "resourceId": {"kind": "youtube#video", "videoId": vid}}}).execute()
    except Exception as e:  # API, quota or network: the video is up either way, so exit 5
        print("IN_PLAYLIST false", e)
        return 5
    print("IN_PLAYLIST true")
    return 0


def delete(vid: str) -> int:
    mine = uploads()
    if vid not in mine:  # never someone else's video, whatever the caller was told
        print(f"REFUSED {vid} is not in {UPLOADS}: this tool deletes only what it uploaded")
        return 4
    service().videos().delete(id=vid).execute()
    write_private(UPLOADS, json.dumps([v for v in mine if v != vid]))
    print("DELETED", vid)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("auth")
    sub.add_parser("check")
    up = sub.add_parser("upload")
    up.add_argument("mp4")
    up.add_argument("--title", required=True)
    up.add_argument("--description", default="")
    de = sub.add_parser("delete")
    de.add_argument("video_id")
    a = ap.parse_args()
    try:
        if a.cmd == "auth":
            return auth()
        if a.cmd == "check":
            return check()
        if a.cmd == "upload":
            return upload(a.mp4, a.title, a.description)
        return delete(a.video_id)
    except (HttpError, RefreshError) as e:
        # Google revoked the token before its recorded expiry: a 401, or the transport's
        # refresh-and-retry of that 401 failing.
        if isinstance(e, RefreshError) or e.resp.status == 401:
            print("FAIL YouTube API token rejected: the channel's owner re-runs `yt_api.py auth`")
            return 3
        raise


if __name__ == "__main__":
    sys.exit(main())
