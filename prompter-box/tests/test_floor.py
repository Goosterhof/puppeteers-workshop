"""Real disposable process groups and window lifetimes; no engines or GPU."""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import Mock

import pytest

import floor


def settles(check, timeout=5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.02)
    return False


def running(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(") ", 1)[1].split()[0] not in {"Z", "X"}
    except FileNotFoundError:
        return False


def test_last_window_closes_once_after_refresh_grace():
    close = Mock()
    windows = floor.WindowConnections(close, grace=0.08)
    first, second = windows.join(), windows.join()
    windows.leave(first)
    time.sleep(0.12)
    close.assert_not_called()  # the other window is still open
    windows.leave(second)
    replacement = windows.join()  # a refresh cancels the pending close
    time.sleep(0.12)
    close.assert_not_called()
    windows.leave(replacement)
    assert settles(lambda: close.call_count == 1)
    assert windows.join() is None  # cannot reopen an already committed close
    windows.leave(replacement)
    assert close.call_count == 1


def test_a_never_arriving_desktop_window_does_not_leave_an_unattended_floor():
    close = Mock()
    windows = floor.WindowConnections(close, initial_wait=0.05)
    assert settles(lambda: close.call_count == 1)
    assert windows.closed.is_set()


def test_first_window_cancels_the_initial_deadline_and_stop_cancels_timers():
    close = Mock()
    windows = floor.WindowConnections(close, initial_wait=0.05)
    window = windows.join()
    time.sleep(0.1)
    close.assert_not_called()
    windows.leave(window)
    windows.stop()
    time.sleep(0.1)
    close.assert_not_called()


@pytest.fixture
def supervised(tmp_path):
    """A fake booth, a TERM-resistant worker and grandchild on an owned floor."""
    runner = tmp_path / "supervisor.py"
    runner.write_text(
        f"import sys\nsys.path.insert(0, {str(Path(floor.__file__).parent)!r})\n"
        "from floor import supervise\n"
        "from pathlib import Path\n"
        "Path(sys.argv[1]).with_suffix('.waiting').touch()\n"
        "raise SystemExit(supervise([sys.executable, sys.argv[1]], grace=0.15, state=sys.argv[2]))\n")
    started = []

    def launch(name="first", shared_state=None, ignore_root=False):
        root = tmp_path / name
        root.mkdir()
        worker = root / "worker.py"
        worker.write_text(
            "import os, signal, subprocess, sys, time\nfrom pathlib import Path\n"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
            "child=subprocess.Popen([sys.executable, '-c', 'import signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); time.sleep(3600)'])\n"
            f"Path({str(root / 'worker.json')!r}).write_text(str(os.getpid())+' '+str(child.pid))\n"
            "while True: time.sleep(.1)\n")
        entry = root / "booth.py"
        entry.write_text(
            "import json, os, signal, subprocess, sys, time\nfrom pathlib import Path\n"
            + ("signal.signal(signal.SIGTERM, signal.SIG_IGN)\n" if ignore_root else "")
            + f"subprocess.Popen([sys.executable, {str(worker)!r}])\n"
            f"Path({str(root / 'booth.json')!r}).write_text(json.dumps({{'pid':os.getpid(),'pgid':os.getpgrp()}}))\n"
            f"while not Path({str(root / 'exit')!r}).exists(): time.sleep(.02)\n")
        proc = subprocess.Popen([sys.executable, str(runner), str(entry), str(shared_state or root / "state")],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        proc.root = root
        started.append(proc)
        return proc

    yield launch
    for proc in started:
        if proc.poll() is None:
            proc.terminate()
        try:
            proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            # Only the deliberately isolated fake group, never a name or port scan.
            named = proc.root / "booth.json"
            if named.exists():
                try:
                    os.killpg(json.loads(named.read_text())["pid"], signal.SIGKILL)
                except ProcessLookupError:
                    pass
            proc.kill()
            proc.communicate(timeout=3)


def worker_pids(proc):
    path = proc.root / "worker.json"
    assert settles(path.exists)
    return [int(p) for p in path.read_text().split()]


def test_booth_exit_stops_worker_and_grandchild_but_keeps_an_unrelated_process(supervised):
    stranger = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(3600)"])
    try:
        proc = supervised()
        workers = worker_pids(proc)
        named = json.loads((proc.root / "booth.json").read_text())
        assert named["pid"] == named["pgid"]
        assert all(os.getpgid(pid) == named["pid"] for pid in workers)
        (proc.root / "exit").touch()
        output, _ = proc.communicate(timeout=5)
        assert proc.returncode == 0, output
        assert settles(lambda: all(not running(pid) for pid in workers))
        assert stranger.poll() is None
    finally:
        stranger.terminate()
        stranger.wait(timeout=3)


@pytest.mark.parametrize("stopping_signal", [signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT])
def test_terminating_the_supervisor_also_stops_its_whole_floor(supervised, stopping_signal):
    proc = supervised(ignore_root=True)
    workers = worker_pids(proc)
    proc.send_signal(stopping_signal)
    proc.communicate(timeout=5)
    assert settles(lambda: all(not running(pid) for pid in workers))


def test_a_second_direct_start_refuses_after_a_bounded_wait_instead_of_starting_later(supervised, tmp_path):
    first = supervised("one", tmp_path / "shared-state")
    worker_pids(first)
    result = subprocess.run([sys.executable, "-c",
        "from floor import supervise; import sys; "
        "raise SystemExit(supervise([sys.executable,'-c','raise RuntimeError(\"must not start\")'], "
        "lock_wait=.1,state=sys.argv[1]))", str(tmp_path / "shared-state")],
        env={**os.environ, "PYTHONPATH": str(Path(floor.__file__).parent)},
        capture_output=True, text=True, timeout=3)
    assert result.returncode == 1
    assert "Waiting up to" in result.stderr
    assert "still owns the floor" in result.stderr
    assert "RuntimeError" not in result.stderr
    assert first.poll() is None


def test_reopening_waits_until_the_previous_floor_workers_are_gone(supervised, tmp_path):
    state = tmp_path / "shared-state"
    first = supervised("one", state)
    workers = worker_pids(first)
    second = supervised("two", state)
    assert settles(lambda: (second.root / "booth.waiting").exists())
    assert not (second.root / "booth.json").exists()
    (first.root / "exit").touch()
    assert settles(lambda: (second.root / "booth.json").exists())
    assert all(not running(pid) for pid in workers)
    (second.root / "exit").touch()
