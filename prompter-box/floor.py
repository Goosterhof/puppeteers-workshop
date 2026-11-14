"""One Workshop lifetime: the app windows, booth and its worker process group.

The supervisor stays outside the owned group. It retains the exited booth's
PID with waitid(WNOWAIT) until cleanup ends, so a recycled PID/group can never
be mistaken for this floor. No process-name scans or shared-service shutdowns.
"""

import fcntl
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path


def supervision_required():
    return (os.environ.get("WORKSHOP_FLOOR_PARENT") != str(os.getppid())
            or os.getpgrp() != os.getpid())


def group_working(pgid):
    """Ignore zombies, including the reserved booth PID; only live workers count."""
    for entry in Path("/proc").iterdir():
        if not entry.name.isdecimal():
            continue
        try:
            fields = (entry / "stat").read_text().rsplit(") ", 1)[1].split()
            if int(fields[2]) == pgid and fields[0] not in {"Z", "X"}:
                return True
        except (OSError, ValueError, IndexError):
            continue
    return False


def signal_group(pgid, sig):
    try:
        os.killpg(pgid, sig)
    except ProcessLookupError:
        pass


def say(message):
    try:
        print(message, file=sys.stderr, flush=True)
    except OSError:
        pass  # A terminal hang-up must not abort worker cleanup while logging.


def supervise(command, grace=3, state=None, lock_wait=10):
    # A reopening must not reuse ComfyUI in the brief interval between the old
    # booth going dark and its supervisor finishing worker cleanup.
    state = Path(state) if state else Path(os.environ.get(
        "XDG_STATE_HOME", str(Path.home() / ".local/state"))) / "puppeteers-workshop"
    state.mkdir(parents=True, exist_ok=True)
    with (state / "floor.lock").open("a") as latch:
        deadline = time.monotonic() + lock_wait
        announced = False
        while True:
            try:
                fcntl.flock(latch, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if not announced:
                    say(f"Waiting up to {lock_wait:g} s for the previous Workshop floor to finish closing.")
                    announced = True
                if time.monotonic() >= deadline:
                    say("The previous Workshop still owns the floor. Close it or let cleanup finish, then open again.")
                    return 1
                time.sleep(0.05)
        return _supervise(command, grace)


def _supervise(command, grace):
    """Run the booth in its own group; reap it only after every worker is stopped."""
    child = subprocess.Popen(command, start_new_session=True,
                             env={**os.environ, "WORKSHOP_FLOOR_PARENT": str(os.getpid())})
    forwarding = True
    stop_deadline = None

    def forward(_sig, _frame):
        nonlocal stop_deadline
        if forwarding:
            signal_group(child.pid, signal.SIGTERM)
            if stop_deadline is None:
                stop_deadline = time.monotonic() + grace

    previous = {sig: signal.signal(sig, forward)
                for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT)}
    try:
        # Popen.poll/wait would release this identity before its workers are stopped.
        while os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOWAIT | os.WNOHANG) is None:
            if stop_deadline is not None and time.monotonic() >= stop_deadline:
                signal_group(child.pid, signal.SIGKILL)
                stop_deadline = None
            time.sleep(0.05)
    finally:
        forwarding = False
        signal_group(child.pid, signal.SIGTERM)
        deadline = time.monotonic() + grace
        while group_working(child.pid) and time.monotonic() < deadline:
            time.sleep(0.05)
        signal_group(child.pid, signal.SIGKILL)
        warned = False
        deadline = time.monotonic() + grace
        while group_working(child.pid):
            if time.monotonic() >= deadline and not warned:
                say("Waiting for killed Workshop workers to exit; the floor stays locked until they are gone.")
                warned = True
            time.sleep(0.05)
        code = child.wait()
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    return code if code >= 0 else 128 - code


class WindowConnections:
    """The last disconnected app window closes the floor after a refresh grace."""

    def __init__(self, close, grace=3, initial_wait=None):
        self.close = close
        self.grace = grace
        self.lock = threading.Lock()
        self.clients = set()
        self.timer = None
        self.closed = threading.Event()
        self.epoch = 0
        if initial_wait is not None:
            with self.lock:
                self._arm(initial_wait)

    def _arm(self, seconds):
        epoch = self.epoch

        def expire():
            with self.lock:
                if self.clients or self.closed.is_set() or epoch != self.epoch:
                    return
                self.closed.set()
            self.close()

        self.timer = threading.Timer(seconds, expire)
        self.timer.daemon = True
        self.timer.start()

    def join(self):
        with self.lock:
            if self.closed.is_set():
                return None
            if self.timer:
                self.timer.cancel()
            self.epoch += 1
            client = object()
            self.clients.add(client)
            return client

    def leave(self, client):
        with self.lock:
            if client not in self.clients:
                return
            self.clients.remove(client)
            if not self.clients and not self.closed.is_set():
                self._arm(self.grace)

    def stop(self):
        with self.lock:
            self.closed.set()
            if self.timer:
                self.timer.cancel()

    def count(self):
        with self.lock:
            return len(self.clients)
