#!/usr/bin/env python3
"""sessions: park Claude Code sessions on one Simple Sites page and reopen them with a click, from any browser.

  sessions.py setup [--hub NAME]      once, on the hub: publish the page and write the config
  sessions.py pause --title T --state S [--next N] [--keep]   run by /pause inside the session to park
  sessions.py watch                   the hub's standing loop: acts on Resume/Remove clicks from the page
  sessions.py resume <session-id>     open a herdr tab running claude --resume (or focus the one already open)
  sessions.py dismiss <session-id>    take a card off the page
  sessions.py render                  rebuild the page from its records

Cards are owner records on one Simple Sites page. The page's data is in collect mode: a Resume or Remove
click, from any browser or phone, posts a visitor record {op, session, nonce}; the watcher on the hub polls
for them, acts, and answers with an owner record {kind: ack, nonce, ok, msg} that the page shows. Visitor
records only ever choose an op and a session already on the page: nothing else in them is used. The hub's
herdr reaches the session's own machine through `herdr --machine <name>`, so each machine's name here must
match a herdr machine profile on the hub. Needs Python 3.9+ and no packages.

Config (~/.config/pause-sessions.json, written by setup; copy it to every machine that pauses):
  {"page_id": 12, "data_url": "https://.../data", "hub": "mini", "ssh": {"mini": "me@mini"}}
"ssh" is optional: it fills the card's Copy command (an ssh line to paste when the hub isn't listening).
A machine's name is $PAUSE_MACHINE, or else its short hostname in lower case.
"""
import argparse, datetime, glob, html, json, os, re, shutil, socket, subprocess, sys, time
import urllib.error, urllib.parse, urllib.request

CONFIG = os.path.expanduser("~/.config/pause-sessions.json")
STATE = os.path.expanduser("~/.local/state/pause-sessions-since")  # the watcher's read position
NONCE = re.compile(r"^[0-9a-f]{16}$")
LINK_FILE = os.path.expanduser("~/.config/simplesites/link")
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def config():
    try:
        return json.load(open(CONFIG))
    except OSError:
        raise RuntimeError("no %s: run `sessions.py setup` on the hub, then copy the file here" % CONFIG)


def page_id():
    return config()["page_id"]


def machine():
    """This computer's name: the hub's herdr machine profile for it."""
    return os.environ.get("PAUSE_MACHINE") or socket.gethostname().split(".")[0].lower()


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def api(cmd, body=None, **args):
    link = open(LINK_FILE).read().strip()
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(link + "?" + urllib.parse.urlencode(dict(cmd=cmd, **args)), data=data,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            answer = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError("Simple Sites HTTP %s: %s" % (e.code, e.read()[:300].decode(errors="replace")))
    if not answer.get("ok"):
        raise RuntimeError("Simple Sites refused: %s" % answer.get("error"))
    return answer


def herdr(target, *args):
    """Run herdr against the session's machine (local, or a saved machine profile on this hub) and parse JSON."""
    exe = shutil.which("herdr") or os.path.expanduser("~/.local/bin/herdr")
    pre = [] if target == machine() else ["--machine", target]
    out = subprocess.run([exe, *pre, *args], capture_output=True, text=True, timeout=120)
    if out.returncode:
        raise RuntimeError("herdr %s: %s" % (" ".join(args[:2]), (out.stderr or out.stdout).strip()[:300]))
    try:
        return json.loads(out.stdout)
    except ValueError:
        return {}


def cards():
    """Fold the page's records into {session: card}; the newest record about a session sets its status."""
    recs, since = [], 0
    while True:
        a = api("SITE_DATA", id=page_id(), since=since, limit=200)
        recs += a["records"]
        since = a["next"]
        if not a.get("more"):
            break
    out = {}
    for r in recs:
        d = r.get("data") or {}
        sid = str(d.get("session", ""))
        if r.get("by", "owner") != "owner" or not UUID.match(sid):
            continue
        if d.get("kind") == "pause":
            out[sid] = dict(d, status="paused")
        elif d.get("kind") in ("resumed", "dismissed") and sid in out:
            out[sid]["status"], out[sid]["status_at"] = d["kind"], d.get("at", "")
    return out


def when(iso):
    try:
        t = datetime.datetime.fromisoformat(iso).astimezone()
    except (TypeError, ValueError):
        return ""
    return t.strftime("%b %-d, %-I:%M %p").replace("AM", "am").replace("PM", "pm")


def card_html(c, resumed=False):
    e = lambda s: html.escape(str(s or ""), quote=True)
    sid, m, cwd = c["session"], c.get("machine", ""), c.get("cwd", "")
    where = "cd %s && claude --resume %s" % (cwd.replace(" ", "\\ "), sid)
    ssh = config().get("ssh", {})
    cmd = "ssh -t %s %s" % (ssh[m], json.dumps(where)) if m in ssh else where
    meta = " · ".join(x for x in [m, c.get("project", ""), c.get("branch", ""),
                                  ("resumed " + when(c.get("status_at"))) if resumed else ("paused " + when(c.get("at")))] if x)
    nxt = '<p class="next"><b>Next:</b> %s</p>' % e(c["next"]) if c.get("next") else ""
    return ('<article class="card"><h3>%s</h3><p class="meta">%s</p><p>%s</p>%s<div class="acts">'
            '<button type="button" class="btn" data-op="resume" data-sid="%s">%s</button>'
            '<button type="button" class="ghost" data-cmd="%s">Copy command</button>'
            '%s</div><p class="st" role="status" aria-live="polite"></p></article>') % (
        e(c.get("title")), e(meta), e(c.get("state")), nxt, sid, "Resume again" if resumed else "Resume",
        e(cmd), "" if resumed else '<button type="button" class="rm" data-op="dismiss" data-sid="%s">Remove</button>' % sid)


PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow"><title>Paused sessions</title>
<style>
:root{--ink:#1f2328;--muted:#59636e;--line:#d9dee3;--soft:#f4f6f8;--accent:#8b1e2d;--bg:#fff}
@media (prefers-color-scheme:dark){:root{--ink:#e6e8ea;--muted:#a3abb3;--line:#3a4047;--soft:#23272b;--accent:#e08a97;--bg:#191919}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
main{max-width:960px;margin:0 auto;padding:32px 20px 48px}
h1{font-size:30px;line-height:1.2;margin:0 0 6px}
h2{font-size:20px;margin:34px 0 10px;padding-top:16px;border-top:1px solid var(--line)}
h2 small{color:var(--muted);font-weight:400;font-size:15px}
.sub{color:var(--muted);margin:0 0 18px}
.card{border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin:0 0 12px}
.card h3{font-size:17px;margin:0 0 2px}
.card p{margin:6px 0}
.meta{color:var(--muted);font-size:13px}
.next{font-size:15px}
.acts{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-top:10px}
.btn{background:var(--accent);color:var(--bg);border:0;font:inherit;font-weight:600;border-radius:7px;padding:7px 18px;cursor:pointer}
button:disabled{opacity:.55;cursor:default}
.ghost{background:none;border:1px solid var(--line);color:var(--ink);border-radius:7px;padding:5px 12px;font:inherit;font-size:14px;cursor:pointer}
.rm{background:none;border:0;color:var(--muted);font:inherit;font-size:13px;text-decoration:underline;margin-left:auto;cursor:pointer}
.st{font-size:14px;font-weight:600;margin:8px 0 0}.st:empty{display:none}
#live{font-size:13px}#live.on{color:#1a7f37}@media (prefers-color-scheme:dark){#live.on{color:#3fb950}}
.empty{background:var(--soft);border-radius:8px;padding:16px}
details{border:1px solid var(--line);border-radius:8px;padding:8px 14px;margin:14px 0}
summary{cursor:pointer;font-weight:600}
code{background:var(--soft);border-radius:4px;padding:1px 5px;font-size:14px}
.note{color:var(--muted);font-size:13px;margin-top:36px;border-top:1px solid var(--line);padding-top:12px}
</style></head><body><main>
<h1>Paused sessions</h1>
<p class="sub">Claude Code sessions parked with <code>/pause</code> · updated %(updated)s · <span id="live"></span></p>
%(body)s
<details><summary>How this works</summary>
<p>Type <code>/pause</code> in a session. It writes a card here and its tab closes when the turn ends. Nothing is compacted: Resume reloads the whole conversation.</p>
<p><b>Resume</b> works from any browser, phone included. It sends the request to %(hub)s, which opens a new herdr tab on the session's own machine running <code>claude --resume</code>, in the workspace and under the tab name it had. If the session is already open, %(hub)s switches to that tab instead. The answer shows under the card within a few seconds.</p>
<p>The dot at the top says whether %(hub)s is listening. If it isn't, use <b>Copy command</b> and paste the command into a terminal. <b>Remove</b> takes a card off the list.</p>
</details>
<p class="note">This page is unlisted. Please don't forward the link beyond the people it names.</p>
</main>
<script>
var DATA=%(data)s,HUB=%(hubjs)s,live=document.getElementById("live"),wait=function(ms){return new Promise(function(f){setTimeout(f,ms)})};
fetch(DATA+"?last=1&nonce=0").then(function(r){return r.json()}).then(function(a){
 var age=a.owner_seen?(Date.now()-Date.parse(a.owner_seen))/1000:1e9;
 live.className=age<90?"on":"";live.textContent=age<90?"\u25CF "+HUB+" is listening":"\u25CB "+HUB+" hasn't checked in"+(a.owner_seen?" since "+new Date(a.owner_seen).toLocaleString():"")+": Resume won't work until it's back";
}).catch(function(){});
document.querySelectorAll("button[data-op]").forEach(function(b){b.addEventListener("click",async function(){
 var card=b.closest(".card"),st=card.querySelector(".st"),btns=card.querySelectorAll("button[data-op]");
 var nonce=Array.from(crypto.getRandomValues(new Uint8Array(8)),function(x){return x.toString(16).padStart(2,"0")}).join("");
 btns.forEach(function(x){x.disabled=true});st.textContent="Sending to "+HUB+"\u2026";
 try{
  var r=await fetch(DATA,{method:"POST",body:JSON.stringify({op:b.dataset.op,session:b.dataset.sid,nonce:nonce})});
  if(!r.ok)throw new Error("HTTP "+r.status);
  st.textContent="Waiting for "+HUB+"\u2026";
  for(var i=0;i<40;i++){
   await wait(1500);
   var a=await(await fetch(DATA+"?last=1&nonce="+nonce)).json(),rec=(a.records||[])[0];
   if(rec){st.textContent=(rec.data.ok?"\u2713 ":"\u2717 ")+rec.data.msg;if(rec.data.ok){setTimeout(function(){location.reload()},3000)}else{btns.forEach(function(x){x.disabled=false})}return}
  }
  st.textContent=HUB+" didn't answer in a minute. Is it on? Copy command still works.";
 }catch(e){st.textContent="Couldn't send: "+e.message}
 btns.forEach(function(x){x.disabled=false});
})});
document.querySelectorAll("button[data-cmd]").forEach(function(b){b.addEventListener("click",function(){
 var t=b.getAttribute("data-cmd"),done=function(){b.textContent="Copied";setTimeout(function(){b.textContent="Copy command"},1500)};
 if(navigator.clipboard){navigator.clipboard.writeText(t).then(done,function(){prompt("Copy this command",t)})}else{prompt("Copy this command",t)}
})});
</script>
</body></html>
"""


def render():
    cs = cards()
    paused = sorted((c for c in cs.values() if c["status"] == "paused"), key=lambda c: c.get("at", ""), reverse=True)
    resumed = sorted((c for c in cs.values() if c["status"] == "resumed"), key=lambda c: c.get("status_at", ""), reverse=True)[:20]
    groups = {}
    for c in paused:
        groups.setdefault(c.get("project") or "other", []).append(c)
    body = "".join('<h2>%s <small>%d</small></h2>%s' % (html.escape(p), len(g), "".join(card_html(c) for c in g))
                   for p, g in groups.items()) or '<p class="empty">Nothing parked right now.</p>'
    if resumed:
        body += '<details><summary>Recently resumed (%d)</summary>%s</details>' % (
            len(resumed), "".join(card_html(c, resumed=True) for c in resumed))
    cfg = config()
    hub = cfg.get("hub") or "the hub"
    page = PAGE % {"updated": html.escape(when(now())), "body": body, "hub": html.escape(hub),
                   "data": json.dumps(cfg["data_url"]), "hubjs": json.dumps(hub).replace("<", "\\u003c")}
    return api("PUBLISH", {"content": page, "format": "html", "data": "collect"}, id=page_id())["page"]["address"]


def setup(a):
    """Publish the page with its data in collect mode and write the config. Run once, on the hub."""
    if os.path.exists(CONFIG) and not a.force:
        raise RuntimeError("%s exists (page %s): pass --force to make a new page" % (CONFIG, page_id()))
    page = api("PUBLISH", {"content": "<!DOCTYPE html><title>Paused sessions</title>", "format": "html",
                           "name": "sessions", "data": "collect"})["page"]
    cfg = {"page_id": page["id"], "data_url": page["data_url"], "hub": a.hub or machine(), "ssh": {}}
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    with open(CONFIG, "w") as f:
        json.dump(cfg, f, indent=2)
    print("wrote %s; page %s at %s" % (CONFIG, page["id"], render()))


def first_cwd(sid):
    """The folder the session was started in: claude --resume <id> must run there to find the transcript."""
    for path in glob.glob(os.path.expanduser("~/.claude/projects/*/%s.jsonl" % sid)):
        with open(path, encoding="utf-8", errors="replace") as f:
            for _, line in zip(range(200), f):
                try:
                    cwd = json.loads(line).get("cwd")
                except ValueError:
                    continue
                if cwd:
                    return cwd
    return os.getcwd()


def git(cwd, *args):
    out = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True)
    return out.stdout.strip() if out.returncode == 0 else ""


def pause(a):
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if not UUID.match(sid):
        raise RuntimeError("CLAUDE_CODE_SESSION_ID is not set: run this from inside a Claude Code session")
    cwd = first_cwd(sid)
    common = git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    project = os.path.basename(os.path.dirname(common)) if common.endswith("/.git") else os.path.basename(cwd)
    rec = {"kind": "pause", "session": sid, "machine": machine(), "cwd": cwd, "project": project,
           "branch": git(cwd, "branch", "--show-current"), "title": a.title[:80], "state": a.state[:400],
           "next": (a.next or "")[:200], "at": now()}
    pane = os.environ.get("HERDR_PANE_ID", "")
    if os.environ.get("HERDR_ENV") == "1" and pane:
        try:
            rec["workspace"] = os.environ.get("HERDR_WORKSPACE_ID", "")
            rec["tab_label"] = herdr(machine(), "tab", "get", os.environ["HERDR_TAB_ID"])["result"]["tab"].get("label", "")
        except (RuntimeError, KeyError, subprocess.TimeoutExpired):
            pass
    api("SITE_DATA_ADD", {"data": rec}, id=page_id())
    print("parked %s on %s" % (sid, render()))
    if pane and not a.keep:  # close this pane once the agent finishes the turn (herdr shows it idle/done)
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "_close", pane], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print("this pane closes when the turn ends")


def close_when_idle(pane):
    """Close the pane once its agent has stayed idle for 5 s: a short idle between tool calls must not count."""
    exe = shutil.which("herdr") or os.path.expanduser("~/.local/bin/herdr")
    wait = lambda ms: subprocess.run([exe, "agent", "wait", pane, "--until", "idle", "--until", "done",
                                      "--timeout", str(ms)], capture_output=True).returncode == 0
    deadline = time.time() + 1800
    while time.time() < deadline:
        time.sleep(5)
        if not wait(900000):
            return
        time.sleep(5)
        if wait(500):
            subprocess.run([exe, "pane", "close", pane], capture_output=True)
            return


def resume(sid):
    c = cards().get(sid)
    if not c:
        raise RuntimeError("That session isn't on the page any more.")
    m = c["machine"]
    for ag in herdr(m, "agent", "list").get("result", {}).get("agents", []):
        if (ag.get("agent_session") or {}).get("value") == sid:  # already open: jump to it, never run it twice
            herdr(m, "tab", "focus", ag["tab_id"])
            return "Already open on %s: switched to its tab." % m
    spaces = [w["workspace_id"] for w in herdr(m, "workspace", "list")["result"]["workspaces"]]
    args = ["tab", "create", "--cwd", c["cwd"], "--label", (c.get("tab_label") or c.get("title", ""))[:40], "--focus"]
    if c.get("workspace") in spaces:
        args[2:2] = ["--workspace", c["workspace"]]
    pane = herdr(m, *args)["result"]["root_pane"]["pane_id"]
    # One try only: a retry after a slow start would type a second claude into the first one.
    done = "Opened in a new tab on %s." % m
    try:
        herdr(m, "agent", "start", "s-" + sid[:8], "--kind", "claude", "--pane", pane, "--timeout", "60000",
              "--", "--resume", sid)
    except RuntimeError as e:
        if "agent_not_ready" not in str(e):
            raise
        done = "Opened in a new tab on %s, but Claude is asking a question there (folder trust?): answer it in the tab." % m
    api("SITE_DATA_ADD", {"data": {"kind": "resumed", "session": sid, "at": now()}}, id=page_id())
    render()
    return done


def dismiss(sid):
    api("SITE_DATA_ADD", {"data": {"kind": "dismissed", "session": sid, "at": now()}}, id=page_id())
    render()
    return "Removed."


def log(msg):
    print("%s %s" % (datetime.datetime.now().strftime("%F %T"), msg), file=sys.stderr, flush=True)


def act(r):
    """One click from the page. Only op and a session id already on the page are taken from the record."""
    d = r.get("data") or {}
    op, sid, nonce = d.get("op"), str(d.get("session", "")), str(d.get("nonce", ""))
    if op not in ("resume", "dismiss") or not UUID.match(sid) or not NONCE.match(nonce):
        return
    at = datetime.datetime.fromisoformat(str(r.get("at", "")).replace("Z", "+00:00"))
    if (datetime.datetime.now(datetime.timezone.utc) - at).total_seconds() > 120:
        return log("skipped stale %s %s from %s" % (op, sid, r.get("at")))  # the hub was down: don't act late
    try:
        msg, ok = (resume(sid) if op == "resume" else dismiss(sid)), True
    except Exception as e:  # tell the page what went wrong instead of leaving it waiting
        msg, ok = str(e)[:200], False
    log("%s %s: %s" % (op, sid, msg))
    api("SITE_DATA_ADD", {"data": {"kind": "ack", "nonce": nonce, "ok": ok, "msg": msg}}, id=page_id())


def watch():
    try:
        since = int(open(STATE).read())
    except (OSError, ValueError):  # first run: start after what's already there
        since, more = 0, True
        while more:
            a = api("SITE_DATA", id=page_id(), since=since, limit=200)
            since, more = a["next"], a.get("more")
    log("watching page %s from record %s" % (page_id(), since))
    while True:
        try:
            a = api("SITE_DATA", id=page_id(), since=since, limit=200)
            for r in a["records"]:
                if r.get("by") == "visitor":
                    try:
                        act(r)
                    except Exception as e:  # one bad record must not stall the ones after it
                        log("record %s: %s" % (r.get("id"), e))
            if a["next"] != since:
                since = a["next"]
                os.makedirs(os.path.dirname(STATE), exist_ok=True)
                with open(STATE, "w") as f:
                    f.write(str(since))
            time.sleep(0 if a.get("more") else 3)
        except Exception as e:  # network blips, Simple Sites restarts, 429s: keep serving
            log("watch: %s" % e)
            time.sleep(30)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="op", required=True)
    p = sub.add_parser("pause")
    p.add_argument("--title", required=True)
    p.add_argument("--state", required=True)
    p.add_argument("--next", default="")
    p.add_argument("--keep", action="store_true", help="leave the pane open")
    for op in ("resume", "dismiss", "_close"):
        sub.add_parser(op).add_argument("target")
    p = sub.add_parser("setup")
    p.add_argument("--hub", help="the name the page shows for the watcher's machine (default: this one)")
    p.add_argument("--force", action="store_true", help="make a new page even if the config exists")
    sub.add_parser("render")
    sub.add_parser("watch")
    a = ap.parse_args()
    if a.op in ("resume", "dismiss") and not UUID.match(a.target):
        sys.exit("not a session id: %r" % a.target)
    try:
        if a.op == "pause":
            pause(a)
        elif a.op in ("resume", "dismiss"):
            print((resume if a.op == "resume" else dismiss)(a.target))
        elif a.op == "_close":
            close_when_idle(a.target)
        elif a.op == "setup":
            setup(a)
        elif a.op == "watch":
            watch()
        else:
            print(render())
    except RuntimeError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
