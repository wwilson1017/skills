---
name: morning-meeting
description: Set up a daily Lean morning meeting on Simple Sites (GTD suite) - an imported deck becomes a template, each host gets a Builder page that publishes that day's deck, and Next Up tracks whose turn it is. Use when someone wants a morning meeting, daily huddle or stand-up deck that different people build each day.
---

# Morning meeting (slice 1)

The meeting is a set of Simple Sites pages, no app. This version covers setup: title, picture, YouTube and board slides, one Builder per host, and Next Up. The today record's slides and chat building come later.

| Page | Data | Who gets the link | Holds |
|---|---|---|---|
| Setup | off | the owner only, never linked from any page | the Store's owner key, every Builder link |
| Store | owner (visitor POSTs refused) | Builders (read) | owner records: the template, Next Up edit ops, the today record |
| Events | shared | Builders, and every published deck | `presented` events only |
| Builder (one per host) | collect | that host | its own `finish_url`; nothing secret |
| Meeting (the template) | off | nobody: only filled copies are seen | the deck engine, `render.js`, the Events URL |

Kit files are in `kit/`. `tools/setup.py` creates the pages and fills them in.

## Setup

1. **Account.** Check that Sites and Projects are on. Ask the person to turn on **Settings → Page addresses → Own address for each page** in Simple Sites (an AI can't). Folder sites and own addresses also need the server's content domain and file store.
2. **Import the old deck.** Unzip the PPTX and run deck's importer, then move the pictures out onto an assets folder site:
   ```sh
   python3 ../deck/tools/pptx2slides.py unzipped/ 1 12 import/slides.html
   python3 ../deck/tools/fillable.py extract import/slides.html import/out
   python3 ../deck/tools/fillable.py publish import/out meeting-assets
   ```
   `import/out/template.html` now points at absolute picture URLs, with no image bytes inside. Take each picture slide's `src` from it.
3. **Draft the template** with the person, as `meeting.json`:
   ```json
   {"title": "Morning meeting", "schedule": [1,2,3,4,5], "hosts": ["Ana", "Ben"], "from": "2026-12-01",
    "slides": [{"type": "text", "title": "Good morning", "text": "Safety first\nThree things today"},
               {"type": "picture", "src": "https://meeting-assets-….pages…/abc.png", "alt": "Shop floor"},
               {"type": "video", "youtube": "https://www.youtube.com/watch?v=…"},
               {"type": "text", "title": "Thank you", "nextup": true}]}
   ```
   The last slide is the closing slide. `nextup: true` fills it with who is next.
4. **Create, then populate:** `python3 tools/setup.py <agent-link-file> meeting.json state.json`. It:
   - publishes Store, Events, Meeting, Setup and one Builder per host with placeholder content, to learn their ids and URLs;
   - mints the Store's owner key (`SITE_OWNER_KEY`) and links each Builder to Meeting (`SITE_TEMPLATE`);
   - publishes Meeting with `render.js` inlined and **only** the Events data URL;
   - publishes each Builder with the Store and Events data URLs, its own absolute `finish_url` (a relative path on an own address goes to the content host, which refuses POSTs), the host's name, and a copy of the deck for Preview that has no Events URL;
   - publishes Setup with the Store URL, the owner key and every Builder link;
   - writes the template and the first Next Up op (`roster`) as Store owner records.

   `state.json` holds the owner key and is written mode 600. Give the owner the Setup link and each host their Builder link. Never put the Setup link on another page.
5. **Today record** (optional): write `{"kind": "today", …}` to the Store with `site_data_add`. Builders show its age.

## Board slides (Safety, OFI, Henkaten)

A slide `{"type": "board", "title": "Safety", "board": "safety"}` shows a Projects board live: its open cards with their owner, a **+ Add** form (title, optional owner) and a **Done** button per card. It talks to the board through a **board link** (`BOARD_LINK` / `board_link`, main agent link only), a public address that reaches that one board and nothing else. Anyone holding the deck can add and close cards; that is the room workflow.

- `setup.py` gets or creates only the boards the slides use (Safety, OFI, Henkaten), by name: a second meeting reuses them, and `"boards"` in `meeting.json` renames them. It gets each board's link, minting one if it has none. If a project of that name is archived, setup stops and says so: restore it in Projects or rename it. The links go into Meeting and the Builders' Preview copy. They are in `state.json` as `boards`.
- An owner is the card's first notes line, `Owner: <name>`; no other notes leave the board.
- In Builder Preview the slide only reads: + Add and Done are disabled.
- Turn a link off (or make a new one) from the board's ••• menu → **Share link**, or `BOARD_LINK` with `off` / `rotate`. Published decks then show "Link turned off". `setup.py … --boards` republishes Meeting and the Builders with the current links (minting one where a link is off); re-Finish today's deck to give it the new link.

## How it works

- **Builder:** one step per template slide. Preview renders the real deck in a sandboxed frame and makes no writes. Videos show as a thumbnail and a link. The size meter measures the exact request body against 300,000 bytes. Finish posts to `finish_url` and shows the new address or the server's error. The same date again updates the same page.
- **Meeting:** on the closing slide, on or after the record's date, it posts `{kind: "presented", date, host}` to Events once per browser. The flag is set only after the POST succeeds.
- **Next Up** (`kit/nextup.js`) is replayed from zero on every load: the Store's owner ops in id order, plus the presented events. The first valid event per date wins, and records with the wrong `by` are ignored. Setup sends each change as its own op, so two tabs can't lose an edit.

## Revoking a host

`python3 tools/setup.py <agent-link-file> meeting.json state.json --revoke <host>` unpublishes that host's Builder and **moves the Store**. It publishes a fresh Store, copies the owner records over with owner-key writes (the latest template, every Next Up op in order, the latest today record), adds a `remove` op for the host, mints a new key, and republishes Setup and the other Builders with the new Store URL. Then it unpublishes the old Store, so the host's saved copy of the Store URL stops answering. Hand the owner the same Setup link; the other hosts keep their Builder links.

## Clearing presented history

Clearing the Events page's data (`clear_data`) resets Next Up, but a browser that already presented a date keeps its once-per-date flag, so it won't send that date's event again. That is accepted: clearing history means starting over. To count such a date, mark it presented in Setup.

## After a restore

A restore turns every grant off: Builders stop publishing and the old owner key is dead. Confirm the current hosts with the owner in chat, never from the restored Setup page, then put them in `meeting.json` and run `python3 tools/setup.py <agent-link-file> meeting.json state.json --repair`. A restore can delete pages made after the snapshot and bring retired ones back published, so `--repair` trusts no page id: it copies the newest Store that still exists (from the `retired` list in `state.json`) to a fresh Store under a new key, unpublishes every current and retired Store and Builder, publishes fresh Builders, and republishes Setup and Meeting. `state.json` is rewritten after each step; if a run stops part-way, run it again.
