"""Cancel an actual isolated Browser Use REPL long task; no model calls or personal browser."""
import argparse
import asyncio
import json
from pathlib import Path
import threading
import time
import os
import subprocess
import sys
import importlib.metadata
from uuid import uuid4

from integrations.external.lifecycle import ExecutionLedger


def run(output,source):
    from integrations.external.service import PINS
    source=Path(source).resolve()
    revision=subprocess.check_output(['git','-C',str(source),'rev-parse','HEAD'],text=True).strip()
    if revision!=PINS['browser'] or subprocess.check_output(['git','-C',str(source),'status','--porcelain'],text=True).strip():
        raise ValueError('Use the clean pinned Browser Use checkout')
    sys.path.insert(0,str(source))
    os.environ['ANONYMIZED_TELEMETRY']='false';os.environ['BH_TELEMETRY']='0'
    from browser_use import Browser
    from browser_use.repl.session import Repl
    from browser_harness import _ipc as ipc, admin
    root=Path(output).resolve();root.mkdir(parents=True,exist_ok=False)
    browser=Browser('chromium',headless=True)
    loop=asyncio.new_event_loop(); thread=threading.Thread(target=loop.run_forever);thread.start()
    ledger=ExecutionLedger(root,loop);key=str(uuid4()); processes={};result={}
    async def task():
        repl=None
        try:
            env=await browser.start()
            processes['chrome']=browser._local.proc
            processes['daemon_pid']=ipc.identify(browser.name,timeout=5)
            processes['daemon_started']=admin._process_start_time(processes['daemon_pid'])
            repl=Repl(root,env)
            await repl.call('exec',"print('isolated ready')",10)
            processes['repl']=repl.proc
            await repl.call('exec',"from pathlib import Path\nimport time\nPath('started').write_text('running')\ntime.sleep(10)\nPath('late-write.txt').write_text('unexpected')",30)
            return {'output':'unexpected completion'}
        finally:
            try:
                if repl:await repl.close()
            finally:
                await browser.stop()
    def invoke():result['response']=ledger.invoke({'execution_id':key},task,timeout=60,cleanup_timeout=20)
    worker=threading.Thread(target=invoke);worker.start()
    try:
        end=time.monotonic()+30
        while not (root/'started').exists() and time.monotonic()<end:time.sleep(.1)
        assert (root/'started').exists(),'Real browser REPL did not start the controlled long task'
        cancelled_at=time.monotonic()
        control=ledger.cancel(key,cleanup_timeout=20)
        worker.join(25)
        assert not worker.is_alive() and control['cleanup_acknowledged']
        assert processes['chrome'].poll() is not None and processes['repl'].poll() is not None
        # Wait beyond the attempted delayed write and the SDK daemon's shutdown grace.
        end=time.monotonic()+35
        while time.monotonic()<end:
            daemon_gone=admin._process_start_time(processes['daemon_pid'])!=processes['daemon_started']
            if daemon_gone and time.monotonic()-cancelled_at>11:break
            time.sleep(.2)
        assert daemon_gone,'Owned browser daemon still running after shutdown grace'
        assert not (root/'late-write.txt').exists()
        evidence={'kind':'real_browser_sdk_controlled_cancellation','execution_id':key,'control':control,
                  'source_revision':revision,'browser_harness_version':importlib.metadata.version('browser-harness'),
                  'browser_pid':processes['chrome'].pid,'repl_pid':processes['repl'].pid,'daemon_pid':processes['daemon_pid'],
                  'browser_exited':True,'repl_exited':True,'daemon_exited':True,'late_write_absent':True,
                  'no_model_call':True,'scope':'Pinned Browser Use resource lifecycle and shared remote ledger, not a real-model business task'}
        (root/'report.json').write_text(json.dumps(evidence,indent=2),encoding='utf-8')
        print(json.dumps(evidence))
    finally:
        if worker.is_alive():ledger.cancel(key,20);worker.join(25)
        loop.call_soon_threadsafe(loop.stop);thread.join();loop.close()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',required=True);p.add_argument('--source',required=True)
    a=p.parse_args();run(a.output,a.source)
