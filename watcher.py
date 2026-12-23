#!/usr/bin/env python3
"""ICAI ITT/OC seat watcher.

Reads the public Launch Batch Details page (Region -> POU/city -> Course),
and sends a phone notification (ntfy.sh) when a batch appears/disappears or
any seat-related number changes, even by one.

Commands:
  setup     save a preference (region, city, course)
  check     run one check for all saved preferences (what the schedule runs)
  discover  print the page structure + save raw HTML to ./debug (for fixing)
  test      send a test notification
Standard library only.
"""
import argparse, http.cookiejar, json, os, re, sys
import urllib.error, urllib.parse, urllib.request
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).parent
PREFS = HERE / "prefs.json"
STATE = HERE / "state.json"
DEBUG = HERE / "debug"
URL = os.environ.get("BATCH_URL", "https://www.icaionlineregistration.org/launchbatchdetail.aspx")
PORTAL = "https://www.icaionlineregistration.org/Admin_Module/login.aspx"
FAIL_ALERT_AFTER = 6
SEAT_RE = re.compile(r"seat|vacan|availab|capacity|filled|registered|waiting|remaining", re.I)
TABLE_KW = re.compile(r"batch|seat|date|course|pou|faculty|venue|fee|time", re.I)
SEARCH_BTN = re.compile(r"search|submit|show|view|go|get|find", re.I)
_save_pages = False
_page_no = 0


class ScrapeError(Exception):
    pass


# ---------- HTML parsing ----------
class Page(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.html = html
        self.fields, self.buttons, self.selects, self.tables = {}, [], {}, []
        self._tstack, self._row, self._cell = [], None, None
        self._sel, self._opt = None, None
        self.feed(html)

    def handle_starttag(self, tag, a):
        a = dict(a)
        if tag == "input":
            t, n = (a.get("type") or "text").lower(), a.get("name")
            if not n:
                return
            if t in ("submit", "button", "image"):
                self.buttons.append((n, a.get("value") or ""))
            elif t in ("checkbox", "radio"):
                if "checked" in a:
                    self.fields[n] = a.get("value", "on")
            else:
                self.fields[n] = a.get("value") or ""
        elif tag == "select":
            self._sel = a.get("name")
            if self._sel:
                self.selects[self._sel] = {"options": [], "selected": None}
        elif tag == "option" and self._sel:
            self._opt = [a.get("value"), "", "selected" in a]
        elif tag == "table":
            self._tstack.append([])
        elif tag == "tr" and self._tstack:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_data(self, d):
        if self._opt is not None:
            self._opt[1] += d
        if self._cell is not None:
            self._cell.append(d)

    def handle_endtag(self, tag):
        if tag == "option" and self._opt is not None:
            v, t, sel = self._opt
            t = " ".join(t.split())
            v = t if v is None else v
            self.selects[self._sel]["options"].append((v, t))
            if sel:
                self.selects[self._sel]["selected"] = v
            self._opt = None
        elif tag == "select":
            self._sel = None
        elif tag in ("td", "th") and self._cell is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._tstack:
                self._tstack[-1].append(self._row)
            self._row = None
        elif tag == "table" and self._tstack:
            self.tables.append(self._tstack.pop())

    def form_values(self):
        f = dict(self.fields)
        for n, sel in self.selects.items():
            if sel["options"]:
                f[n] = sel["selected"] if sel["selected"] is not None else sel["options"][0][0]
        return f


class Session:
    def __init__(self):
        jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        self.op.addheaders = [("User-Agent", "Mozilla/5.0 (batch-notifier)")]

    def _wrap(self, resp):
        global _page_no
        html = resp.read().decode("utf-8", "replace")
        if _save_pages:
            DEBUG.mkdir(exist_ok=True)
            _page_no += 1
            (DEBUG / f"page{_page_no:02d}.html").write_text(html, encoding="utf-8")
        return Page(html)

    def get(self, url):
        return self._wrap(self.op.open(url, timeout=30))

    def post(self, url, fields):
        return self._wrap(self.op.open(url, urllib.parse.urlencode(fields).encode(), timeout=30))


# ---------- scraping ----------
def norm(t):
    return " ".join(t.lower().split())


def choose(page, key, position, wanted, many=False):
    names = list(page.selects)
    name = next((n for n in names if key in n.lower()), None)
    if name is None and position < len(names):
        name = names[position]
    if name is None:
        raise ScrapeError(f"no '{key}' dropdown found on the page")
    w = norm(wanted)
    cand = [(v, t) for v, t in page.selects[name]["options"] if t and norm(t) != "select"]
    hits = [o for o in cand if w in norm(o[1])] if many else (
        [o for o in cand if norm(o[1]) == w] or [o for o in cand if w in norm(o[1])])
    if not hits:
        raise ScrapeError(f"'{wanted}' not in {key} options: {[t for _, t in cand][:15]}")
    return name, hits


def apply(sess, page, name, value):
    f = page.form_values()
    f[name] = value
    f["__EVENTTARGET"], f["__EVENTARGUMENT"] = name, ""
    return sess.post(URL, f)


def best_table(page):
    cands = [t for t in page.tables if t and sum(1 for c in t[0] if TABLE_KW.search(c)) >= 2]
    if not cands:
        return None
    t = max(cands, key=len)
    return t[0], t[1:]


def start(region):
    s = Session()
    p = s.get(URL)
    n, m = choose(p, "region", 0, region)
    return s, apply(s, p, n, m[0][0])


def results_for(sess, page, course):
    n, c = choose(page, "course", 2, course)
    q = apply(sess, page, n, c[0][0])
    if best_table(q) is None:
        btn = next(((bn, bv) for bn, bv in q.buttons if SEARCH_BTN.search(bn + " " + bv)), None)
        if btn:
            f = q.form_values()
            f[btn[0]] = btn[1]
            q = sess.post(URL, f)
    bt = best_table(q)
    if bt is None:
        if re.search(r"no\s+(records?|batch|data)", q.html, re.I):
            return [], []
        raise ScrapeError("results table not recognised (page layout may differ; run discover)")
    return bt


def scrape(region, city, course):
    """-> list of (pou_text, header, rows)"""
    out = []
    s, p = start(region)
    _, pous = choose(p, "pou", 1, city, many=True)
    for i, (val, text) in enumerate(pous):
        if i > 0:
            s, p = start(region)
        pname, _ = choose(p, "pou", 1, city, many=True)
        q = apply(s, p, pname, val)
        hdr, rows = results_for(s, q, course)
        out.append((text, hdr, rows))
    return out


def snapshot(results):
    snap = {}
    for pou, hdr, rows in results:
        bcol = next((i for i, h in enumerate(hdr)
                     if re.search("batch", h, re.I) and not re.search(r"date|time|seat|size|capacity", h, re.I)), 0)
        scols = [i for i, h in enumerate(hdr) if SEAT_RE.search(h)]
        for row in rows:
            if len(row) < 2:  # pager/footer rows
                continue
            base = f"{pou} | {row[bcol] if bcol < len(row) else row[0]}"
            key, n = base, 2
            while key in snap:
                key, n = f"{base} #{n}", n + 1
            snap[key] = {"row": row, "seats": {hdr[i]: row[i] for i in scols if i < len(row)}}
    return snap


def info(row):
    """dates (dd/mm/yyyy) and timing, picked out of a batch row by their shape"""
    dates = [c for c in row if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{2,4}", c)]
    times = [c for c in row if re.search(r"\d", c) and re.search(r"(AM|PM)\b", c, re.I)]
    out = []
    if dates:
        out.append(" to ".join(dates[:2]))
    if times:
        out.append(times[0])
    return " | ".join(out)


def seats_str(v):
    parts = []
    if v["seats"]:
        parts.append(" (" + ", ".join(f"{h}: {x}" for h, x in v["seats"].items()) + ")")
    i = info(v["row"])
    if i:
        parts.append(" | " + i)
    return "".join(parts)


def diff(old, new):
    out = []
    for k, v in new.items():
        o = old.get(k)
        if o is None:
            out.append(f"NEW batch: {k}{seats_str(v)}")
        elif v["seats"] or o["seats"]:
            for h, b in v["seats"].items():
                a = o["seats"].get(h)
                if a != b:
                    out.append(f"{k}: {h} {a} -> {b}" + (f" | {info(v['row'])}" if info(v["row"]) else ""))
        elif v["row"] != o["row"]:
            out.append(f"{k}: {o['row']} -> {v['row']}")
    out += [f"Batch gone: {k}" for k in old if k not in new]
    return out


# ---------- notify / storage ----------
def notify(title, message, click=PORTAL):
    topic = os.environ.get("NTFY_TOPIC")
    if not topic:
        print(f"[NTFY_TOPIC not set] {title}\n{message}")
        return
    extra = {}
    login_id = os.environ.get("LOGIN_ID", "").strip()
    if login_id and not any(c in login_id for c in '"\r\n') and login_id.isascii():
        extra["Actions"] = f'copy, Copy login ID, "{login_id}"'
    req = urllib.request.Request(
        f"https://ntfy.sh/{topic}", data=message.encode("utf-8"),
        headers={"Title": title.encode("ascii", "replace").decode(), "Priority": "urgent",
                 "Tags": "bell", "Click": click, **extra}, method="POST")
    urllib.request.urlopen(req, timeout=30).read()


def load(path, default):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def pid(p):
    return f"{p['region']}|{p['city']}|{p['course']}".lower()


def label(p):
    return f"{p['course']} @ {p['city']}"


def check():
    prefs, state = load(PREFS, []), load(STATE, {})
    if not prefs:
        print("No preferences saved. Run: python watcher.py setup")
        return
    for p in prefs:
        s = state.setdefault(pid(p), {"snap": None, "fails": 0, "warned": False})
        try:
            snap = snapshot(scrape(p["region"], p["city"], p["course"]))
        except Exception as e:  # network, layout or parser problems
            s["fails"] += 1
            print(f"{label(p)}: failed ({e})")
            if s["fails"] >= FAIL_ALERT_AFTER and not s["warned"]:
                notify("Batch watcher problem", f"{label(p)}: failing for {s['fails']} runs.\n{e}")
                s["warned"] = True
            continue
        s["fails"], s["warned"] = 0, False
        if s["snap"] is None:
            lines = [f"{k}{seats_str(v)}" for k, v in list(snap.items())[:8]]
            notify("Watching " + label(p)[:60],
                   ("\n".join(lines) if lines else "No batches launched yet.") + "\nI'll alert on any change.")
        else:
            changes = diff(s["snap"], snap)
            print(f"{label(p)}: {len(snap)} batches, {len(changes)} changes")
            if changes:
                notify("Seat change: " + label(p)[:50], "\n".join(changes[:10]))
        s["snap"] = snap
    STATE.write_text(json.dumps(state, indent=1))


def watch(minutes, interval):
    import time
    end = time.time() + minutes * 60
    while True:
        try:
            check()
        except Exception as e:  # never let one bad loop kill the run
            print("check error:", e)
        if time.time() + interval >= end:
            break
        time.sleep(interval)


def setup(args):
    def ask(prompt, val):
        return val or (input(prompt).strip() if sys.stdin.isatty() else "")
    region = ask("Region (Central/Eastern/Foreign/Northern/Southern/Western): ", args.region)
    city = ask("City / POU (e.g. Kolkata): ", args.city)
    course = ask("Course (e.g. 'ICITSS - Information Technology' for ITT, "
                 "'ICITSS - Orientation Course' for OC): ", args.course)
    if not (region and city and course):
        sys.exit("region, city and course are all required")
    prefs = [] if args.reset else load(PREFS, [])
    new = {"region": region, "city": city, "course": course}
    prefs = [x for x in prefs if pid(x) != pid(new)] + [new]
    PREFS.write_text(json.dumps(prefs, indent=1))
    print("Saved:", json.dumps(prefs))


def discover():
    global _save_pages
    _save_pages = True
    p = Session().get(URL)
    print("== dropdowns ==")
    for n, sel in p.selects.items():
        print(n, [t for _, t in sel["options"]][:60])
    print("== buttons ==", p.buttons)
    print("== tables on first page ==")
    for t in p.tables:
        print(len(t), "rows; first rows:", t[:2])
    for pref in load(PREFS, []):
        print("== scrape", label(pref), "==")
        try:
            for pou, hdr, rows in scrape(pref["region"], pref["city"], pref["course"]):
                print(pou, hdr)
                for r in rows[:10]:
                    print("  ", r)
        except Exception as e:
            print("FAILED:", e)
    print("Raw HTML saved in ./debug")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("setup")
    sp.add_argument("--region"), sp.add_argument("--city"), sp.add_argument("--course")
    sp.add_argument("--reset", action="store_true")
    wp = sub.add_parser("watch")
    wp.add_argument("--minutes", type=float, default=14)
    wp.add_argument("--interval", type=float, default=30)
    for c in ("check", "discover", "test"):
        sub.add_parser(c)
    a = ap.parse_args()
    if a.cmd == "setup":
        setup(a)
    elif a.cmd == "check":
        check()
    elif a.cmd == "watch":
        watch(a.minutes, a.interval)
    elif a.cmd == "discover":
        discover()
    else:
        notify("Test notification", "If you can read this, alerts work.")
