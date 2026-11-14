"""The machine nameplates and the Face Shop's door. No engine imports or upgrades.

ComfyUI is a persistent API service; Wan2GP's normal Stage runs per take.
Only an explicit update check contacts upstream, and it only reads public code.
"""

import fcntl
import http.client
import json
import os
import re
import subprocess
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from stagehands import BASE, COMFY, http_json, port_open

ENGINES = {
    "face": ("ComfyUI", "Comfy-Org/ComfyUI", "comfyui_version.py", "__version__"),
    "stage": ("Wan2GP", "deepbeepmeep/Wan2GP", "wgp.py", "WanGP_version"),
}


def version_in(source, variable):
    match = re.search(rf'^\s*{re.escape(variable)}\s*=\s*[\'\"]([^\'\"\n]+)[\'\"]', source, re.M)
    return match[1] if match else None


def git_read(root, *args):
    try:
        result = subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                                text=True, timeout=3, env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def installed(base, key):
    folder, repo, source, variable = ENGINES[key]
    root = base / folder
    entry = "main.py" if key == "face" else "wgp.py"
    try:
        version = version_in((root / source).read_text(), variable)
    except OSError:
        version = None
    commit = git_read(root, "rev-parse", "HEAD") if (root / ".git").exists() else None
    dirty = git_read(root, "status", "--porcelain", "--untracked-files=no") if commit else None
    return {"name": folder, "installed": (root / entry).is_file()
            and os.access(root / ".venv/bin/python", os.X_OK),
            "version": version, "commit": commit, "modified": bool(dirty) if dirty is not None else None,
            "upstream_url": f"https://github.com/{repo}"}


def read_upstream(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Puppeteers-Workshop",
                                                  "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=5) as response:
        return response.read(2 * 1024 * 1024).decode("utf-8")


def check_upstream(key, local):
    _, repo, source, variable = ENGINES[key]
    result = {"checked_at": datetime.now(timezone.utc).isoformat(), "state": "unknown",
              "installed_commit": local.get("commit")}
    try:
        if not local.get("commit"):
            raise ValueError("The installed Git revision is unavailable; updates cannot be compared.")
        latest = json.loads(read_upstream(f"https://api.github.com/repos/{repo}/commits?per_page=1"))[0]["sha"]
        if not isinstance(latest, str) or not re.fullmatch(r"[0-9a-f]{40}", latest):
            raise ValueError("Upstream returned an unreadable revision")
        result.update(commit=latest, version=version_in(read_upstream(
            f"https://raw.githubusercontent.com/{repo}/{latest}/{source}"), variable))
        if latest == local["commit"]:
            state = "current"
        else:
            comparison = json.loads(read_upstream(
                # Changed-file patches only appear on page 1. Page 2 keeps the
                # comparison metadata without megabytes of irrelevant diffs.
                f"https://api.github.com/repos/{repo}/compare/{local['commit']}...{latest}?per_page=1&page=2"))
            state = {"ahead": "available", "behind": "ahead", "diverged": "diverged",
                     "identical": "current"}.get(comparison.get("status"), "unknown")
        result["state"] = state
    except (OSError, ValueError, LookupError, TypeError, AttributeError, http.client.HTTPException) as error:
        result["error"] = f"Upstream could not be checked: {error}. Try Check for updates again."
    return result


class MachineRoom:
    def __init__(self, base=BASE, state=None, start_wait=90):
        self.base = Path(base)
        self.state = Path(state) if state else Path(os.environ.get(
            "XDG_STATE_HOME", str(Path.home() / ".local/state"))) / "puppeteers-workshop"
        self.lock = threading.Lock()
        self.face = {"state": "stopped", "message": "The Face Shop has not been started."}
        self.process = None
        self.starting = False
        self.checking = False
        self.updates = {}
        self.start_wait = start_wait
        self.reserve_start = lambda: []
        self.release_start = lambda: None
        self.on_ready = lambda: None
        self.name_lock = threading.Lock()
        self.names = None
        self.names_at = 0

    def set_face(self, state, message):
        with self.lock:
            self.face = {"state": state, "message": message}

    def face_answers(self):
        try:
            stats = http_json(f"{COMFY}/system_stats", timeout=2)
            return isinstance(stats.get("system"), dict) and isinstance(stats.get("devices"), list)
        except (OSError, ValueError, AttributeError, http.client.HTTPException):
            return False

    def start_face(self):
        with self.lock:
            if self.starting:
                return
            self.starting = True
            self.face = {"state": "starting", "message": "Opening ComfyUI; the console stays available."}
        threading.Thread(target=self._start_face, daemon=True).start()

    def _start_face(self):
        log = self.state / "face-shop.log"
        reserved = False
        try:
            if self.face_answers():
                self.set_face("ready", "ComfyUI is answering; paints load their model when cued.")
                return
            # The booth serializes this reservation with model-cue admission.
            # It lasts until readiness or a known exit, including a slow child.
            while (busy := self.reserve_start()):
                if "closing" in busy:
                    raise RuntimeError("The booth is closing. Open it again to start the Face Shop.")
                self.set_face("waiting", "Face Shop startup waits for " + ", ".join(busy) + ".")
                time.sleep(0.5)
            reserved = True
            self.state.mkdir(parents=True, exist_ok=True)
            with (self.state / "face-shop.lock").open("a") as latch:
                deadline = time.monotonic() + self.start_wait
                while True:
                    if self.face_answers():
                        self.set_face("ready", "ComfyUI is answering; paints load their model when cued.")
                        return
                    try:
                        fcntl.flock(latch, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        self.set_face("waiting", f"Another ComfyUI start is still settling. Model cues wait; inspect {log}.")
                        time.sleep(0.5)
                if port_open(8188):
                    raise RuntimeError("Port 8188 answers but its ComfyUI API is unavailable. It may still be loading. "
                                       f"Wait and retry, or inspect the listener and {log} before stopping anything.")
                if not installed(self.base, "face")["installed"]:
                    raise RuntimeError("ComfyUI or its Python environment is missing from this bench.")
                if self.process is None or self.process.poll() is not None:
                    with log.open("ab") as output:
                        self.process = subprocess.Popen(
                            [str(self.base / "ComfyUI/.venv/bin/python"), "-u", "main.py",
                             "--listen", "127.0.0.1", "--port", "8188", "--disable-auto-launch"],
                            cwd=self.base / "ComfyUI", stdin=subprocess.DEVNULL,
                            stdout=output, stderr=subprocess.STDOUT, start_new_session=True,
                            pass_fds=(latch.fileno(),))
                while True:
                    if self.face_answers():
                        self.set_face("ready", "ComfyUI is answering; paints load their model when cued.")
                        return
                    if self.process.poll() is not None:
                        raise RuntimeError(f"ComfyUI exited ({self.process.returncode}). Read {log}, then retry.")
                    if time.monotonic() >= deadline:
                        self.set_face("waiting", f"ComfyUI is still starting after {self.start_wait} seconds. "
                                      f"Model cues wait; inspect {log}.")
                    time.sleep(0.5)
        except (OSError, RuntimeError) as error:
            self.set_face("failed", str(error))
        finally:
            if reserved:
                self.release_start()
            with self.lock:
                self.starting = False
                ready = self.face["state"] == "ready"
            if ready:
                self.on_ready()

    def nameplates(self, refresh=False):
        # A page heartbeat needs live service state, not a repeated Git scan.
        with self.name_lock:
            if refresh or self.names is None or time.monotonic() - self.names_at > 30:
                self.names = {key: installed(self.base, key) for key in ENGINES}
                self.names_at = time.monotonic()
            return {key: dict(value) for key, value in self.names.items()}

    def snapshot(self):
        names = self.nameplates()
        with self.lock:
            face, updates, checking = dict(self.face), dict(self.updates), self.checking
        # Readiness is live, never just the remembered result of a previous startup.
        if self.face_answers():
            face = {"state": "ready", "message": "ComfyUI is answering; paints load their model when cued."}
        elif face["state"] == "ready":
            face = {"state": "unreachable", "message": "ComfyUI did not answer this probe. It may be busy or starting; wait and retry."}
        names["face"].update(face)
        names["stage"].update(state="on-demand" if names["stage"]["installed"] else "missing",
                               message="Wan2GP starts for each take. Its full interface holds the GPU while open.")
        for key, name in names.items():
            update = updates.get(key, {"state": "unchecked"})
            if update.get("installed_commit") is not None and update["installed_commit"] != name["commit"]:
                update = {"state": "unchecked"}
            name["update"] = update
        return {"machines": names, "checking": checking, "face_log": str(self.state / "face-shop.log")}

    def check_updates(self):
        with self.lock:
            if self.checking:
                return
            self.checking = True
        threading.Thread(target=self._check_updates, daemon=True).start()

    def _check_updates(self):
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                names = self.nameplates(refresh=True)
                pending = {key: pool.submit(check_upstream, key, names[key]) for key in ENGINES}
                updates = {key: future.result() for key, future in pending.items()}
            with self.lock:
                self.updates = updates
        except Exception as error:  # asynchronous failures must reach the nameplates
            with self.lock:
                self.updates = {key: {"state": "unknown", "error": f"Update check failed: {error}. Retry the check.",
                                      "installed_commit": (self.names or {}).get(key, {}).get("commit")}
                                for key in ENGINES}
        finally:
            with self.lock:
                self.checking = False
