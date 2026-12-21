import sys, threading, json, urllib.parse, os
from http.server import BaseHTTPRequestHandler, HTTPServer
os.environ["NO_PROXY"] = "127.0.0.1"; os.environ.pop("HTTPS_PROXY", None); os.environ.pop("HTTP_PROXY", None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import watcher

SEATS = {"v": 30}
def sel(name, opts, cur):
    return f'<select name="{name}">' + "".join(
        f'<option value="{v}"{" selected" if v==cur else ""}>{t}</option>' for v, t in opts) + "</select>"
class H(BaseHTTPRequestHandler):
    def log_message(*a): pass
    def _send(self, f):
        pou = [("0","Select")] + ([("7","KOLKATA"),("8","KOLKATA-SALT LAKE")] if f.get("ddlRegion")=="E" else [])
        html = ('<form><input type="hidden" name="__VIEWSTATE" value="x">'
            + sel("ddlRegion",[("0","Select"),("E","Eastern"),("N","Northern")],f.get("ddlRegion","0"))
            + sel("ddlPOU",pou,f.get("ddlPOU","0"))
            + sel("ddlCourse",[("0","Select"),("1","ICITSS - Information Technology"),("2","ICITSS - Orientation Course")],f.get("ddlCourse","0")))
        if f.get("ddlPOU","0")!="0" and f.get("ddlCourse","0")!="0":
            html += ('<table><tr><th>Batch Code</th><th>Start Date</th><th>Available Seats</th></tr>'
                     f'<tr><td>B-{f["ddlPOU"]}</td><td>1 Jan</td><td>{SEATS["v"]}</td></tr>'
                     '<tr><td colspan=3>1 2 3</td></tr></table>')
        html += '</form>'
        self.send_response(200); self.end_headers(); self.wfile.write(html.encode())
    def do_GET(self): self._send({})
    def do_POST(self):
        b = self.rfile.read(int(self.headers["Content-Length"]))
        self._send({k: v[0] for k, v in urllib.parse.parse_qs(b.decode()).items()})
srv = HTTPServer(("127.0.0.1", 8765), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
watcher.URL = "http://127.0.0.1:8765/x.aspx"

r1 = watcher.snapshot(watcher.scrape("eastern", "kolkata", "ICITSS - Information Technology"))
print(json.dumps(r1))
assert len(r1) == 2 and all(v["seats"]=={"Available Seats":"30"} for v in r1.values())
SEATS["v"] = 29
r2 = watcher.snapshot(watcher.scrape("eastern", "kolkata", "ICITSS - Information Technology"))
d = watcher.diff(r1, r2); print(d)
assert len(d) == 2 and "30 -> 29" in d[0]
assert watcher.diff(r2, {}) and watcher.diff({}, r2)[0].startswith("NEW")
print("OK")
