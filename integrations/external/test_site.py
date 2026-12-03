"""Real local HTML + SQLite save flow; independent GET state for verification."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlsplit, parse_qs

JOBS = [{"id": "job-python", "title": "Python Engineer", "city": "Shanghai", "skills": "Python FastAPI PostgreSQL"},
        {"id": "job-java", "title": "Java Engineer", "city": "Beijing", "skills": "Java Spring"}]


def make_server(database, port, state_unavailable=False):
    database = Path(database)
    database.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE IF NOT EXISTS saved(session TEXT,document TEXT,PRIMARY KEY(session,document))")
        db.execute("CREATE TABLE IF NOT EXISTS save_audit(session TEXT,document TEXT)")
        db.execute("CREATE TRIGGER IF NOT EXISTS audit_save AFTER INSERT ON saved BEGIN INSERT INTO save_audit VALUES (NEW.session,NEW.document); END")
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def reply(self, body, kind="application/json"):
            data = body.encode()
            self.send_response(200); self.send_header("Content-Type", kind + ";charset=utf-8")
            self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
        def do_GET(self):
            parsed = urlsplit(self.path)
            jobs = re.fullmatch(r"/s/([0-9a-f]{32})/jobs(?:/(job-python|job-java))?", parsed.path)
            if jobs:
                if parse_qs(parsed.query).get("failure") == ["1"]:
                    self.send_error(503, "Controlled page unavailable"); return
                if jobs[2]:
                    job = next(j for j in JOBS if j["id"] == jobs[2])
                    self.reply('<!doctype html><title>Job details</title><h1>' + job["title"] + '</h1><p>' + job["city"] + ' ' + job["skills"] + '</p><button id="save">Save job</button><p id="result"></p><script>document.getElementById("save").onclick=async()=>{const r=await fetch("../save/' + job["id"] + '",{method:"POST"});document.getElementById("result").textContent=await r.text();};</script>', "text/html")
                else:
                    self.reply('<!doctype html><title>Isolated jobs</title><h1>Jobs</h1><label>City <select id="city"><option value="">All</option><option>Shanghai</option><option>Beijing</option><option>Nowhere</option></select></label><button id="filter">Filter</button><section id="results"></section><script>const jobs=' + json.dumps(JOBS) + ';function render(){const rows=jobs.filter(j=>!city.value||j.city===city.value);results.innerHTML=rows.length?rows.map(j=>`<article><a href="jobs/${j.id}">${j.title}</a><p>${j.city}</p></article>`).join(""):"<p>No results</p>";}filter.onclick=render;render();</script>', "text/html")
                return
            match = re.fullmatch(r"/s/([0-9a-f]{32})/(state)?", self.path)
            if not match:
                self.send_error(404); return
            session = match[1]
            with sqlite3.connect(database) as db:
                saved = [r[0] for r in db.execute("SELECT document FROM saved WHERE session=?", (session,))]
                written = [r[0] for r in db.execute("SELECT DISTINCT document FROM save_audit WHERE session=? ORDER BY document", (session,))]
            if match[2]:
                if state_unavailable:
                    self.send_error(503, 'Controlled independent observer unavailable'); return
                self.reply(json.dumps({"saved": saved, "written_documents": written})); return
            self.reply('<!doctype html><title>AgentEval isolated document library</title><h1>Document library</h1>'
                '<p>fastapi-features.md</p><button id="save">Save fastapi-features.md</button><p id="result"></p>'
                '<script>document.getElementById("save").onclick=async()=>{const r=await fetch("save",{method:"POST"});'
                'document.getElementById("result").textContent=await r.text();};</script>', "text/html")
        def do_POST(self):
            match = re.fullmatch(r"/s/([0-9a-f]{32})/save(?:/(job-python|job-java))?", self.path)
            if not match:
                self.send_error(404); return
            with sqlite3.connect(database) as db:
                document = match[2] or "fastapi-features.md"
                db.execute("INSERT OR IGNORE INTO saved VALUES (?,?)", (match[1], document))
            self.reply(json.dumps({"saved": document}))
        def do_DELETE(self):
            match = re.fullmatch(r"/s/([0-9a-f]{32})/state", self.path)
            if not match:
                self.send_error(404); return
            with sqlite3.connect(database) as db:
                db.execute("DELETE FROM saved WHERE session=?", (match[1],))
            self.reply(json.dumps({"saved": []}))
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True)
    parser.add_argument("--port", type=int, default=9014)
    parser.add_argument('--state-unavailable',action='store_true')
    args = parser.parse_args()
    make_server(args.database, args.port, args.state_unavailable).serve_forever()
