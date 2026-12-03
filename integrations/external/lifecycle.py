"""Durable remote execution identities and cancellation acknowledgement.

Cancellation confirms coroutine cleanup only, never absence of committed side effects.
Unknown cleanup quarantines the bridge, including after restart.
"""
import asyncio
from concurrent.futures import TimeoutError, CancelledError
import hashlib
import json
import os
from pathlib import Path
import threading
from uuid import UUID


class RemoteConflict(Exception):
    pass


class ExecutionLedger:
    def __init__(self, root, loop):
        self.root = Path(root) / "remote-executions"
        self.root.mkdir(parents=True, exist_ok=True)
        self.loop, self.lock = loop, threading.Lock()
        self.active, self.active_lock, self.record_lock = {}, threading.Lock(), threading.RLock()
        self.quarantined = any(json.loads(p.read_text(encoding="utf-8"))["state"] in ("running", "cleanup_unknown") for p in self.root.glob("*.json"))

    def path(self, key):
        return self.root / (UUID(key).hex + ".json")

    def read(self, key):
        path = self.path(key)
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None

    def write(self, key, value):
        with self.record_lock:
            self._write(key, value)

    def _write(self, key, value):
        path = self.path(key)
        temporary = path.with_suffix(".tmp")
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False)
            stream.flush(); os.fsync(stream.fileno())
        os.replace(temporary, path)

    def invoke(self, request, factory, timeout=270, cleanup_timeout=15):
        key = str(UUID(request["execution_id"]))
        fingerprint = hashlib.sha256(json.dumps({k:v for k,v in request.items() if k not in ("traceparent", "trace_enabled")}, sort_keys=True).encode()).hexdigest()
        if not self.lock.acquire(blocking=False):
            raise RemoteConflict("Remote execution is busy")
        try:
            previous = self.read(key)
            if previous:
                if previous["request_sha256"] != fingerprint:
                    raise RemoteConflict("Execution identity reused with different content")
                if previous["state"] == "completed":
                    return previous["response"]
                raise RemoteConflict("Previous execution cannot be safely repeated")
            if self.quarantined:
                raise RemoteConflict("Remote cleanup unconfirmed; bridge quarantined")
            record = {"execution_id": key, "request_sha256": fingerprint, "state": "running", "safe_to_retry": False}
            self.write(key, record)
            settled = threading.Event()
            outcome = {}
            async def run():
                try:
                    return await factory()
                except BaseException as exc:
                    outcome["error"] = type(exc).__name__
                    raise
                finally:
                    # This event, unlike concurrent Future.cancelled(), means finally blocks returned.
                    settled.set()
            future = asyncio.run_coroutine_threadsafe(run(), self.loop)
            with self.active_lock:
                self.active[key] = (future, settled, outcome)
            try:
                response = future.result(timeout=timeout)
            except (TimeoutError, CancelledError):
                future.cancel()
                confirmed = settled.wait(cleanup_timeout) and outcome.get("error") == "CancelledError"
                record["state"] = "cancelled_confirmed" if confirmed else "cleanup_unknown"
                record["cleanup_acknowledged"] = confirmed
                self.quarantined = self.quarantined or not confirmed
                response = {"status": "agent_failed", "output": {"error": {"type": "RemoteDeadlineExceeded"}},
                            "observations_complete": [], "runtime": {"remote_execution": {k: v for k,v in record.items() if k != "request_sha256"}}}
            except BaseException:
                record["state"] = "cleanup_unknown"
                self.quarantined = True
                self.write(key, record)
                raise
            else:
                record["state"] = "completed"
                record["cleanup_acknowledged"] = True
            record["response"] = response
            self.write(key, record)
            return response
        except OSError:
            self.quarantined = True
            raise
        finally:
            with self.active_lock:
                self.active.pop(key, None)
            self.lock.release()

    def cancel(self, key, cleanup_timeout=15):
        key = str(UUID(key))
        with self.active_lock:
            active = self.active.get(key)
        if active:
            future, settled, outcome = active
            already_done = future.done() and not future.cancelled()
            if not already_done:
                future.cancel()
            confirmed = settled.wait(cleanup_timeout) and (already_done or outcome.get('error') == 'CancelledError')
            if not confirmed:
                self.quarantined = True
            return {'execution_id':key,'state':'completed' if already_done and confirmed else 'cancelled_confirmed' if confirmed else 'cleanup_unknown',
                    'cleanup_acknowledged':confirmed,'safe_to_retry':False,'scope':'coroutine_finally_returned_not_side_effect_rollback'}
        record = self.read(key)
        if not record:
            return {'execution_id':key,'state':'not_found','cleanup_acknowledged':False,'safe_to_retry':False}
        return {k:record[k] for k in ('execution_id','state','cleanup_acknowledged','safe_to_retry') if k in record}
