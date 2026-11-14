"""The booth's service hatch under test — the stage door, the traversal
guards, the 404 voice, and the 409 refusals that keep two takes off one GPU.

Everything here drives a REAL ThreadingHTTPServer on an ephemeral port, so
what is asserted is what a browser would actually receive: status line,
headers, body. No GPU and no machines — the file-serving roots are
monkeypatched into tmp_path and every station that would reach for VRAM is
refused before it gets there, which is exactly the code path under test.
"""

import http.client
import json
import threading
from unittest.mock import Mock
from http.server import ThreadingHTTPServer

import pytest

import kiln
import server


@pytest.fixture
def booth(tmp_path, monkeypatch):
    """A booth on an ephemeral port with every root inside tmp_path.

    The archive rooms are real directories with one real file each, so the
    traversal specs can prove the guard refuses the escape while still
    serving the neighbour it is guarding.
    """
    rooms = {}
    for attr, name in (("STATIC", "static"), ("FOOTAGE", "footage"),
                       ("COMFY_OUT", "face-output"), ("WAN_OUT", "stage-output"),
                       ("MM_OUT", "foley-output")):
        room = tmp_path / name
        room.mkdir(parents=True)
        monkeypatch.setattr(server, attr, room)
        rooms[name] = room
    for attr, name in (("KILN_OUT", "kiln-output"), ("PACK_QUEUE", "pack-queue")):
        room = tmp_path / name
        room.mkdir(parents=True)
        monkeypatch.setattr(kiln, attr, room)
        rooms[name] = room

    (rooms["static"] / "index.html").write_text("<title>The Prompter's Box</title>")
    (rooms["footage"] / "crier.png").write_bytes(b"\x89PNG a face the booth guards")
    (rooms["face-output"] / "painting.png").write_bytes(b"\x89PNG a painting")
    (tmp_path / "outside.png").write_bytes(b"\x89PNG the neighbour's business")

    # Idle stations, and no real socket probe for the Wan2GP UI: these specs
    # assert the booth's own refusals, not the bench's port weather.
    monkeypatch.setattr(server, "stage_job", {"state": "idle"})
    monkeypatch.setattr(server, "foley_job", {"state": "idle"})
    monkeypatch.setattr(server, "kiln_job", {"state": "idle"})
    monkeypatch.setattr(server, "port_open", lambda _port: False)
    monkeypatch.setattr(server, "curtain", {"closing": False, "cues": 0})

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.BoothWindow)
    httpd.window_connections = server.window_lifetime(httpd, grace=0.15)
    # poll_interval is the shutdown latency, paid once per spec: the stock
    # 0.5 s turns a 33-spec suite into a 17-second one.
    threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.01},
                     daemon=True).start()
    host = f"127.0.0.1:{httpd.server_address[1]}"

    def knock(method, path, body=None, headers=None):
        conn = http.client.HTTPConnection(host, timeout=5)
        try:
            conn.request(method, path, body, headers or {})
            resp = conn.getresponse()
            raw = resp.read()
            try:
                return resp.status, json.loads(raw)
            except (json.JSONDecodeError, UnicodeDecodeError):
                return resp.status, raw  # a served reel is bytes, not a reply
        finally:
            conn.close()

    knock.host = host
    knock.rooms = rooms
    knock.tmp = tmp_path
    knock.httpd = httpd
    try:
        yield knock
    finally:
        httpd.window_connections.stop()
        httpd.shutdown()
        httpd.server_close()


def cue(booth, path, payload, ctype="application/json", origin=None):
    headers = {"Content-Type": ctype} if ctype else {}
    if origin:
        headers["Origin"] = origin
    return booth("POST", path, json.dumps(payload), headers)


@pytest.mark.parametrize("path, payload", [
    ("/api/forge", {"target": "stage", "idea": "an invented garden"}),
    ("/api/stage/generate", {"model_type": "invented", "prompt": "an invented garden"}),
    ("/api/foley/generate", {"prompt": "an invented bell"}),
    ("/api/kiln/generate", {"subject": "an invented clay pot"}),
])
@pytest.mark.parametrize("free", [None, 2.0])
def test_should_voice_gpu_refusals_without_starting_a_model(booth, monkeypatch, path, payload, free):
    monkeypatch.setattr(server, "stage_playbill", lambda: [
        {"type": "invented", "name": "The invented performer", "kind": "t2v",
         "vram_gb": 18, "loras": []},
    ])
    monkeypatch.setattr(server, "FORGE_PROFILES", {"stage": {}})
    machine = booth.tmp / "invented-python"
    machine.touch()
    monkeypatch.setattr(server, "MM_PY", machine)
    monkeypatch.setattr(server, "loaded_llms", lambda: [])
    monkeypatch.setattr(server, "evict_llms", lambda: [])
    monkeypatch.setattr(server, "ram_available_gb", lambda: 64)
    monkeypatch.setattr(server.night_shift, "shift_status", lambda: {"running": False})
    guard = Mock(return_value=(False, free))
    monkeypatch.setattr(server, "clear_the_set", guard)
    forge = Mock(side_effect=AssertionError("a refused cue must not reach Ollama"))
    spawn = Mock(side_effect=AssertionError("a refused cue must not spawn a machine"))
    monkeypatch.setattr(server, "forge", forge)
    monkeypatch.setattr(server.subprocess, "Popen", spawn)
    status, body = cue(booth, path, payload)
    assert status == 503
    assert "try again" in body["error"]
    assert ("nvidia-smi" if free is None else "2.0 GB free") in body["error"]
    guard.assert_called_once()
    forge.assert_not_called()
    spawn.assert_not_called()
    # Receiving the refusal can precede the handler's finally releasing its lock.
    assert settles(lambda: not any(lock.locked() for lock in
                                   (server.stage_lock, server.foley_lock, server.kiln_lock)))


class TestTheStageDoor:
    """P1-1 — the perimeter. The bind keeps the LAN out; these keep the
    other browser tabs out, which the bind cannot."""

    def test_should_refuse_a_post_that_is_not_marked_as_a_cue_sheet(self, booth):
        # text/plain + a JSON body is a CORS *simple* request: no preflight,
        # no consent, and the damage is the side effect rather than the reply.
        status, body = cue(booth, "/api/rack/discard", {"candidate_id": "x"},
                           ctype="text/plain")
        assert status == 415
        assert "application/json" in body["error"]

    def test_should_refuse_a_post_that_arrives_unmarked(self, booth):
        status, body = cue(booth, "/api/rack/discard", {"candidate_id": "x"}, ctype=None)
        assert status == 415
        assert "unmarked" in body["error"]

    def test_should_read_a_cue_sheet_marked_with_a_charset_parameter(self, booth):
        status, _ = cue(booth, "/api/rack/discard", {"candidate_id": "nobody"},
                        ctype="application/json; charset=utf-8")
        assert status != 415

    def test_should_refuse_a_post_shouted_in_from_another_origin(self, booth):
        status, body = cue(booth, "/api/kiln/generate", {"subject": "a lantern"},
                           origin="http://evil.example")
        assert status == 403
        assert "http://evil.example" in body["error"]
        assert "its own console" in body["error"]

    def test_should_refuse_a_get_shouted_in_from_another_origin(self, booth):
        status, body = booth("GET", "/footage/crier.png",
                             headers={"Origin": "http://evil.example"})
        assert status == 403
        assert "http://evil.example" in body["error"]

    def test_should_admit_a_request_whose_origin_is_the_booths_own(self, booth):
        status, body = booth("GET", "/api/footage",
                             headers={"Origin": f"http://{booth.host}"})
        assert status == 200
        assert body["images"] == ["crier.png"]

    def test_should_admit_the_side_port_booth_because_the_host_decides_the_house(self, booth):
        # verify-sideport.py runs the SAME handler on :7901. A hardcoded
        # :7900 origin check would lock the bench out of its own probe.
        assert booth.host != "127.0.0.1:7900"
        status, _ = booth("GET", "/api/footage", headers={"Origin": f"http://{booth.host}"})
        assert status == 200

    def test_should_admit_a_caller_that_sends_no_origin_at_all(self, booth):
        # curl, the verify probes, and same-origin GETs all arrive bare.
        status, _ = booth("GET", "/api/footage")
        assert status == 200

    def test_should_bind_the_house_interface_and_never_every_interface(self, booth):
        assert server.HOUSE_HOST == "127.0.0.1"
        import inspect
        assert '"0.0.0.0"' not in inspect.getsource(server)


class TestTheArchiveGuards:
    """P1-3 — the boundary between the booth and the footage archive.
    `footage/` is 'personal media... never leaves the building.'"""

    def test_should_serve_a_reel_that_is_genuinely_in_the_archive(self, booth):
        status, body = booth("GET", "/footage/crier.png")
        assert status == 200
        assert body == b"\x89PNG a face the booth guards"

    @pytest.mark.parametrize("room", ["/footage/", "/face-output/", "/stage-output/",
                                      "/foley-output/", "/kiln-output/", "/pack-queue/",
                                      "/static/"])
    def test_should_refuse_a_climb_out_of_every_guarded_room(self, booth, room):
        status, body = booth("GET", f"{room}%2e%2e/outside.png")
        assert status == 404
        assert body["error"] == "That reel is not in the archive."

    def test_should_refuse_an_absolute_path_dressed_as_a_reel_name(self, booth):
        status, body = booth("GET", "/footage//etc/passwd")
        assert status == 404
        assert body["error"] == "That reel is not in the archive."

    def test_should_refuse_a_directory_that_is_not_a_file(self, booth):
        (booth.rooms["footage"] / "reels").mkdir()
        status, _ = booth("GET", "/footage/reels")
        assert status == 404

    def test_should_resolve_a_reel_reference_only_inside_its_own_root(self, booth):
        # resolve_reel touches no request state — the 'stage:'/'footage:'
        # grammar is the whole contract.
        resolve = server.BoothWindow.resolve_reel
        assert resolve(None, "footage:crier.png") == booth.rooms["footage"] / "crier.png"
        assert resolve(None, "footage:../outside.png") is None
        assert resolve(None, "stage:../../outside.png") is None
        assert resolve(None, "footage:") is None
        assert resolve(None, None) is None

    def test_should_refuse_to_cast_a_painting_from_outside_the_rack(self, booth):
        status, body = cue(booth, "/api/stage/cast", {"image": "../outside.png"})
        assert status == 404
        assert body["error"] == "That painting is not hanging on that rack."
        assert not (booth.rooms["footage"] / "outside.png").exists()

    def test_should_cast_a_painting_that_really_hangs_on_the_rack(self, booth):
        status, body = cue(booth, "/api/stage/cast", {"image": "painting.png"})
        assert status == 200
        assert body["cast"] == "painting.png"
        assert (booth.rooms["footage"] / "painting.png").read_bytes() == b"\x89PNG a painting"


class TestTheBoothsVoice:
    """The Error Manifesto at the routing table — a wrong window is answered
    in character, not with a stack trace."""

    def test_should_answer_an_unknown_get_window_in_the_booths_voice(self, booth):
        status, body = booth("GET", "/api/understage/secrets")
        assert status == 404
        assert body["error"] == "The booth has no such window."

    def test_should_answer_an_unknown_post_window_in_the_booths_voice(self, booth):
        status, body = cue(booth, "/api/stage/detonate", {})
        assert status == 404
        assert body["error"] == "The booth has no such window."

    def test_should_refuse_a_cue_sheet_that_is_not_valid_json(self, booth):
        status, body = booth("POST", "/api/forge", "{not json",
                             {"Content-Type": "application/json"})
        assert status == 400
        assert body["error"] == "The cue sheet is not valid JSON."

    def test_should_serve_the_console_at_the_root_window(self, booth):
        status, body = booth("GET", "/")
        assert status == 200
        assert b"The Prompter's Box" in body


class TestTheOnePerformanceStage:
    """The 409s — one GPU, one performance. Every refusal here fires BEFORE
    any station reaches for VRAM, which is why the suite needs no hardware."""

    def test_should_refuse_a_firing_while_the_stage_is_mid_performance(self, booth, monkeypatch):
        monkeypatch.setattr(server, "stage_job", {"state": "running"})
        status, body = cue(booth, "/api/kiln/generate", {"subject": "a lantern"})
        assert status == 409
        assert "two masters" in body["error"]

    def test_should_refuse_a_firing_while_the_foley_booth_is_mid_take(self, booth, monkeypatch):
        monkeypatch.setattr(server, "foley_job", {"state": "running"})
        status, body = cue(booth, "/api/kiln/generate", {"subject": "a lantern"})
        assert status == 409
        assert "Foley Booth is mid-take" in body["error"]

    def test_should_refuse_a_firing_while_the_full_ui_holds_the_stage(self, booth, monkeypatch):
        monkeypatch.setattr(server, "port_open", lambda _port: True)
        status, body = cue(booth, "/api/kiln/generate", {"subject": "a lantern"})
        assert status == 409
        assert ":7860" in body["error"]

    def test_should_refuse_a_firing_while_the_night_shift_works_a_row(self, booth, monkeypatch):
        monkeypatch.setattr(server.night_shift, "shift_status",
                            lambda: {"running": True, "row_id": "row-1",
                                     "subject": "a cart", "started": None})
        status, body = cue(booth, "/api/kiln/generate", {"subject": "a lantern"})
        assert status == 409
        assert "one order at a time" in body["error"]

    def test_should_refuse_a_stage_take_while_the_full_ui_holds_the_gpu(self, booth, monkeypatch):
        monkeypatch.setattr(server, "port_open", lambda _port: True)
        monkeypatch.setattr(server, "stage_playbill", lambda: [
            {"type": "ti2v_2_2", "name": "The 5B", "kind": "t2v", "vram_gb": 18,
             "resolution": "704x1280", "video_length": 41, "steps": 30,
             "guidance": 5, "loras": [], "lora_shelf": "wan_5B", "note": "", "recipe": {}},
        ])
        status, body = cue(booth, "/api/stage/generate",
                           {"prompt": "the crier swings the bell", "model_type": "ti2v_2_2"})
        assert status == 409
        assert "cannot share the GPU" in body["error"]

    def test_should_refuse_a_refire_of_a_candidate_that_is_not_on_the_rack(self, booth):
        status, body = cue(booth, "/api/rack/refire", {"candidate_id": "ghost"})
        assert status == 404
        assert "No candidate 'ghost' is curing on the rack." == body["error"]

    def test_should_name_the_empty_subject_before_it_ever_reaches_the_kiln(self, booth):
        status, body = cue(booth, "/api/kiln/generate", {"subject": "   "})
        assert status == 400
        assert "empty subject" in body["error"]


def fake_comfy(stats=None, queue=None):
    """A stand-in for http_json: answers /system_stats and /queue like the
    real ComfyUI, or refuses like a dark one (stats/queue None → OSError)."""
    def fake(url, payload=None, timeout=10):
        if url.endswith("/system_stats"):
            if stats is None:
                raise OSError("dark")
            return stats
        if url.endswith("/queue"):
            if queue is None:
                raise OSError("dark")
            return queue
        raise OSError(f"unexpected probe: {url}")
    return fake


class TestTheCallboardTruth:
    """Chaos #00085 detonations 1+2 — the /queue probe that lets the Face
    Shop plate go live, and the dimmer's nvidia-smi driver fallback."""

    STATS = {"devices": [{"vram_free": 6e9, "vram_total": 24e9}]}

    @pytest.fixture(autouse=True)
    def _quiet_floor(self, monkeypatch):
        monkeypatch.setattr(server, "loaded_llms", lambda: None)
        monkeypatch.setattr(server, "gpu_vram_gb", lambda: None)

    def test_should_report_a_running_paint_so_the_face_plate_can_go_live(self, booth, monkeypatch):
        monkeypatch.setattr(server, "http_json",
                            fake_comfy(self.STATS, {"queue_running": [["job"]], "queue_pending": []}))
        status, body = booth("GET", "/api/status")
        assert status == 200
        assert body["face_shop"] == {"up": True, "vram_free_gb": 6.0,
                                     "vram_total_gb": 24.0, "painting": True}

    def test_should_read_not_painting_when_the_queue_is_empty(self, booth, monkeypatch):
        monkeypatch.setattr(server, "http_json",
                            fake_comfy(self.STATS, {"queue_running": [], "queue_pending": []}))
        _, body = booth("GET", "/api/status")
        assert body["face_shop"]["painting"] is False

    def test_should_never_fake_a_performance_when_the_queue_probe_fails(self, booth, monkeypatch):
        monkeypatch.setattr(server, "http_json", fake_comfy(self.STATS, queue=None))
        _, body = booth("GET", "/api/status")
        assert body["face_shop"]["up"] is True
        assert body["face_shop"]["painting"] is False

    def test_should_fall_back_to_driver_vram_when_the_face_shop_is_dark(self, booth, monkeypatch):
        monkeypatch.setattr(server, "http_json", fake_comfy(stats=None))
        monkeypatch.setattr(server, "gpu_vram_gb", lambda: (20.42, 31.84))
        _, body = booth("GET", "/api/status")
        assert body["face_shop"] == {"up": False}
        assert body["gpu"] == {"vram_free_gb": 20.4, "vram_total_gb": 31.8}

    def test_should_leave_the_meter_dark_only_when_the_driver_is_silent(self, booth, monkeypatch):
        monkeypatch.setattr(server, "http_json", fake_comfy(stats=None))
        _, body = booth("GET", "/api/status")
        assert body["gpu"] is None


class TestThePinboardWindows:
    """#08 — the Pinboard over HTTP: the same knock the front's store makes.
    The grammar itself is specced in test_pins.py; these prove the windows
    speak it with the right status lines."""

    @pytest.fixture(autouse=True)
    def sandboxed_board(self, booth, monkeypatch):
        import pins
        monkeypatch.setattr(pins, "PINS_FILE", booth.tmp / "pinned-recipes.json")

    CARD = {"name": "Spoked Vehicle", "room": "kiln", "source": "kiln-test-0001",
            "recipe": {"octree": 224, "threshold": 0.4, "seed": 7}}

    def test_should_hang_a_pin_and_list_it_through_the_window(self, booth):
        status, reply = cue(booth, "/api/pins/pin", self.CARD)
        assert status == 200
        assert reply["pin"]["name"] == "Spoked Vehicle"
        status, reply = booth("GET", "/api/pins")
        assert status == 200
        assert [p["name"] for p in reply["pins"]] == ["Spoked Vehicle"]

    def test_should_voice_a_grammar_refusal_as_a_400(self, booth):
        status, reply = cue(booth, "/api/pins/pin", {**self.CARD, "name": " "})
        assert status == 400
        assert "name the pin" in reply["error"]

    def test_should_404_an_unpin_of_a_ghost(self, booth):
        status, reply = cue(booth, "/api/pins/unpin", {"pin_id": "pin-deadbeef"})
        assert status == 404
        assert "already be unpinned" in reply["error"]

    def test_should_unpin_through_the_window(self, booth):
        _, reply = cue(booth, "/api/pins/pin", self.CARD)
        status, _ = cue(booth, "/api/pins/unpin", {"pin_id": reply["pin"]["id"]})
        assert status == 200
        assert booth("GET", "/api/pins")[1]["pins"] == []


class TestBringYourOwnStill:
    """The shelf's own stage door — a still from the browser lands in
    footage/ through the SAME JSON door as every other cue, identified by
    its bytes, named safely, never overwriting what already hangs there."""

    PNG = b"\x89PNG\r\n\x1a\n" + b"a sitter the investor brought"
    JPG = b"\xff\xd8\xff\xe0" + b"a jpeg sitter"
    WEBP = b"RIFF\x10\x00\x00\x00WEBPVP8 " + b"a webp sitter"

    @staticmethod
    def b64(data):
        import base64
        return base64.b64encode(data).decode()

    def test_should_shelve_a_png_and_list_it_on_the_footage_shelf(self, booth):
        status, body = cue(booth, "/api/footage/upload",
                           {"name": "my-sitter.png", "data": self.b64(self.PNG)})
        assert status == 200
        assert body == {"shelved": "my-sitter.png", "bytes": len(self.PNG)}
        assert (booth.rooms["footage"] / "my-sitter.png").read_bytes() == self.PNG
        _, listing = booth("GET", "/api/footage")
        assert "my-sitter.png" in listing["images"]

    def test_should_read_a_data_url_the_way_a_filereader_hands_it_over(self, booth):
        status, body = cue(booth, "/api/footage/upload",
                           {"name": "reader.png", "data": f"data:image/png;base64,{self.b64(self.PNG)}"})
        assert status == 200
        assert body["shelved"] == "reader.png"

    @pytest.mark.parametrize("claimed,data,expected", [
        ("photo.jpeg", JPG, "photo.jpg"),
        ("photo.webp", WEBP, "photo.webp"),
        ("lying.png", JPG, "lying.jpg"),  # the bytes name the extension, not the browser
    ])
    def test_should_name_the_still_by_what_its_bytes_are(self, booth, claimed, data, expected):
        status, body = cue(booth, "/api/footage/upload", {"name": claimed, "data": self.b64(data)})
        assert status == 200
        assert body["shelved"] == expected

    def test_should_flatten_a_name_that_tries_to_climb_out_of_the_shelf(self, booth):
        status, body = cue(booth, "/api/footage/upload",
                           {"name": "../../outside.png", "data": self.b64(self.PNG)})
        assert status == 200
        assert body["shelved"] == "outside.png"
        assert (booth.rooms["footage"] / "outside.png").exists()
        assert booth.tmp.joinpath("outside.png").read_bytes() == b"\x89PNG the neighbour's business"

    def test_should_tame_a_wild_name_and_fall_back_to_still_when_nothing_is_left(self, booth):
        status, body = cue(booth, "/api/footage/upload",
                           {"name": "C:\\Users\\me\\my photo (1)!.PNG", "data": self.b64(self.PNG)})
        assert status == 200
        assert body["shelved"] == "my-photo-1.png"
        status, body = cue(booth, "/api/footage/upload", {"name": "???", "data": self.b64(self.PNG)})
        assert body["shelved"] == "still.png"

    def test_should_never_overwrite_a_still_that_already_hangs_there(self, booth):
        status, body = cue(booth, "/api/footage/upload",
                           {"name": "crier.png", "data": self.b64(self.PNG)})
        assert status == 200
        assert body["shelved"] == "crier-2.png"
        assert (booth.rooms["footage"] / "crier.png").read_bytes() == b"\x89PNG a face the booth guards"
        _, body = cue(booth, "/api/footage/upload", {"name": "crier.png", "data": self.b64(self.PNG)})
        assert body["shelved"] == "crier-3.png"

    def test_should_refuse_a_file_that_is_not_a_still(self, booth):
        status, body = cue(booth, "/api/footage/upload",
                           {"name": "page.png", "data": self.b64(b"<html>not a still</html>")})
        assert status == 415
        assert "PNG, JPEG, or WebP" in body["error"]
        assert not (booth.rooms["footage"] / "page.png").exists()

    def test_should_refuse_an_empty_or_garbled_upload(self, booth):
        status, body = cue(booth, "/api/footage/upload", {"name": "void.png", "data": ""})
        assert status == 400
        assert "Nothing arrived" in body["error"]
        status, body = cue(booth, "/api/footage/upload", {"name": "void.png", "data": "not base64!!"})
        assert status == 400
        assert "garbled" in body["error"]

    def test_should_refuse_a_still_heavier_than_the_shelf_can_hold(self, booth, monkeypatch):
        monkeypatch.setattr(server, "STILL_CEILING_BYTES", 16)
        status, body = cue(booth, "/api/footage/upload",
                           {"name": "heavy.png", "data": self.b64(self.PNG)})
        assert status == 413
        assert "shelf takes up to" in body["error"]

    def test_should_leave_no_torn_still_behind(self, booth):
        cue(booth, "/api/footage/upload", {"name": "whole.png", "data": self.b64(self.PNG)})
        assert [p.name for p in booth.rooms["footage"].glob(".*.part")] == []

    def test_should_walk_through_the_same_stage_door_as_every_other_cue(self, booth):
        status, _ = cue(booth, "/api/footage/upload",
                        {"name": "x.png", "data": self.b64(self.PNG)}, origin="http://evil.example")
        assert status == 403
        status, _ = cue(booth, "/api/footage/upload",
                        {"name": "x.png", "data": self.b64(self.PNG)}, ctype="text/plain")
        assert status == 415
        assert not (booth.rooms["footage"] / "x.png").exists()


class TestTheBin:
    """Binning a take — one file, one room, behind the front's confirm; the
    booth still refuses every climb, every directory, every room that keeps
    its own audit trail."""

    def test_should_bin_a_painting_from_the_face_rack(self, booth):
        status, body = cue(booth, "/api/take/discard", {"room": "face", "name": "painting.png"})
        assert status == 200
        assert body == {"binned": "painting.png", "room": "face"}
        assert not (booth.rooms["face-output"] / "painting.png").exists()

    def test_should_bin_a_still_the_investor_shelved_in_footage(self, booth):
        status, body = cue(booth, "/api/take/discard", {"room": "footage", "name": "crier.png"})
        assert status == 200
        assert body["binned"] == "crier.png"
        _, listing = booth("GET", "/api/footage")
        assert listing["images"] == []

    def test_should_bin_a_foley_score_by_its_path_inside_the_room(self, booth):
        reel = booth.rooms["foley-output"] / "2026-08" / "toll.flac"
        reel.parent.mkdir()
        reel.write_bytes(b"fLaC a toll")
        status, body = cue(booth, "/api/take/discard", {"room": "foley", "name": "2026-08/toll.flac"})
        assert status == 200
        assert body["binned"] == "2026-08/toll.flac"
        assert not reel.exists()
        assert reel.parent.exists()  # only the file goes, never its room

    @pytest.mark.parametrize("name", ["../outside.png", "../../outside.png", "/etc/passwd", "", "reels"])
    def test_should_refuse_every_climb_directory_and_blank(self, booth, name):
        (booth.rooms["footage"] / "reels").mkdir(exist_ok=True)
        status, body = cue(booth, "/api/take/discard", {"room": "footage", "name": name})
        assert status == 404
        assert body["error"] == "That take is not hanging in that room — nothing to bin."
        assert booth.tmp.joinpath("outside.png").exists()
        assert (booth.rooms["footage"] / "crier.png").exists()

    @pytest.mark.parametrize("room", ["kiln", "pack-queue", "static", "", "../footage"])
    def test_should_refuse_rooms_that_are_not_on_the_bin_list(self, booth, room):
        status, body = cue(booth, "/api/take/discard", {"room": room, "name": "index.html"})
        assert status == 404
        assert "only face, stage, foley, or footage" in body["error"]
        assert (booth.rooms["static"] / "index.html").exists()

    def test_should_walk_through_the_same_stage_door_as_every_other_cue(self, booth):
        status, _ = cue(booth, "/api/take/discard", {"room": "face", "name": "painting.png"},
                        origin="http://evil.example")
        assert status == 403
        status, _ = cue(booth, "/api/take/discard", {"room": "face", "name": "painting.png"},
                        ctype="text/plain")
        assert status == 415
        assert (booth.rooms["face-output"] / "painting.png").exists()


class TestCharacterHandoffs:
    def test_same_named_results_never_replace_an_existing_character(self, booth):
        original = booth.rooms['footage'] / 'painting.png'
        original.write_bytes(b'original character')
        status, reply = cue(booth, '/api/stage/cast', {'image': 'painting.png'})
        assert status == 200
        assert reply['cast'] == 'painting-2.png'
        assert original.read_bytes() == b'original character'
        assert (booth.rooms['footage'] / reply['cast']).read_bytes() == b'\x89PNG a painting'
        # Selecting the same version again reuses its complete, identical copy.
        status, again = cue(booth, '/api/stage/cast', {'image': 'painting.png'})
        assert status == 200
        assert again['cast'] == reply['cast']
        assert not list(booth.rooms['footage'].glob('*.part'))

    def test_two_engines_can_hand_over_distinct_same_named_stills(self, booth):
        (booth.rooms['stage-output'] / 'painting.png').write_bytes(b'\x89PNG the other painter')
        _, face = cue(booth, '/api/stage/cast', {'image': 'painting.png'})
        _, stage = cue(booth, '/api/stage/cast', {'image': 'painting.png', 'from': 'stage'})
        assert face['cast'] != stage['cast']
        assert (booth.rooms['footage'] / face['cast']).read_bytes() == b'\x89PNG a painting'
        assert (booth.rooms['footage'] / stage['cast']).read_bytes() == b'\x89PNG the other painter'

    def test_an_upload_cannot_overwrite_a_cast_that_wins_the_naming_race(self, booth, monkeypatch):
        def stale_upload_name(_claimed, _ext):
            # The upload chose this free name, but a casting request published
            # a character before the upload could publish its own bytes.
            assert server.shelve_cast(booth.rooms['face-output'] / 'painting.png') == 'painting.png'
            return 'painting.png'
        monkeypatch.setattr(server, 'shelf_name', stale_upload_name)
        data = TestBringYourOwnStill.PNG
        status, upload = cue(booth, '/api/footage/upload', {'name': 'painting.png', 'data': TestBringYourOwnStill.b64(data)})
        assert status == 200
        assert upload['shelved'] == 'painting-2.png'
        assert (booth.rooms['footage'] / 'painting.png').read_bytes() == b'\x89PNG a painting'
        assert (booth.rooms['footage'] / upload['shelved']).read_bytes() == data


class TestFaceJobRecovery:
    """A queue/history loss must release the saved bench, not paint forever."""

    @pytest.mark.parametrize('queue_key', ['queue_running', 'queue_pending'])
    def test_a_job_on_either_queue_is_still_painting(self, booth, monkeypatch, queue_key):
        def comfy(url, timeout=5):
            if url.endswith('/queue'):
                return {queue_key: [[3, 'p1', {}, {}]], 'other': []}
            return {}
        monkeypatch.setattr(server, 'http_json', comfy)
        assert booth('GET', '/api/face/result/p1') == (200, {'state': 'painting'})

    def test_a_job_missing_from_queue_and_history_is_lost(self, booth, monkeypatch):
        monkeypatch.setattr(server, 'http_json', lambda url, timeout=5: {})
        assert booth('GET', '/api/face/result/p1') == (200, {'state': 'lost'})

    def test_completion_between_history_and_queue_is_not_reported_as_lost(self, booth, monkeypatch):
        reads = 0
        def comfy(url, timeout=5):
            nonlocal reads
            if url.endswith('/queue'):
                return {'queue_running': [], 'queue_pending': []}
            reads += 1
            return {} if reads == 1 else {'p1': {'status': {'status_str': 'success'}, 'outputs': {'save': {'images': [{'filename': 'landed.png'}]}}}}
        monkeypatch.setattr(server, 'http_json', comfy)
        assert booth('GET', '/api/face/result/p1') == (200, {'state': 'done', 'images': ['landed.png']})
        assert reads == 2

    def test_an_unavailable_queue_is_a_retryable_failure_not_a_lost_job(self, booth, monkeypatch):
        def comfy(url, timeout=5):
            if url.endswith('/queue'):
                raise OSError('dark')
            return {}
        monkeypatch.setattr(server, 'http_json', comfy)
        status, reply = booth('GET', '/api/face/result/p1')
        assert status == 502
        assert 'not answering' in reply['error']

    def test_cast_and_uploaded_stills_keep_ordinary_shelf_permissions(self, booth):
        import stat
        _, cast = cue(booth, '/api/stage/cast', {'image': 'painting.png'})
        _, uploaded = cue(booth, '/api/footage/upload', {'name': 'brought.png', 'data': TestBringYourOwnStill.b64(TestBringYourOwnStill.PNG)})
        for name in (cast['cast'], uploaded['shelved']):
            assert stat.S_IMODE((booth.rooms['footage'] / name).stat().st_mode) == 0o644


class TestTheBoothsNameplate:
    """`/api/booth` — what the `workshop` launcher asks before it reuses a
    listener on :7900 or stops one. Cheap, local, and never a machine probe."""

    def test_should_name_the_house_and_its_process_with_nothing_on_stage(self, booth):
        status, body = booth("GET", "/api/booth")
        assert status == 200
        assert body["booth"] == "the-prompters-box"
        assert body["pid"] == server.os.getpid()
        assert body["busy"] == []

    @pytest.mark.parametrize("ledger,act", [("stage_job", "stage"), ("foley_job", "foley"),
                                            ("kiln_job", "kiln")])
    def test_should_name_each_act_still_running(self, booth, monkeypatch, ledger, act):
        monkeypatch.setattr(server, ledger, {"state": "running"})
        assert booth("GET", "/api/booth")[1]["busy"] == [act]

    def test_should_count_a_night_shift_working_a_row(self, booth, monkeypatch):
        monkeypatch.setattr(server.night_shift, "shift_status",
                            lambda: {"running": True, "row_id": "row-1",
                                     "subject": "a cart", "started": None})
        assert booth("GET", "/api/booth")[1]["busy"] == ["night_shift"]

    def test_should_never_count_a_take_that_has_settled(self, booth, monkeypatch):
        monkeypatch.setattr(server, "stage_job", {"state": "done"})
        monkeypatch.setattr(server, "kiln_job", {"state": "failed"})
        assert booth("GET", "/api/booth")[1]["busy"] == []

    def test_should_never_reach_for_a_machine_to_answer(self, booth, monkeypatch):
        def no_machines(*_args, **_kwargs):
            raise AssertionError("the nameplate reached for a machine")

        monkeypatch.setattr(server, "http_json", no_machines)
        monkeypatch.setattr(server, "gpu_vram_gb", no_machines)
        monkeypatch.setattr(server, "loaded_llms", no_machines)
        assert booth("GET", "/api/booth")[0] == 200


def settles(check, within_s=2.0):
    """The booth writes its reply before the handler's finally lets go of the cue, so a
    client holding the reply can be a moment early. Wait, bounded, for the count to settle."""
    deadline = threading.Event()
    for _ in range(int(within_s / 0.01)):
        if check():
            return True
        deadline.wait(0.01)
    return check()


def port_answers(booth):
    try:
        booth("GET", "/api/booth")
        return True
    except OSError:
        return False


def this_booth(booth):
    """The close names the booth it checked, as ./workshop --stop does."""
    return {"pid": booth("GET", "/api/booth")[1]["pid"], "bench": server.os.getcwd()}


class TestTheCurtain:
    """Closing the booth is decided under the same lock that admits a cue, so a take
    can never be accepted and then lost to `./workshop --stop` (PR #36 review)."""

    def test_should_close_an_idle_booth_and_stop_answering(self, booth):
        status, body = cue(booth, "/api/booth/close", this_booth(booth))
        assert status == 202
        assert body == {"closing": True, "busy": []}
        assert server.curtain["closing"] is True  # every cue from here on is refused
        for _ in range(50):
            try:
                booth("GET", "/api/booth")
            except OSError:
                break
            threading.Event().wait(0.05)
        else:
            pytest.fail("the booth kept answering after it closed")

    @pytest.mark.parametrize("ledger,act", [("stage_job", "stage"), ("kiln_job", "kiln")])
    def test_should_refuse_to_close_mid_take_and_name_it(self, booth, monkeypatch, ledger, act):
        monkeypatch.setattr(server, ledger, {"state": "running"})
        status, body = cue(booth, "/api/booth/close", this_booth(booth))
        assert status == 409
        assert body["busy"] == [act]
        assert server.curtain["closing"] is False
        assert booth("GET", "/api/booth")[0] == 200

    def test_should_count_a_cue_still_clearing_the_gpu_as_on_stage(self, booth, monkeypatch):
        """The gap the Heretic found: a station holds its lock while it clears the GPU,
        before its ledger says running. Its cue is on stage the whole time."""
        clearing = threading.Event()
        release = threading.Event()

        def slow_clear(**_kw):
            clearing.set()
            release.wait(5)
            return False, 0.0  # a known-low meter; the unknown-meter refusal is PW-2's, not this spec's

        monkeypatch.setattr(server, "evict_llms", lambda: [])
        monkeypatch.setattr(server, "clear_the_set", slow_clear)
        answers = {}
        firing = threading.Thread(target=lambda: answers.update(
            kiln=cue(booth, "/api/kiln/generate", {"subject": "an invented lantern"})))
        firing.start()
        assert clearing.wait(5)

        assert booth("GET", "/api/booth")[1]["busy"] == ["cue"]
        status, body = cue(booth, "/api/booth/close", this_booth(booth))
        assert status == 409
        assert body["busy"] == ["cue"]

        release.set()
        firing.join(5)
        assert answers["kiln"][0] == 503
        assert settles(lambda: booth("GET", "/api/booth")[1]["busy"] == [])

    def test_should_refuse_a_new_cue_once_the_curtain_is_closing(self, booth, monkeypatch):
        monkeypatch.setattr(server, "curtain", {"closing": True, "cues": 0})
        status, body = cue(booth, "/api/kiln/generate", {"subject": "an invented lantern"})
        assert status == 503
        assert "closing for the night" in body["error"]
        assert server.curtain["cues"] == 0

    def test_should_let_go_of_a_cue_that_failed(self, booth):
        status, _ = booth("POST", "/api/kiln/generate", "not json", {"Content-Type": "application/json"})
        assert status == 400
        assert settles(lambda: server.curtain["cues"] == 0)

    def test_should_take_the_close_only_through_the_stage_door(self, booth):
        status, _ = cue(booth, "/api/booth/close", this_booth(booth), origin="http://evil.example")
        assert status == 403
        status, _ = cue(booth, "/api/booth/close", this_booth(booth), ctype="text/plain")
        assert status == 415
        assert server.curtain["closing"] is False

    @pytest.mark.parametrize("swap", [
        lambda named: {},
        lambda named: {**named, "pid": named["pid"] + 1},  # another process, this bench
        lambda named: {**named, "bench": "/elsewhere/prompter-box"},  # this process, another bench
        lambda named: {"pid": named["pid"]},
        lambda named: "not a dict",
    ], ids=["nothing named", "another process", "another bench", "no bench", "not a dict"])
    def test_should_refuse_a_close_meant_for_another_booth(self, booth, swap):
        """F4: between the launcher's check and its close, the port can change hands."""
        asked = swap(this_booth(booth))
        status, body = cue(booth, "/api/booth/close", asked)
        assert status == 412
        assert "not the booth that was checked" in body["error"]
        assert server.curtain["closing"] is False
        assert booth("GET", "/api/booth")[0] == 200

    def test_should_go_dark_even_when_the_caller_hangs_up_before_the_answer(self, booth, monkeypatch):
        """F5: a committed close must reach shutdown even if its reply cannot be written."""
        named = this_booth(booth)

        def hung_up(self, obj, status=200):
            if status == 202:
                raise BrokenPipeError("the caller hung up")
            return original(self, obj, status)

        original = server.BoothWindow.reply
        monkeypatch.setattr(server.BoothWindow, "reply", hung_up)
        try:
            cue(booth, "/api/booth/close", named)
        except OSError:
            pass
        assert server.curtain["closing"] is True
        assert settles(lambda: not port_answers(booth), within_s=3)


class TestMachineNameplates:
    def test_reads_names_without_starting_or_checking_upstream(self, booth, monkeypatch):
        room = Mock()
        room.snapshot.return_value = {"machines": {"face": {"version": "invented"}}, "checking": False}
        monkeypatch.setattr(server, "machine_room", room)
        status, payload = booth("GET", "/api/machines")
        assert status == 200
        assert payload["machines"]["face"]["version"] == "invented"
        room.start_face.assert_not_called()
        room.check_updates.assert_not_called()

    @pytest.mark.parametrize("path, method", [("start-face", "start_face"), ("check-updates", "check_updates")])
    def test_actions_use_the_existing_json_and_origin_door(self, booth, monkeypatch, path, method):
        room = Mock()
        monkeypatch.setattr(server, "machine_room", room)
        endpoint = f"/api/machines/{path}"
        assert cue(booth, endpoint, {}, origin="http://elsewhere.example")[0] == 403
        assert cue(booth, endpoint, {}, ctype="text/plain")[0] == 415
        getattr(room, method).assert_not_called()
        assert cue(booth, endpoint, {})[0] == 202
        getattr(room, method).assert_called_once()

    @pytest.mark.parametrize("source, performers, ready", [(False, True, False), (True, False, False), (True, True, True)])
    def test_stage_readiness_needs_the_engine_and_performers(self, booth, monkeypatch, source, performers, ready):
        import sys
        root = booth.tmp / "wan"
        root.mkdir()
        interpreter = root / "python"
        interpreter.symlink_to(sys.executable)
        if source:
            (root / "wgp.py").touch()
        monkeypatch.setattr(server, "WAN_DIR", root)
        monkeypatch.setattr(server, "WAN_PY", interpreter)
        monkeypatch.setattr(server, "stage_playbill", lambda: [{}] if performers else [])
        monkeypatch.setattr(server, "loaded_llms", lambda: [])
        monkeypatch.setattr(server, "http_json", Mock(side_effect=OSError("fixture service is dark")))
        monkeypatch.setattr(server, "gpu_vram_gb", lambda: None)
        status, payload = booth("GET", "/api/status")
        assert status == 200
        assert payload["stage"] == {"installed": source, "ready": ready}


class TestFaceStartupAdmission:
    @pytest.mark.parametrize("act", ["stage", "foley", "kiln", "cue", "night_shift"])
    def test_start_reservation_waits_for_every_existing_act(self, booth, monkeypatch, act):
        if act in ("stage", "foley", "kiln"):
            monkeypatch.setattr(server, act + "_job", {"state": "running"})
        elif act == "cue":
            server.curtain["cues"] = 1
        else:
            monkeypatch.setattr(server.night_shift, "shift_status", lambda: {"running": True})
        assert act in server.reserve_face_start()
        assert not server.curtain.get("face_startup")

    @pytest.mark.parametrize("path", ["/api/forge", "/api/face/generate", "/api/stage/generate", "/api/foley/generate",
                                      "/api/kiln/generate", "/api/rack/refire", "/api/turntable/run", "/api/queue/start"])
    def test_model_cues_cannot_enter_the_startup_reservation(self, booth, monkeypatch, path):
        monkeypatch.setattr(server.night_shift, "shift_status", lambda: {"running": False})
        assert server.reserve_face_start() == []
        try:
            status, body = cue(booth, path, {})
            assert status == 409
            assert "Face Shop is still starting" in body["error"]
            assert not server.stations_clear()
            assert server.start_night_shift()[0] is False
            # Reading and archiving stay available, and the close cannot abandon startup.
            assert booth("GET", "/api/booth")[1]["busy"] == ["face_startup"]
            assert cue(booth, "/api/booth/close", this_booth(booth))[0] == 409
        finally:
            server.release_face_start()
        assert "face_startup" not in booth("GET", "/api/booth")[1]["busy"]

    def test_closed_booth_cannot_reserve_a_new_start(self, booth):
        server.curtain["closing"] = True
        assert server.reserve_face_start() == ["closing"]


def open_app_window(booth):
    connection = http.client.HTTPConnection(booth.host, timeout=5)
    connection.request("GET", "/api/booth/window")
    response = connection.getresponse()
    assert response.status == 200
    assert response.getheader("Content-Type") == "text/event-stream"
    assert response.readline() == b"retry: 1000\n"
    assert response.readline() == b"data: connected\n"
    assert response.readline() == b"\n"
    return connection, response


def test_last_window_closure_closes_even_an_active_booth(booth, monkeypatch):
    monkeypatch.setattr(server, "stage_job", {"state": "running"})
    connection, response = open_app_window(booth)
    assert booth("GET", "/api/booth")[1]["windows"] == 1
    response.close()
    connection.close()
    assert settles(lambda: server.curtain["closing"], within_s=4)
    assert settles(lambda: not port_answers(booth), within_s=3)


def test_a_refresh_keeps_the_booth_alive_until_the_replacement_window_closes(booth):
    import time
    first, response = open_app_window(booth)
    response.close()
    first.close()
    replacement, response = open_app_window(booth)
    time.sleep(1.2)
    assert server.curtain["closing"] is False
    assert booth("GET", "/api/booth")[1]["windows"] == 1
    response.close()
    replacement.close()
    assert settles(lambda: server.curtain["closing"], within_s=4)


def test_another_site_cannot_join_the_window_lifetime(booth):
    status, _ = booth("GET", "/api/booth/window", headers={"Origin": "http://elsewhere.example"})
    assert status == 403
    assert booth.httpd.window_connections.count() == 0


@pytest.mark.parametrize("queue", [
    {"queue_running": [[0, "painting"]], "queue_pending": []},
    {"queue_running": [], "queue_pending": [[0, "painting"]]},
    {},
    {"queue_running": None, "queue_pending": []},
    OSError("invented disconnected Face Shop"),
    http.client.IncompleteRead(b"invented partial queue"),
])
def test_idle_only_close_never_cancels_an_owned_or_unknown_face_queue(booth, monkeypatch, queue):
    owned = Mock()
    owned.poll.return_value = None
    monkeypatch.setattr(server.machine_room, "process", owned)
    def face_queue(*_a, **_kw):
        if isinstance(queue, Exception):
            raise queue
        return queue
    monkeypatch.setattr(server, "http_json", face_queue)
    status, payload = cue(booth, "/api/booth/close", this_booth(booth))
    assert status == 409
    assert payload["busy"] in (["face"], ["face_queue_unknown"])
    assert server.curtain["closing"] is False


def test_idle_only_close_accepts_a_confirmed_empty_owned_face_queue(booth, monkeypatch):
    owned = Mock()
    owned.poll.return_value = None
    monkeypatch.setattr(server.machine_room, "process", owned)
    monkeypatch.setattr(server, "http_json", lambda *_a, **_kw: {"queue_running": [], "queue_pending": []})
    status, payload = cue(booth, "/api/booth/close", this_booth(booth))
    assert status == 202
    assert payload["closing"] is True


def test_boot_resumes_a_saved_shift_only_after_face_startup_settles(tmp_path, monkeypatch):
    """Run the real __main__ wiring with a held service and a socketless booth."""
    import http.server
    import runpy
    import machines
    import stagehands
    import floor
    from pathlib import Path

    instances = []
    order = []
    class FaceDoor:
        def __init__(self):
            self.on_ready = lambda: None
            instances.append(self)
        def start_face(self):
            order.append("face-start")

    shift = Mock(return_value=(True, "The invented shift is on the floor."))
    monkeypatch.setattr(stagehands, "BASE", tmp_path)
    monkeypatch.setattr(machines, "MachineRoom", FaceDoor)
    monkeypatch.setattr(floor, "supervision_required", lambda: False)
    monkeypatch.setattr(server.night_shift, "has_firing_row", lambda: True)
    monkeypatch.setattr(server.night_shift, "start_shift", shift)
    class SocketlessBooth:
        def __init__(self, *_args):
            order.append("bound")
        def serve_forever(self):
            assert order == ["bound", "face-start"]
            shift.assert_not_called()  # console can serve while Face is not ready
            instances[0].on_ready()
            shift.assert_called_once()
            instances[0].on_ready()  # opening another console cannot resume twice
            shift.assert_called_once()
        def server_close(self):
            pass
    monkeypatch.setattr(http.server, "ThreadingHTTPServer", SocketlessBooth)
    runpy.run_path(str(Path(server.__file__)), run_name="__main__")
