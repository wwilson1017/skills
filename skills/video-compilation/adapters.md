# Adapters

Three steps touch the outside world: getting the posts, uploading the video, and sharing the link. Each is one small command-line program with a fixed contract, so the loop never changes when the chat app or the video host does. An adapter can be in any language. The shipped folder and webhook ones are plain standard-library Python.

The loop looks for the file named in `config.json` in `$CFG/adapters/` first, then in this skill's `tools/adapters/`, and runs it with `PYTHONPATH="$SK/tools"`. So an adapter the setup interview writes goes in `$CFG/adapters/` (a skill update never overwrites it) and can still use the shared helpers:

```python
from common import HOME, config, secret, write_private
```

`config()` is `config.json`. `secret("NAME")` reads the environment, then `secrets.json` (mode 600), and exits with a clear message when the secret is missing. Never print what it returns, and never put it in an error message.

## Source: `pull`

```
<adapter> pull <dir> [--after <post-id>] [--since <ISO time>]
```

- Writes `<dir>/posts.json`: a list, **oldest first**, of `{"id", "time", "name", "comment", "path"}`.
  - `id`: the post's stable id in the source. The loop stores the newest one used as the cursor.
  - `time`: ISO 8601 with an offset.
  - `name`: the poster's full name (the name they go by, plus last name). When the source can't supply one, exit non-zero and list the posts; never fill in a handle or a guess.
  - `comment`: the text posted with the media, or `""`.
  - `path`: the absolute path of the downloaded file in `<dir>/raw/`, named `<MMDD_HHMM>_<first name>.<ext>` so files sort in posting order.
- One entry per media file. A post with three photos is three entries with the same `name` and `comment`.
- `--since`: drop posts at or before that time, so the cursor's own time never brings the cursor post back.
- `--after`: drop that post and everything older. If the id can no longer be found, exit non-zero and say so (the loop retries with `--since`), because quietly returning everything would reuse posts already shown.
- Leave out posts with no video or photo, and posts by bots.
- Download to `<name>.part` and rename, so a broken download never looks like a clip. Skip files already there with the right size.
- Read-only: never post, react, mark as read or delete in the source.

Worked example: [tools/adapters/folder.py](tools/adapters/folder.py), a folder people drop files into.

## Publish: `upload`, `check`, `delete`

```
<adapter> check
<adapter> upload <mp4> --title "..." --description "..."
<adapter> delete <id>
```

- `upload` prints `URL <link people can open>` and exits 0.
- `check` exits 0 when an upload would work right now, and 3 when the sign-in is dead or is for the wrong account. Exit 3 everywhere means "a person has to sign in again".
- `delete` removes only what this adapter uploaded (keep a list, as `uploads.json` does) and refuses anything else.
- Pin the destination (account, channel, folder) in `config.json` and refuse to upload anywhere else.

Worked example: [tools/adapters/yt_api.py](tools/adapters/yt_api.py). Its other exit codes (5 and 6) are YouTube's own cases; see [youtube.md](youtube.md).

## Share: `post`, `notify`

```
<adapter> post <video-url> "<message>" [--send]
<adapter> notify "<message>"
```

- `post` is for the audience. Without `--send` it only prints what it would post. It refuses a message that doesn't contain the URL, and it skips a URL it has already posted (print `ALREADY_POSTED`), so a retried tick never posts twice.
- `notify` is for the owner only: build notes and alerts.
- Both post as a bot or webhook identity, never as a person.
- On failure, print the status and exit non-zero. Never print the webhook URL or token.

Worked example: [tools/adapters/webhook.py](tools/adapters/webhook.py), an incoming webhook.
