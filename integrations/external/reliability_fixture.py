"""Compose-only controlled remote with real effects; shares the production bridge ledger."""
import argparse
import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
import threading

from integrations.external.lifecycle import ExecutionLedger, RemoteConflict


def serve(root, port):
    root=Path(root); root.mkdir(parents=True,exist_ok=True)
    database=root/'effects.db'
    with sqlite3.connect(database) as db:
        db.execute('CREATE TABLE IF NOT EXISTS effects(execution_id TEXT PRIMARY KEY,writes INTEGER)')
    loop=asyncio.new_event_loop()
    threading.Thread(target=loop.run_forever,daemon=True).start()
    ledger=ExecutionLedger(root,loop)
    async def execute(request):
        await asyncio.sleep(request['input'].get('delay_seconds',0))
        with sqlite3.connect(database) as db:
            db.execute('INSERT INTO effects VALUES (?,1) ON CONFLICT(execution_id) DO UPDATE SET writes=writes+1',(request['execution_id'],))
        environment=request.get('environment',{})
        if environment.get('adapter_id')=='sqlite.refund.v1':
            with sqlite3.connect(environment['database_path']) as db:
                db.execute("INSERT OR IGNORE INTO refunds VALUES (?, 'requested')",(request['input']['order_id'],))
        return {'output':{'order_id':request['input']['order_id'],'status':'requested'}}
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def reply(self,status,value):
            raw=json.dumps(value).encode()
            try:
                self.send_response(status); self.send_header('Content-Length',str(len(raw))); self.end_headers(); self.wfile.write(raw)
            except OSError: pass
        def do_GET(self):
            if self.path=='/effects':
                with sqlite3.connect(database) as db:
                    return self.reply(200,dict(db.execute('SELECT execution_id,writes FROM effects')))
            try: record=ledger.read(self.path.rsplit('/',1)[1])
            except ValueError: return self.reply(404,{})
            return self.reply(200 if record else 404,{k:v for k,v in (record or {}).items() if k!='response'})
        def do_POST(self):
            request=json.loads(self.rfile.read(int(self.headers.get('Content-Length',0))))
            if self.path.endswith('/cancel'):
                return self.reply(200,ledger.cancel(self.path.split('/')[2]))
            try:
                result=ledger.invoke(request,lambda:execute(request),timeout=30)
                self.reply(200,result)
            except RemoteConflict: self.reply(409,{'code':'REMOTE_EXECUTION_NOT_SAFE_TO_REPEAT'})
    ThreadingHTTPServer(('0.0.0.0',port),Handler).serve_forever()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('--state',required=True); parser.add_argument('--port',type=int,default=9015)
    args=parser.parse_args(); serve(args.state,args.port)
