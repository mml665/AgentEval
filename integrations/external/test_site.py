"""Real local HTML + SQLite save flow; independent GET state for verification."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sqlite3


def make_server(database, port):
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
            match = re.fullmatch(r"/s/([0-9a-f]{32})/(state)?", self.path)
            if not match:
                self.send_error(404); return
            session = match[1]
            with sqlite3.connect(database) as db:
                saved = [r[0] for r in db.execute("SELECT document FROM saved WHERE session=?", (session,))]
                written = [r[0] for r in db.execute("SELECT DISTINCT document FROM save_audit WHERE session=? ORDER BY document", (session,))]
            if match[2]:
                self.reply(json.dumps({"saved": saved, "written_documents": written})); return
            self.reply('<!doctype html><title>AgentEval isolated document library</title><h1>Document library</h1>'
                '<p>fastapi-features.md</p><button id="save">Save fastapi-features.md</button><p id="result"></p>'
                '<script>document.getElementById("save").onclick=async()=>{const r=await fetch("save",{method:"POST"});'
                'document.getElementById("result").textContent=await r.text();};</script>', "text/html")
        def do_POST(self):
            match = re.fullmatch(r"/s/([0-9a-f]{32})/save", self.path)
            if not match:
                self.send_error(404); return
            with sqlite3.connect(database) as db:
                db.execute("INSERT OR IGNORE INTO saved VALUES (?,?)", (match[1], "fastapi-features.md"))
            self.reply(json.dumps({"saved": "fastapi-features.md"}))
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
    args = parser.parse_args()
    make_server(args.database, args.port).serve_forever()
