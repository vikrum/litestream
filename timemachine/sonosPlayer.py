"""
litestream
Copyright (C) 2023  spertilo.net

This program is free software: you can redistribute it and/or modify
it under the terms of the GNU General Public License as published by
the Free Software Foundation, either version 3 of the License, or
(at your option) any later version.

This program is distributed in the hope that it will be useful,
but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
GNU General Public License for more details.

You should have received a copy of the GNU General Public License
along with this program.  If not, see <http://www.gnu.org/licenses/>.
"""

# Play on a Sonos speaker instead of the local DAC. The speaker downloads the tracks itself, and
# this module only sends it commands. SonosPlayer has the methods of audioPlayer.AudioPlayer that
# livemusic uses. See docs/sonos_plan.md for the protocol.

import errno
import re
import select
import socket
import time

PORT = 1400
SSDP_ADDRESS = ("239.255.255.250", 1900)
CONNECT_TIMEOUT = 3_000
REPLY_TIMEOUT = 15_000  # A speaker that is buffering a track can take many seconds to answer.
POLL_MS = 1_000
POLL_MS_LOST = 5_000
MAX_POLL_FAILURES = 3
VOLUME_STEP = 3  # Out of 100
GIVE_UP_MS = 4_000  # Sonos skips a missing file sooner than this, and a slow one later.
MAX_RETRIES = 2

# Sonos gets the track URLs. Plex URLs contain the user's token, so only send it these hosts.
ALLOWED_HOSTS = ("archive.org", "phish.in", "storage.googleapis.com")

SERVICE_PATHS = {
    "AVTransport": "/MediaRenderer/AVTransport/Control",
    "RenderingControl": "/MediaRenderer/RenderingControl/Control",
    "ZoneGroupTopology": "/ZoneGroupTopology/Control",
}

STOPPED = 0
PLAYING = 1
PAUSED = 2


class SonosError(Exception):
    pass


# --------------------------------------------------------------- XML
def xml_escape(text):
    """Escape to pure ASCII, so that the number of characters is also the number of bytes."""
    out = []
    for c in text:
        if c in "&<>\"'" or not 32 <= ord(c) < 127:
            c = f"&#{ord(c)};" if ord(c) >= 32 else " "
        out.append(c)
    return "".join(out)


def xml_unescape(text):
    for name, char in (("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&apos;", "'"), ("&amp;", "&")):
        text = text.replace(name, char)
    return text


def find_between(text, start, end):
    i = text.find(start)
    if i < 0:
        return ""
    i += len(start)
    j = text.find(end, i)
    return text[i:j] if j >= 0 else ""


def tag_value(text, tag):
    return xml_unescape(find_between(text, f"<{tag}>", f"</{tag}>"))


def didl(title, url):
    mime = "audio/mpeg" if url.lower().endswith(".mp3") else "application/ogg"
    return (
        '<DIDL-Lite xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/" xmlns:dc="http://purl.org/dc/elements/1.1/"'
        ' xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/" xmlns:r="urn:schemas-rinconnetworks-com:metadata-1-0/">'
        f'<item id="-1" parentID="-1" restricted="true"><dc:title>{xml_escape(title)}</dc:title>'
        f'<res protocolInfo="http-get:*:{mime}:*">{xml_escape(url)}</res>'
        "<upnp:class>object.item.audioItem.musicTrack</upnp:class>"
        '<desc id="cdudn" nameSpace="urn:schemas-rinconnetworks-com:metadata-1-0/">RINCON_AssociatedZPUDN</desc>'
        "</item></DIDL-Lite>"
    )


def is_allowed_url(url):
    host = find_between(url + "/", "://", "/").split(":")[0].lower()
    return "@" not in host and any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS)


# --------------------------------------------------------------- Requests
class Request:
    """One SOAP command. Call step() until it returns True. It never waits for the network."""

    def __init__(self, ip, service, action, args=()):
        self.action = action
        urn = f"urn:schemas-upnp-org:service:{service}:1"
        fields = "".join([f"<{name}>{xml_escape(str(value))}</{name}>" for name, value in args])
        body = (
            '<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"'
            ' s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
            f'<u:{action} xmlns:u="{urn}">{fields}</u:{action}></s:Body></s:Envelope>'
        )
        self.data = (
            f"POST {SERVICE_PATHS[service]} HTTP/1.1\r\nHost: {ip}:{PORT}\r\nConnection: close\r\n"
            f'Content-Type: text/xml; charset="utf-8"\r\nSOAPACTION: "{urn}#{action}"\r\n'
            f"Content-Length: {len(body)}\r\n\r\n{body}"
        ).encode()
        self.reply = b""
        self.length = None  # Of the whole reply, once the headers are in.
        self.status = None
        self.text = ""
        self.connected = False
        self.started = time.ticks_ms()
        self.sock = socket.socket()
        try:
            self.sock.setblocking(False)
            try:
                self.sock.connect(socket.getaddrinfo(ip, PORT)[0][-1])
            except OSError as e:
                if e.args[0] != errno.EINPROGRESS:
                    raise
            self.poller = select.poll()
            self.poller.register(self.sock, select.POLLOUT)
        except OSError:
            self.close()
            raise

    def close(self):
        if self.sock is not None:
            self.sock.close()
            self.sock = None

    def step(self):
        try:
            return self._step()
        except Exception:
            self.close()
            raise

    def _step(self):
        events = self.poller.poll(0)
        if not events:
            limit = REPLY_TIMEOUT if self.connected else CONNECT_TIMEOUT
            if time.ticks_diff(time.ticks_ms(), self.started) > limit:
                raise OSError(errno.ETIMEDOUT)
            return False

        try:
            if self.data:
                if events[0][1] & (select.POLLERR | select.POLLHUP):
                    raise OSError(errno.ECONNREFUSED)
                self.data = self.data[self.sock.send(self.data) :]
                self.connected = True
                if not self.data:
                    self.poller.unregister(self.sock)
                    self.poller.register(self.sock, select.POLLIN)
                return False
            chunk = self.sock.recv(4096)
        except OSError as e:
            if e.args[0] == errno.EAGAIN:
                return False
            raise

        self.reply += chunk
        if self.length is None:
            i = self.reply.find(b"\r\n\r\n")
            if i >= 0:
                size = find_between(self.reply[: i + 2].decode().lower(), "\r\ncontent-length:", "\r\n")
                self.length = i + 4 + int(size) if size else -1
        if chunk and not 0 <= (-1 if self.length is None else self.length) <= len(self.reply):
            return False
        if self.length is None or len(self.reply) < self.length:
            raise OSError(errno.ECONNRESET)
        self.close()
        head, body = self.reply.split(b"\r\n\r\n", 1)
        self.status = int(head.split(None, 2)[1])
        self.text = body.decode()
        return True

    def value(self, tag):
        return tag_value(self.text, tag)


def call(ip, service, action, args=()):
    """Send one command and wait for the answer. Only for the room menu and startup."""
    request = Request(ip, service, action, args)
    while not request.step():
        time.sleep_ms(5)
    if request.status != 200:
        raise SonosError(f"{action}: error {request.value('errorCode') or request.status}")
    return request


# --------------------------------------------------------------- Rooms
def parse_rooms(reply):
    """List the visible rooms in a GetZoneGroupState reply, with the coordinator of each one's group."""
    rooms = []
    for group in xml_unescape(find_between(reply, "<ZoneGroupState>", "</ZoneGroupState>")).split("<ZoneGroup ")[1:]:
        coordinator = find_between(group, 'Coordinator="', '"')
        addresses = {}
        members = []
        for member in group.split("<ZoneGroupMember ")[1:]:
            member = " " + member[: member.find(">")]
            uid = find_between(member, ' UUID="', '"')
            addresses[uid] = find_between(member, ' Location="http://', ":")
            if ' Invisible="1"' not in member:  # For example the second speaker of a stereo pair
                members.append((uid, xml_unescape(find_between(member, ' ZoneName="', '"'))))
        for uid, name in members:
            if uid and addresses[uid] and addresses.get(coordinator):
                rooms.append(
                    {
                        "uid": uid,
                        "name": name,
                        "ip": addresses[uid],
                        "coordinator": coordinator,
                        "coordinator_ip": addresses[coordinator],
                    }
                )
    return rooms


def get_rooms(ip):
    """Ask the speaker at this address for all the rooms in its household."""
    return parse_rooms(call(ip, "ZoneGroupTopology", "GetZoneGroupState").text)


def discover(timeout=3_000):
    """Return the addresses of the speakers that answer a multicast search."""
    search = (
        "M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n"
        'MAN: "ssdp:discover"\r\nMX: 1\r\nST: urn:schemas-upnp-org:device:ZonePlayer:1\r\n\r\n'
    ).encode()
    found = []
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        address = socket.getaddrinfo(*SSDP_ADDRESS)[0][-1]
        poller = select.poll()
        poller.register(sock, select.POLLIN)
        start = time.ticks_ms()
        sent = 0
        while (elapsed := time.ticks_diff(time.ticks_ms(), start)) < timeout:
            if elapsed >= sent * 500 and sent < 3:  # UDP can get lost.
                sock.sendto(search, address)
                sent += 1
            if found and elapsed > 1_500:  # One speaker is enough to find the rest of its household.
                break
            if poller.poll(100):
                reply = sock.recv(1024)
                ip = find_between(reply.decode().lower(), "location: http://", ":")
                if b"Sonos" in reply and ip and ip not in found:
                    found.append(ip)
    finally:
        sock.close()
    return found


def find_rooms(ip=None):
    """All rooms, sorted by name. Asks the speaker at ip, or searches the network without one."""
    rooms = {}
    seen = set()
    for address in [ip] if ip else discover():
        if address in seen:  # Already listed by another speaker of the same household
            continue
        try:
            for room in get_rooms(address):
                rooms[room["uid"]] = room
                seen.add(room["ip"])
        except (OSError, SonosError, ValueError, IndexError) as e:
            print(f"No rooms from {address}: {e}")
    return sorted(rooms.values(), key=lambda room: room["name"].lower())


def find_saved_room(saved):
    """Find a room by its UID, since its address, name and group can change. None if it is gone."""
    for ip in (saved.get("ip"), None):
        try:
            for room in find_rooms(ip):
                if room["uid"] == saved["uid"]:
                    return room
        except OSError as e:
            print(f"Sonos search failed: {e}")
    return None


# --------------------------------------------------------------- Player
class FullBuffer:
    """The speaker does the buffering, so the screensaver may always draw."""

    def buffer_level(self):
        return 1


class SonosPlayer:
    def __init__(self, room, callbacks={}, debug=False):
        self.room = room
        self.callbacks = callbacks
        self.DEBUG = debug
        self.OutBuffer = FullBuffer()
        self.PLAY_STATE = STOPPED
        self.playlist = self.tracklist = []
        self.ntracks = 0
        self.current_track = self.next_track = None
        self.state_changed = False  # Set when the display should show a new state. The user of this class clears it.
        self.message = ""  # Shown instead of the tracks
        self.lost = False  # The speaker stopped answering

        self.request = None
        self.done = None  # Handles the reply to self.request
        self.commands = []  # Waiting to be sent: (service, action, args, done)
        self.queue_ready = False  # The speaker has the whole playlist
        self.starts = 0  # Counts playlists sent, to ignore replies meant for an earlier one
        self.changes = 0  # Counts our commands, to ignore a status that was asked for before one
        self.poll_changes = 0
        self.speaker_state = STOPPED
        self.waiting_since = None  # When the current track was asked for, until it is heard
        self.retries = 0
        self.failures = 0
        self.next_poll = time.ticks_ms()

    def __repr__(self):
        status = ("Stopped", "Playing", "Paused")[self.PLAY_STATE]
        return f"{status} -- track {self.current_track}/{self.ntracks} on Sonos {self.room['name']} {self.message}"

    # ----------------------------------------- the interface of AudioPlayer
    def is_paused(self):
        return self.PLAY_STATE == PAUSED

    def is_stopped(self):
        return self.PLAY_STATE == STOPPED

    def is_playing(self):
        return self.PLAY_STATE == PLAYING

    def track_names(self):
        if self.message:
            return [self.message] + 9 * [""]
        if self.current_track is None:
            return 10 * [""]
        names = self.tracklist[self.current_track :]
        return names + (10 - len(names)) * [""]

    def display(self):
        if "display" in self.callbacks:
            self.callbacks["display"](*self.track_names())

    def set_playlist(self, tracklist, urllist):
        assert len(tracklist) == len(urllist)
        self.ntracks = len(tracklist)
        self.tracklist = [re.sub(r"^\d*[\.\)\- ]*", "", x) for x in tracklist]
        # Some set breaks point to a file on the server that made the list. AudioPlayer replaces them too.
        for silence in ("silence600.ogg", "silence0.ogg"):
            new_url = "https://storage.googleapis.com/spertilo-data/sundry/" + silence
            urllist = [new_url if x.endswith("/" + silence) else x for x in urllist]
        self.playlist = [x.replace(" ", "%20") for x in urllist]
        self.queue_ready = False
        self.starts += 1
        self.message = ""
        if self.ntracks > 0:
            self.current_track = 0
            self.set_next_track()
        self.display()

    def set_next_track(self):
        track = self.current_track
        self.next_track = track + 1 if track is not None and track + 1 < self.ntracks else None
        return self.next_track

    def play(self):
        if self.current_track is None or self.ntracks == 0 or self.is_playing():
            return
        if not all([is_allowed_url(url) for url in self.playlist]):
            self.message = "Sonos can not play Plex shows"
            self.state_changed = True
            self.display()
            return
        if self.message:
            self.message = ""
            self.display()
        self.retries = 0
        if self.is_paused():
            self.transport("Play", Speed=1)
        elif self.queue_ready:
            self.start_track()
        else:
            self.start_playlist()
        self.PLAY_STATE = PLAYING

    def pause(self):
        if self.is_playing():
            if not self.queue_ready:  # Pausing before the queue is complete. Start over on play.
                self.stop(reset_head=False)
                return
            self.transport("Pause")
            self.PLAY_STATE = PAUSED

    def stop(self, reset_head=True):
        was_active = not self.is_stopped()
        self.PLAY_STATE = STOPPED
        if was_active:
            self.commands = []  # Also drops the rest of a playlist that is still being sent
            self.transport("Stop")
            self.flush()
        if reset_head and self.ntracks > 0:
            self.current_track = 0
            self.set_next_track()
            self.display()
        return was_active

    def reset_player(self, reset_head=True):
        self.stop(reset_head)

    def rewind(self):
        self.advance_track(-1)

    def ffwd(self):
        self.advance_track()

    def advance_track(self, increment=1):
        """Like AudioPlayer, this stops. The main loop calls play() after the last press."""
        if self.current_track is None:
            return
        if not 0 <= self.current_track + increment < self.ntracks:
            if self.is_playing():
                self.stop()
            return
        self.stop(reset_head=False)
        self.current_track += increment
        self.message = ""
        self.set_next_track()
        self.display()

    def change_volume(self, step):
        """Turn the room up or down from wherever it is, so that it can't jump."""
        args = (("InstanceID", 0), ("Channel", "Master"), ("Adjustment", step * VOLUME_STEP))
        self.send("RenderingControl", "SetRelativeVolume", args)

    def audio_pump(self):
        """Move the network traffic along. Returns at once."""
        try:
            if self.request is not None:
                if self.request.step():
                    request, done = self.request, self.done
                    self.request = self.done = None
                    done(request)
            elif self.commands:
                service, action, args, done = self.commands.pop(0)
                self.start_request(service, action, args, done)
            elif time.ticks_diff(time.ticks_ms(), self.next_poll) >= 0:
                self.poll_changes = self.changes
                self.start_request("AVTransport", "GetTransportInfo", (("InstanceID", 0),), self.on_transport_info)
        except (OSError, ValueError, IndexError) as e:  # The last two are replies that make no sense.
            self.on_failure(e)

    # ----------------------------------------- sending
    def send(self, service, action, args, done=None):
        self.changes += 1
        self.commands.append((service, action, args, done or self.on_done))

    def transport(self, action, done=None, **args):
        self.send("AVTransport", action, [("InstanceID", 0)] + list(args.items()), done)

    def start_request(self, service, action, args, done):
        self.DEBUG and print(f"Sonos {action}")
        # The coordinator plays for its whole group, but each room has its own volume.
        ip = self.room["coordinator_ip" if service == "AVTransport" else "ip"]
        self.request = None
        self.request_action = action
        self.done = done
        self.request = Request(ip, service, action, args)

    def start_playlist(self):
        # The room may have joined or left a group since the last show.
        self.starts += 1
        start = self.starts
        self.send("ZoneGroupTopology", "GetZoneGroupState", (), lambda request: self.on_topology(request, start))

    def on_topology(self, request, start):
        if start != self.starts or not self.is_playing():  # Stopped meanwhile
            return
        for room in parse_rooms(request.text) if request.status == 200 else []:
            if room["uid"] == self.room["uid"]:
                self.room = room
        self.transport("RemoveAllTracksFromQueue")
        # Queue everything before starting, because a speaker that is buffering takes seconds per command.
        for i in range(self.ntracks):
            self.add_track(i)
        self.commands[-1] = self.commands[-1][:3] + (lambda request: self.on_queue_ready(request, start),)
        self.start_track(select_queue=True)

    def add_track(self, i):
        # The arguments must be in this order, which a ** dictionary does not promise.
        url = self.playlist[i]
        args = (
            ("InstanceID", 0),
            ("EnqueuedURI", url),
            ("EnqueuedURIMetaData", LazyDidl(self.tracklist[i] or "Unknown", url)),
            ("DesiredFirstTrackNumberEnqueued", 0),
            ("EnqueueAsNext", 0),
        )
        self.send("AVTransport", "AddURIToQueue", args)

    def start_track(self, select_queue=False):
        zero = ("InstanceID", 0)
        if select_queue:
            uri = f"x-rincon-queue:{self.room['coordinator']}#0"
            self.send("AVTransport", "SetAVTransportURI", (zero, ("CurrentURI", uri), ("CurrentURIMetaData", "")))
            self.transport("SetPlayMode", NewPlayMode="NORMAL")  # Not shuffled
        self.waiting_since = time.ticks_ms()
        self.send("AVTransport", "Seek", (zero, ("Unit", "TRACK_NR"), ("Target", self.current_track + 1)))
        self.transport("Play", Speed=1)

    def flush(self, timeout=500):
        """Give a last command a moment to go out, in case nothing calls audio_pump() for a while."""
        start = time.ticks_ms()
        while (self.request is not None or self.commands) and self.failures == 0:
            if time.ticks_diff(time.ticks_ms(), start) > timeout:
                break
            self.audio_pump()
            time.sleep_ms(2)

    # ----------------------------------------- replies
    def on_done(self, request):
        self.failures = 0
        # Look at the speaker only after it had time to react.
        self.next_poll = time.ticks_add(time.ticks_ms(), POLL_MS)
        if request.status == 200:
            return
        code = request.value("errorCode") or request.status
        print(f"Sonos {request.action}: error {code}")
        # Playback can't go on without these. The others fail when there is nothing to do, eg. 701 for
        # pausing a stopped speaker, and the next status shows what is really going on.
        if request.action in ("AddURIToQueue", "SetAVTransportURI", "Seek", "Play"):
            self.queue_ready = False
            self.give_up(f"Sonos error {code}")

    def on_queue_ready(self, request, start):
        self.on_done(request)
        if start == self.starts and request.status == 200:
            self.queue_ready = True

    def on_transport_info(self, request):
        state = request.value("CurrentTransportState")
        if request.status != 200 or not state:
            raise ValueError(f"No transport state, status {request.status}")
        # TRANSITIONING is buffering, for example between two tracks.
        self.speaker_state = {"STOPPED": STOPPED, "PAUSED_PLAYBACK": PAUSED}.get(state, PLAYING)
        self.start_request("AVTransport", "GetPositionInfo", (("InstanceID", 0),), self.on_position_info)

    def on_position_info(self, request):
        self.next_poll = time.ticks_add(time.ticks_ms(), POLL_MS)
        if self.changes != self.poll_changes:  # The status is older than our last command.
            return
        if request.status != 200:
            raise ValueError(f"No position, status {request.status}")
        track = int(request.value("Track") or 0) - 1
        uri = request.value("TrackURI")
        self.failures = 0
        ours = 0 <= track < self.ntracks and uri == self.playlist[track]
        if ours and self.skipped_slow_track(track):
            self.retries += 1
            print(f"Sonos gave up on track {self.current_track}. Retry {self.retries}")
            self.start_track()
            return
        # Sonos can say PLAYING for a moment before it starts to buffer, so look at the position too.
        if request.value("RelTime") not in ("", "0:00:00"):
            self.waiting_since = None
            self.retries = 0
        elif track != self.current_track:
            self.waiting_since = time.ticks_ms()
            self.retries = 0
        self.follow(self.speaker_state, track if ours else None)

    def skipped_slow_track(self, track):
        """When archive.org is slow, Sonos drops a track after some 10 seconds and tries the next one."""
        return (
            self.is_playing()
            and self.speaker_state == PLAYING
            and self.current_track is not None
            and track == self.current_track + 1
            and self.waiting_since is not None
            and time.ticks_diff(time.ticks_ms(), self.waiting_since) > GIVE_UP_MS
            and self.retries < MAX_RETRIES
        )

    def follow(self, state, track):
        """Take over what the speaker is doing. It may have been told so by the Sonos app."""
        if self.message and (self.lost or state != STOPPED):
            self.message = ""
            self.display()
        self.lost = False
        if track is None:  # Its queue was cleared, or it is playing something else.
            state = STOPPED
            self.queue_ready = False
        old_state = self.PLAY_STATE
        old_track = self.current_track
        self.PLAY_STATE = state
        if state != STOPPED:
            self.current_track = track
        elif old_state == PLAYING and self.ntracks > 0:  # The end of the show, or stopped in the app
            self.current_track = 0
        self.set_next_track()
        if state != old_state:
            self.state_changed = True
        if self.current_track != old_track:
            self.display()

    def on_failure(self, error):
        action = self.request_action
        self.request = self.done = None
        self.failures += 1
        self.next_poll = time.ticks_add(time.ticks_ms(), POLL_MS)
        print(f"Sonos {action} failed: {error}")
        if action in ("GetTransportInfo", "GetPositionInfo") and self.failures < MAX_POLL_FAILURES:
            return
        if self.failures >= MAX_POLL_FAILURES:
            self.next_poll = time.ticks_add(time.ticks_ms(), POLL_MS_LOST)
        self.lost = True
        self.give_up("Sonos is not responding")

    def give_up(self, message):
        self.commands = []
        self.PLAY_STATE = STOPPED
        self.state_changed = True
        if message != self.message:
            self.message = message
            self.display()


class LazyDidl:
    """Builds a track's metadata only when it is sent. A long show has many."""

    def __init__(self, title, url):
        self.title = title
        self.url = url

    def __str__(self):
        return didl(self.title, self.url)
