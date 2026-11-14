"""Nameplates and service lifecycle on disposable benches; no GPU or upstream traffic."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import Mock

import pytest

import machines
from machines import MachineRoom


@pytest.fixture
def floor(tmp_path, monkeypatch):
    for name in ("ComfyUI", "Wan2GP"):
        root = tmp_path / name
        (root / ".venv/bin").mkdir(parents=True)
        (root / ".venv/bin/python").symlink_to(sys.executable)
    (tmp_path / "ComfyUI/main.py").write_text("raise SystemExit(7)\n")
    (tmp_path / "ComfyUI/comfyui_version.py").write_text('__version__ = "0.27.0"\nraise RuntimeError("must not execute")\n')
    (tmp_path / "Wan2GP/wgp.py").write_text('WanGP_version = "12.3"\nraise RuntimeError("must not execute")\n')
    monkeypatch.setattr(machines, "port_open", lambda _port: False)
    return tmp_path


def test_nameplates_read_versions_without_importing_the_machines(floor):
    assert machines.installed(floor, "face")["version"] == "0.27.0"
    assert machines.installed(floor, "stage")["version"] == "12.3"
    assert machines.installed(floor, "stage")["installed"]
    (floor / "Wan2GP/.venv/bin/python").unlink()
    assert not machines.installed(floor, "stage")["installed"]


def test_reads_actual_git_revision_and_tracked_modifications(floor):
    root = floor / "ComfyUI"
    def git(*args):
        return subprocess.run(["git", "-C", str(root), *args], check=True,
                              capture_output=True, text=True).stdout.strip()
    git("init", "-q")
    git("add", "comfyui_version.py")
    git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit", "-qm", "invented")
    name = machines.installed(floor, "face")
    assert name["commit"] == git("rev-parse", "HEAD")
    assert name["modified"] is False  # untracked machine files are not code modifications
    (root / "comfyui_version.py").write_text('__version__ = "edited"\n')
    assert machines.installed(floor, "face")["modified"] is True


def test_reuses_an_answering_service_without_starting_another(floor, monkeypatch):
    room = MachineRoom(floor, floor / "state")
    monkeypatch.setattr(room, "face_answers", lambda: True)
    spawn = Mock(side_effect=AssertionError("a lit service must be reused"))
    monkeypatch.setattr(machines.subprocess, "Popen", spawn)
    room._start_face()
    assert room.face["state"] == "ready"
    spawn.assert_not_called()


def test_refuses_a_stranger_instead_of_spawning_or_killing_it(floor, monkeypatch):
    room = MachineRoom(floor, floor / "state")
    monkeypatch.setattr(room, "face_answers", lambda: False)
    monkeypatch.setattr(machines, "port_open", lambda _port: True)
    spawn = Mock(side_effect=AssertionError("must leave the port alone"))
    monkeypatch.setattr(machines.subprocess, "Popen", spawn)
    room._start_face()
    assert room.face["state"] == "failed"
    assert "Port 8188 answers" in room.face["message"]
    assert "before stopping anything" in room.face["message"]


def test_reports_a_real_child_crash_and_keeps_its_log(floor, monkeypatch):
    (floor / "ComfyUI/main.py").write_text('print("invented missing dependency", flush=True)\nraise SystemExit(7)\n')
    room = MachineRoom(floor, floor / "state", start_wait=3)
    monkeypatch.setattr(room, "face_answers", lambda: False)
    room._start_face()
    assert room.face["state"] == "failed"
    assert "exited (7)" in room.face["message"]
    assert "invented missing dependency" in (room.state / "face-shop.log").read_text()


def test_slow_child_retains_start_lock_across_booth_restarts_and_can_be_reused(floor, monkeypatch):
    ready = floor / "ready"
    count = floor / "starts"
    (floor / "ComfyUI/main.py").write_text(
        f'from pathlib import Path\nimport time\n'
        f'with Path({str(count)!r}).open("a") as f: f.write("start\\n")\n'
        'while True: time.sleep(0.1)\n')
    rooms = [MachineRoom(floor, floor / "state", start_wait=0.2) for _ in range(2)]
    for room in rooms:
        monkeypatch.setattr(room, "face_answers", ready.exists)
    def settles(check):
        for _ in range(100):
            if check():
                return True
            time.sleep(0.02)
        return False
    try:
        rooms[0].start_face()
        assert settles(lambda: rooms[0].face["state"] == "waiting")
        assert rooms[0].starting  # even beyond the warning deadline: no late unguarded context
        assert rooms[0].process.poll() is None
        rooms[1].start_face()
        assert settles(lambda: rooms[1].face["state"] == "waiting")
        assert rooms[1].process is None
        assert count.read_text().splitlines() == ["start"]
        ready.touch()
        assert settles(lambda: all(not room.starting for room in rooms))
        assert all(room.face["state"] == "ready" for room in rooms)
        assert count.read_text().splitlines() == ["start"]
    finally:
        ready.touch()
        if rooms[0].process:
            rooms[0].process.terminate()
            rooms[0].process.wait(timeout=3)
        assert settles(lambda: all(not room.starting for room in rooms))


def test_live_service_loss_is_not_reported_ready(floor, monkeypatch):
    room = MachineRoom(floor, floor / "state")
    room.set_face("ready", "was answering")
    monkeypatch.setattr(room, "face_answers", lambda: False)
    snapshot = room.snapshot()
    assert snapshot["machines"]["face"]["state"] == "unreachable"
    assert snapshot["machines"]["stage"]["state"] == "on-demand"
    assert snapshot["machines"]["face"]["update"]["state"] == "unchecked"


@pytest.mark.parametrize("status, expected", [("ahead", "available"), ("behind", "ahead"),
                                               ("diverged", "diverged"), ("identical", "current")])
def test_upstream_comparison_does_not_confuse_difference_with_an_upgrade(monkeypatch, status, expected):
    local, latest = "a" * 40, "b" * 40
    replies = iter([json.dumps([{"sha": latest}]), '__version__ = "0.45.0"', json.dumps({"status": status})])
    urls = []
    def upstream(url):
        urls.append(url)
        return next(replies)
    monkeypatch.setattr(machines, "read_upstream", upstream)
    result = machines.check_upstream("face", {"commit": local})
    assert result["state"] == expected
    assert result["version"] == "0.45.0"
    assert result["installed_commit"] == local
    assert all(url.startswith(("https://api.github.com/", "https://raw.githubusercontent.com/")) for url in urls)
    assert f"/{latest}/comfyui_version.py" in urls[1]  # version belongs to the checked revision
    assert urls[2].endswith("?per_page=1&page=2")  # keep large file patches off the wire


def test_failed_update_check_stays_unknown(monkeypatch):
    def offline(_url):
        raise OSError("invented offline")
    monkeypatch.setattr(machines, "read_upstream", offline)
    result = machines.check_upstream("stage", {"commit": "a" * 40})
    assert result["state"] == "unknown"
    assert "invented offline" in result["error"]


def test_snapshot_invalidates_check_if_installed_revision_changed(floor, monkeypatch):
    room = MachineRoom(floor, floor / "state")
    monkeypatch.setattr(room, "face_answers", lambda: False)
    room.updates["face"] = {"installed_commit": "a" * 40, "state": "current"}
    assert room.snapshot()["machines"]["face"]["update"]["state"] == "unchecked"


def test_empty_upstream_response_is_an_explicit_unknown(monkeypatch):
    monkeypatch.setattr(machines, "read_upstream", lambda _url: "[]")
    result = machines.check_upstream("face", {"commit": "a" * 40})
    assert result["state"] == "unknown"
    assert "error" in result


def test_unexpected_worker_failure_replaces_a_previous_success(floor, monkeypatch):
    room = MachineRoom(floor, floor / "state")
    room.names = {key: {"commit": "a" * 40} for key in machines.ENGINES}
    room.updates = {"face": {"state": "current"}}
    monkeypatch.setattr(room, "nameplates", Mock(side_effect=RuntimeError("invented file failure")))
    room._check_updates()
    assert room.updates["face"]["state"] == "unknown"
    assert "invented file failure" in room.updates["face"]["error"]
    assert not room.checking


def test_nameplate_polling_reuses_a_bounded_local_cache(floor, monkeypatch):
    room = MachineRoom(floor, floor / "state")
    read = Mock(wraps=machines.installed)
    monkeypatch.setattr(machines, "installed", read)
    room.nameplates()
    room.nameplates()
    assert read.call_count == 2  # one scan for each engine, not each heartbeat
    room.names_at -= 31
    room.nameplates()
    assert read.call_count == 4


def test_start_waits_for_an_active_performance_before_launching(floor, monkeypatch):
    room = MachineRoom(floor, floor / "state")
    checks = iter([["stage"], []])
    room.reserve_start = lambda: next(checks)
    room.release_start = Mock()
    monkeypatch.setattr(room, "face_answers", lambda: False)
    room._start_face()  # the disposable child exits7, after the first wait
    assert room.face["state"] == "failed"
    room.release_start.assert_called_once()
