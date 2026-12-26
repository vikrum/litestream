"""Test timemachine/sonosPlayer.py on a computer, against a fake speaker. Makes no sound.

    python3 tools/test_sonos.py
"""
import re
import sys
import threading
import time
import unittest
from html import escape, unescape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# The parts of MicroPython's time module that the player uses
time.ticks_ms = lambda: int(time.monotonic() * 1000)
time.ticks_diff = lambda a, b: a - b
time.ticks_add = lambda a, b: a + b
time.sleep_ms = lambda ms: time.sleep(ms / 1000)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "timemachine"))
import sonosPlayer as sp  # noqa: E402

sp.POLL_MS = 40
sp.POLL_MS_LOST = 60
sp.GIVE_UP_MS = 200
sp.CONNECT_TIMEOUT = sp.REPLY_TIMEOUT = 300

NAMES = ["01. Minglewood Blues", "Café & <Jam>", "Set Break", "Loser", "Deal"]
BASE = "https://archive.org/download/gd77/"
URLS = [BASE + "t01.ogg", BASE + "t 02.ogg", "file:///x/silence600.ogg", BASE + "t03.mp3", BASE + "t04.ogg?a=1&b=2"]


class Speaker(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.queue, self.log, self.errors = [], [], {}
        self.uri = ""
        self.track = 0
        self.state = "STOPPED"
        self.delay = 0
        self.position = "0:00:01"
        self.coordinator = "RINCON_A"
        threading.Thread(target=self.serve_forever, args=(0.02,), daemon=True).start()

    def topology(self):
        def member(uid, name, extra=""):
            return f'<ZoneGroupMember UUID="{uid}" Location="http://127.0.0.1:1400/x.xml" ZoneName="{escape(name)}"{extra}/>'

        groups = f'<ZoneGroup Coordinator="{self.coordinator}" ID="1">' + member("RINCON_A", "Kitchen & Bar")
        groups += member("RINCON_B", "Den") + member("RINCON_C", "Den", ' Invisible="1"') + "</ZoneGroup>"
        return f"<ZoneGroupState>{escape('<ZoneGroupState><ZoneGroups>' + groups + '</ZoneGroups></ZoneGroupState>')}</ZoneGroupState>"

    def act(self, action, a):
        if action == "GetZoneGroupState":
            return self.topology()
        if action == "RemoveAllTracksFromQueue":
            self.queue, self.track, self.state = [], 0, "STOPPED"
        elif action == "AddURIToQueue":
            title = re.search("<dc:title>(.*?)</dc:title>", a["EnqueuedURIMetaData"]).group(1)
            self.queue.append((a["EnqueuedURI"], unescape(title)))
        elif action == "SetAVTransportURI":
            self.uri = a["CurrentURI"]
        elif action == "Seek":
            if not 1 <= int(a["Target"]) <= len(self.queue):
                return 711
            self.track = int(a["Target"])
        elif action == "Play":
            self.state = "PLAYING"
        elif action == "Pause":
            if self.state != "PLAYING":
                return 701
            self.state = "PAUSED_PLAYBACK"
        elif action == "Stop":
            self.state, self.track = "STOPPED", 1
        elif action == "GetTransportInfo":
            return f"<CurrentTransportState>{self.state}</CurrentTransportState>"
        elif action == "GetPositionInfo":
            uri = self.queue[self.track - 1][0] if 0 < self.track <= len(self.queue) else ""
            return f"<Track>{self.track}</Track><TrackURI>{escape(uri)}</TrackURI><RelTime>{self.position}</RelTime>"
        return ""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        size = int(self.headers["Content-Length"])
        body = self.rfile.read(size).decode("ascii")
        action = self.headers["SOAPACTION"].strip('"').split("#")[1]
        args = {k: unescape(v) for k, v in re.findall(r"<(\w+)>([^<]*)</\1>", body)}
        s = self.server
        if not action.startswith("Get"):
            s.log.append((action, args))
        time.sleep(s.delay)
        result = s.errors.get(action) or s.act(action, args)
        failed = isinstance(result, int)
        text = f"<x><errorCode>{result}</errorCode></x>" if failed else f"<x>{result}</x>"
        self.send_response(500 if failed else 200)
        self.send_header("CONTENT-LENGTH", str(len(text.encode())))
        self.end_headers()
        # In two parts, as over a real network
        self.wfile.write(text.encode()[:20])
        self.wfile.flush()
        self.wfile.write(text.encode()[20:])


class SonosTest(unittest.TestCase):
    def setUp(self):
        self.speaker = Speaker()
        sp.PORT = self.speaker.server_port
        self.shown = []
        self.slowest = 0
        self.room = sp.get_rooms("127.0.0.1")[0]
        self.player = sp.SonosPlayer(self.room, {"display": lambda *names: self.shown.append(names)})

    def tearDown(self):
        if self.player.request:
            self.player.request.close()
        self.speaker.shutdown()
        self.speaker.server_close()

    def pump(self, seconds=0.25, until=None):
        end = time.monotonic() + (3 if until else seconds)
        while time.monotonic() < end:
            start = time.monotonic()
            self.player.audio_pump()
            self.slowest = max(self.slowest, time.monotonic() - start)
            if until and until():
                return
            time.sleep(0.001)
        if until:
            self.fail(f"timed out. {self.player} {self.speaker.log[-5:]}")

    def start(self):
        self.player.set_playlist(NAMES, URLS)
        self.player.play()
        self.pump(until=lambda: self.player.queue_ready)
        self.pump()

    def actions(self):
        return [action for action, _ in self.speaker.log]

    def test_rooms(self):
        rooms = sp.get_rooms("127.0.0.1")
        self.assertEqual([r["name"] for r in rooms], ["Kitchen & Bar", "Den"])
        self.assertEqual({r["coordinator"] for r in rooms}, {"RINCON_A"})

    def test_whole_show_is_queued_in_order(self):
        self.start()
        self.assertEqual([u for u, _ in self.speaker.queue], self.player.playlist)
        self.assertEqual([t for _, t in self.speaker.queue], ["Minglewood Blues", "Café & <Jam>", "Set Break", "Loser", "Deal"])
        self.assertEqual(self.speaker.queue[1][0], BASE + "t%2002.ogg")
        self.assertIn("spertilo-data/sundry/silence600.ogg", self.speaker.queue[2][0])
        self.assertEqual(self.speaker.uri, "x-rincon-queue:RINCON_A#0")
        self.assertEqual(self.actions()[-4:], ["SetAVTransportURI", "SetPlayMode", "Seek", "Play"])
        self.assertTrue(self.player.is_playing())

    def test_queue_belongs_to_the_coordinator(self):
        self.speaker.coordinator = "RINCON_B"
        self.start()
        self.assertEqual(self.speaker.uri, "x-rincon-queue:RINCON_B#0")

    def test_follows_tracks_to_the_end(self):
        self.start()
        self.speaker.track = 4
        self.pump(until=lambda: self.player.current_track == 3)
        self.assertEqual(self.shown[-1][:3], ("Loser", "Deal", ""))
        self.assertEqual(len(self.shown[-1]), 10)
        self.speaker.state, self.speaker.track = "STOPPED", 1
        self.pump(until=self.player.is_stopped)
        self.assertEqual(self.player.current_track, 0)
        self.assertTrue(self.player.state_changed)

    def test_goes_back_to_a_track_that_was_too_slow(self):
        self.speaker.position = "0:00:00"
        self.player.set_playlist(NAMES, URLS)
        self.player.play()
        self.pump(until=lambda: self.speaker.state == "PLAYING")
        for _ in range(sp.MAX_RETRIES):
            self.speaker.state = "TRANSITIONING"
            self.pump(0.3)
            self.speaker.track = 2
            self.pump(until=lambda: self.speaker.track == 1)
            self.assertEqual(self.player.current_track, 0)
        self.speaker.state = "TRANSITIONING"
        self.pump(0.3)
        self.speaker.track = 2  # Enough. Go on with the show.
        self.pump(until=lambda: self.player.current_track == 1)

    def test_skips_a_missing_file(self):
        self.start()
        self.speaker.position = "0:00:00"
        self.speaker.state, self.speaker.track = "TRANSITIONING", 2
        self.pump(until=lambda: self.player.current_track == 1)
        self.speaker.state, self.speaker.track = "PLAYING", 3
        self.pump(until=lambda: self.player.current_track == 2)
        self.assertEqual(self.speaker.track, 3)

    def test_pause_resume_and_app(self):
        self.start()
        self.player.pause()
        self.pump()
        self.assertEqual(self.speaker.state, "PAUSED_PLAYBACK")
        self.assertTrue(self.player.is_paused())
        self.player.play()
        self.pump()
        self.assertEqual(self.speaker.state, "PLAYING")
        self.speaker.state = "PAUSED_PLAYBACK"
        self.pump(until=self.player.is_paused)
        self.speaker.state = "TRANSITIONING"
        self.pump(until=self.player.is_playing)

    def test_skip_then_play(self):
        self.start()
        self.player.ffwd()
        self.assertTrue(self.player.is_stopped())
        self.player.ffwd()
        self.player.ffwd()
        self.player.rewind()
        self.pump()
        self.assertEqual(self.player.current_track, 2)
        self.speaker.log.clear()
        self.player.play()
        self.pump()
        self.assertEqual((self.speaker.track, self.player.current_track), (3, 2))
        self.assertEqual(self.actions(), ["Seek", "Play"])

    def test_skip_past_both_ends(self):
        self.start()
        self.player.rewind()
        self.assertTrue(self.player.is_stopped())
        self.player.current_track = 4
        self.player.PLAY_STATE = sp.PLAYING
        self.player.ffwd()
        self.assertEqual((self.player.is_stopped(), self.player.current_track), (True, 0))

    def test_new_show_while_queueing(self):
        self.speaker.delay = 0.02
        self.player.set_playlist(NAMES, URLS)
        self.player.play()
        self.pump(until=lambda: len(self.speaker.queue) == 2)
        self.assertTrue(self.player.stop())
        self.assertFalse(self.player.stop())
        self.player.set_playlist([], [])
        self.player.set_playlist(["Other"], [BASE + "other.ogg"])
        self.player.play()
        self.pump(until=lambda: self.player.queue_ready)
        self.pump()
        self.assertEqual([t for _, t in self.speaker.queue], ["Other"])
        self.assertTrue(self.player.is_playing())

    def test_failed_clear_leaves_existing_queue_alone(self):
        previous = [("https://example.com/old.mp3", "Old")]
        self.speaker.queue = previous.copy()
        self.speaker.errors["RemoveAllTracksFromQueue"] = 701
        self.player.set_playlist(NAMES, URLS)
        self.player.play()
        self.pump(until=self.player.is_stopped)
        self.assertEqual(self.actions(), ["RemoveAllTracksFromQueue"])
        self.assertEqual(self.speaker.queue, previous)
        self.assertFalse(self.player.queue_ready)
        self.assertEqual(self.shown[-1][0], "Sonos error 701")

    def test_stop_before_queue_selection_then_play(self):
        self.player.set_playlist(NAMES, URLS)
        self.player.play()
        self.pump(
            until=lambda: self.player.request is None
            and self.player.commands
            and self.player.commands[0][1] == "SetAVTransportURI"
        )
        self.player.stop()
        self.player.play()
        self.pump(until=lambda: self.speaker.state == "PLAYING")
        self.assertEqual(self.speaker.uri, "x-rincon-queue:RINCON_A#0")
        self.assertEqual([url for url, _ in self.speaker.queue], self.player.playlist)
        self.assertTrue(self.player.queue_ready)

    def test_quick_stop_and_play_queues_once(self):
        self.speaker.delay = 0.05
        self.player.set_playlist(NAMES, URLS)
        self.player.play()
        self.player.audio_pump()
        self.player.flush = lambda: None
        self.player.stop()
        self.player.play()
        self.pump(until=lambda: self.player.queue_ready)
        self.assertEqual(len(self.speaker.queue), 5)
        self.assertEqual(self.actions().count("RemoveAllTracksFromQueue"), 1)

    def test_stop_is_sent_without_pumping(self):
        self.start()
        self.assertTrue(self.player.stop())
        self.assertEqual(self.speaker.state, "STOPPED")

    def test_other_music_in_the_app(self):
        self.start()
        self.speaker.queue = [("https://example.com/other.mp3", "Other")]
        self.speaker.track = 1
        self.pump(until=self.player.is_stopped)
        self.assertEqual(self.speaker.state, "PLAYING")  # Left alone
        self.player.play()  # Takes the room back, with a new queue
        self.pump(until=lambda: self.player.queue_ready)
        self.assertEqual(len(self.speaker.queue), 5)

    def test_volume_is_relative(self):
        self.player.change_volume(1)
        self.player.change_volume(-1)
        self.pump()
        self.assertEqual([a["Adjustment"] for _, a in self.speaker.log], ["3", "-3"])

    def test_plex_token_is_never_sent(self):
        for url in ("http://10.0.0.2:32400/a.mp3?X-Plex-Token=s", "https://archive.org@evil.com/a.ogg", "https://notarchive.org/a.ogg"):
            self.player.set_playlist(["a", "b"], [URLS[0], url])
            self.player.play()
            self.pump(0.1)
            self.assertEqual(self.speaker.log, [])
            self.assertTrue(self.player.is_stopped())
            self.assertIn("Plex", self.shown[-1][0])
        self.assertTrue(sp.is_allowed_url("http://ia801908.us.archive.org/25/x.ogg"))

    def test_speaker_error(self):
        self.speaker.errors["AddURIToQueue"] = 714
        self.player.set_playlist(NAMES, URLS)
        self.player.play()
        self.pump(until=self.player.is_stopped)
        self.assertEqual(self.shown[-1][0], "Sonos error 714")
        self.assertEqual(self.actions().count("AddURIToQueue"), 1)

    def test_silent_speaker_does_not_block(self):
        self.start()
        self.slowest = 0
        self.speaker.delay = 0.6
        self.pump(until=self.player.is_stopped)
        self.assertIn("not responding", self.shown[-1][0])
        self.assertLess(self.slowest, 0.05)
        self.speaker.delay = 0  # Back again, and it never stopped playing
        self.pump(until=self.player.is_playing)
        self.assertEqual(self.shown[-1][0], "Minglewood Blues")

    def test_unplugged_speaker(self):
        self.start()
        self.speaker.shutdown()
        self.speaker.server_close()
        self.pump(until=self.player.is_stopped)
        self.player.play()
        self.pump(until=self.player.is_stopped)
        self.assertLess(self.slowest, 0.05)

    def test_garbage_reply(self):
        self.start()
        self.speaker.errors["GetPositionInfo"] = "<Track>x</Track>"
        self.pump(until=self.player.is_stopped)

    def test_saved_room(self):
        saved = {"uid": "RINCON_B", "name": "Old name", "ip": "127.0.0.1"}
        self.assertEqual(sp.find_saved_room(saved)["name"], "Den")
        old, sp.discover = sp.discover, lambda: []
        try:
            self.assertIsNone(sp.find_saved_room({"uid": "RINCON_Z", "ip": "127.0.0.1"}))
        finally:
            sp.discover = old


if __name__ == "__main__":
    unittest.main()
