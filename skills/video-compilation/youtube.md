# YouTube: setup, exit codes and lessons

Uploading through the YouTube Data API (`tools/adapters/yt_api.py`) is the path to use. The browser path (`tools/adapters/yt_studio.mjs`) is the fallback. Each lesson here can cost you a video.

`$SK` is this skill's folder and `$CFG` the config folder (`~/.config/video-compilation`).

## Set up the API

The channel's owner does steps 1–3 and 6 in a browser. Walk them through one step at a time.

1. In the [Google Cloud console](https://console.cloud.google.com/), make a project (or pick one) and enable **YouTube Data API v3**.
2. Set up the OAuth consent screen. Choose **Internal** if the channel belongs to an account in your Google Workspace. Otherwise choose **External** and then press **Publish app**, so the status reads **In production**. Do not leave it in Testing (lesson 1).
3. Create credentials → **OAuth client ID** → application type **Desktop app**. Download the JSON, save it as `$CFG/youtube-client.json` and `chmod 600` it.
4. `pip install google-api-python-client google-auth-oauthlib` (in a virtualenv is fine), and put that Python's path in `config.json` as `python`. Use it wherever `python3` runs `yt_api.py` below.
5. Pin the destination in `config.json` → `publish`:
   - `channel_id`: starts with `UC`. It is under YouTube → Settings → Advanced settings, and in the Studio address: `studio.youtube.com/channel/<CHANNEL_ID>`.
   - `playlist_id` (optional): the part after `list=` in the playlist's address. `playlist_name` is its exact name; only the browser fallback needs it.
   - `privacy`: `unlisted` unless the owner chooses otherwise.
6. `python3 "$SK/tools/adapters/yt_api.py" auth`. A browser opens. The owner picks the account **and the channel** (an account with brand channels lists several). An app that Google hasn't verified shows a warning page first: *Advanced* → *Go to …* is expected for your own app. It ends by printing `CHANNEL <name>`, or `FAIL` if the consent was for a different channel.
   - No browser on the machine that runs the loop? Run `auth` on a laptop with the same `youtube-client.json` and `config.json`, then copy `youtube-token.json` across and `chmod 600` it.
7. `python3 "$SK/tools/adapters/yt_api.py" check` from then on prints the channel, or exits 3.

## The lessons

1. **A Testing-mode app's refresh tokens expire after 7 days.** Everything works for a week, then every upload fails. Put the OAuth app *In production* (or *Internal* for Workspace) before the first `auth`. If it was in Testing when the token was made, publish the app and run `auth` again.
2. **An unaudited API project can have every upload forced to Private.** Google locks uploads from projects that haven't passed its YouTube API Services audit, whatever privacy the request asks for. `yt_api.py` compares the privacy YouTube reports with the one it asked for; on a mismatch it deletes that upload, prints `LOCKED_PRIVATE` and exits 6, so nothing sits on the channel half-published. Then: use the browser fallback, ask Google for the audit (search for "YouTube API Services audit and quota extension form"), or decide Private is fine and set `publish.privacy` to `private`.
3. **Pin the channel and playlist IDs, and refuse a token for the wrong channel.** The consent screen lets the owner pick any channel they manage, and a wrong click sends videos to the wrong place. `auth`, `check` and `upload` all compare the token's channel with `publish.channel_id` and exit 3 on a mismatch, before anything uploads.
4. **Write the token file atomically.** The library rewrites the token on refresh. A crash mid-write leaves an empty file and a dead loop, so the tools write a temp file and rename it, mode 600.
5. **Check the token every morning.** The `check` slot runs `yt_api.py check` hours before the build, so a dead token becomes a note to a human with time to fix it, not a missing video.
6. **Browser upload sessions get signed out.** Google drops a signed-in automation browser without warning: after a password change, a security review, or nothing visible at all. That is why the API path exists and why the browser is only the fallback.

Also: a password change, or removing the app under the Google account's third-party access, kills the token. Re-run `auth`. A few uploads a day fit inside a new project's default API quota; a burst of `redo`s can run out, and the error says `quotaExceeded`.

## Exit codes

| Exit | Meaning | What the loop does |
|---|---|---|
| 0 | Uploaded; `URL` printed | Carry on. |
| 1 | Anything else: an API error, or in the browser YouTube flagged the video or its checks timed out | Read the message. After a browser upload, look for a stranded Draft and finish it with `resume`; don't upload again. |
| 2 | Bad arguments, missing config or missing Playwright | Fix it and re-run. |
| 3 | No token, dead token, or a token for the wrong channel | Run `publish.fallback` with the same arguments if one is set. Tell the owner to re-run `auth`. If the fallback also exits 3, tell the owner, keep the rendered file, and try again next tick. |
| 4 | `delete` refused: the id isn't in `uploads.json` | Leave the video alone. |
| 5 | Uploaded, but not added to the playlist | The video is up: share it as normal and tell the owner to add it to the playlist. Don't upload again. |
| 6 | YouTube forced it to Private; that copy is already deleted | Run `publish.fallback`. Without one, tell the owner (lesson 2). |

## The upload Chrome (fallback)

A real Chrome with its own profile folder and a local debug port, signed in to YouTube once by the channel's owner. `yt_studio.mjs` attaches to it and drives YouTube Studio.

Start it (pick any empty folder and port; put the port in `publish.cdp_port`):

```
# macOS
open -na "Google Chrome" --args --user-data-dir="$HOME/.upload-chrome" --remote-debugging-port=9222 --no-first-run https://studio.youtube.com
# Linux
google-chrome --user-data-dir="$HOME/.upload-chrome" --remote-debugging-port=9222 --no-first-run https://studio.youtube.com &
```

Then the owner signs in in that window, once. `node "$SK/tools/adapters/yt_studio.mjs" check` exits 3 when it is signed out, on the wrong channel, or not running. It needs `npm install --prefix "$SK/tools" playwright-core`.

- **Don't launch that Chrome through Playwright.** Playwright's launcher swaps in a mock keychain, so the saved sign-in is lost. Start Chrome yourself and attach over the debug port (CDP).
- **The debug port controls a signed-in browser.** Keep it on this machine (Chrome binds it to localhost by default) and never forward it.
- Over CDP, files above 50 MB need `isLocal: true`.
- Saving as Unlisted or Public before YouTube's checks finish opens a "still checking your content" prompt, and leaving the page then strands the video as a Draft. The script waits for "Checks complete"; `yt_studio.mjs resume --title "…"` finishes a stranded one.
- A playlist checkbox toggles, so the script reads the current state before clicking.
- Deleting by hand in Studio: after ticking the confirm box, wait about a second, or the delete click is ignored.
- Each browser upload's id is added to `uploads.json`, so `yt_api.py delete <id>` can remove it once the API token works.
