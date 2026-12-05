"""Share adapter: an incoming webhook (Slack, Discord, Mattermost, Google Chat). The message appears as the webhook's bot, never as a person. The contract every share
adapter meets is in adapters.md; this is the worked one.

usage:  python3 webhook.py post <video-url> "<message>" [--send]   # the audience; once per video
        python3 webhook.py notify "<message>"                     # the owner: alerts and build notes

Without --send, `post` only prints. A video already posted is skipped (shared.log in the
config folder). The URLs are secrets (anyone holding one can post): SHARE_WEBHOOK_URL and
NOTIFY_WEBHOOK_URL, from the environment or secrets.json, never printed. config.json's
share.field is the JSON field the service reads: "text" (the default) or "content" for Discord.
"""

import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import HOME, config, secret  # noqa: E402

LOG = os.path.join(HOME, "shared.log")


def send(url: str, text: str) -> None:
    field = (config().get("share") or {}).get("field") or "text"
    req = urllib.request.Request(url, json.dumps({field: text}).encode(), {"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=30).close()
    except urllib.error.HTTPError as e:  # the status only: the URL is the secret
        sys.exit(f"FAIL webhook answered {e.code}")
    except urllib.error.URLError as e:
        sys.exit(f"FAIL webhook unreachable: {e.reason}")


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--send"]
    if args[:1] == ["notify"] and len(args) == 2:
        send(secret("NOTIFY_WEBHOOK_URL"), args[1])
        print("NOTIFIED")
        return
    if args[:1] != ["post"] or len(args) != 3:
        sys.exit(__doc__)
    url, text = args[1], args[2]
    if url not in text:
        sys.exit("the message must contain the video URL")
    if os.path.exists(LOG) and url in open(LOG).read().split():
        print("ALREADY_POSTED; not posting again")
        return
    if "--send" not in sys.argv:
        print("DRY RUN, would post:\n" + text)
        return
    send(secret("SHARE_WEBHOOK_URL"), text)
    with open(LOG, "a") as f:
        f.write(url + "\n")
    print("POSTED")


if __name__ == "__main__":
    main()
