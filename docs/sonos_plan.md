# Prompt: add Sonos output to the Time Machine Micro

This file is a self-contained brief for a coding agent (or a person) picking the work up cold.
Written 2026-12-25 against commit `cb47ad5` (`v2.3.1-vsn002`).
Line numbers are left out on purpose; search for the names.

**Status, 2026-12-26:** built in `v2.3.1-vsn007` as `timemachine/sonosPlayer.py`, and tested from a
computer. Not yet tried on a Micro. Where the build differs from the plan below:

- The room menu opens by holding Stop in play mode, not from the Config Menu.
- Requests never block. `audio_pump()` moves one along at a time, so timeouts can be long.
- The whole show is queued before Play. A speaker that is buffering takes seconds per command, so
  adding tracks after starting is slower. 20 tracks took 0.5 s from a computer.
- Volume uses `SetRelativeVolume`, from wherever the room is, and is not saved.
- When Sonos gives up on a slow track, the player goes back to it, at most twice.
- `https://phish.in` MP3 files are allowed too. All other hosts are refused, to protect the Plex token.

Run the tests with `python3 tools/test_sonos.py`.

## Goal

Let the Micro play shows on a Sonos room on the same network. The Micro acts as a **remote
control**: it gives Sonos the track URLs, and Sonos downloads and plays them itself. No audio
passes through the Micro. The knobs, buttons and screen keep working as they do now.

Start with Phase 0. Do not write device code until it has answered the open questions.

## Background

- The repo is a fork of `eichblatt/litestream`: MicroPython 1.24 on an ESP32-S3, 160x128 screen.
- The main app is `timemachine/livemusic.py`. `main_loop(player, coll_dict, state)` polls the
  buttons and knobs and calls `audio_pump(player)` several times per pass. It is single-threaded.
- `timemachine/audioPlayer.py` (`AudioPlayer`) downloads, decodes and plays audio locally.
- `timemachine/screensaver.py` shows a bouncing logo after 30 s of playing without input.
- Bluetooth was ruled out: the ESP32-S3 has Bluetooth LE only, with no Classic Bluetooth (A2DP)
  and no LE Audio. <https://docs.espressif.com/projects/esp-adf/en/latest/solution-center/bluetooth-audio.html>

## What is known

Checked on 2026-12-25:

- Tracks for Grateful Dead 1977-05-08 are Ogg Vorbis at
  `https://archive.org/download/<tape_id>/<file>.ogg`. They answer with a 302 to
  `https://ia######.us.archive.org/...`, which serves `application/ogg` and accepts ranges.
- For the first track, the same URL ending in `.mp3` also exists (`audio/mpeg`). Plain `http://`
  works for it too, and redirects to an `http://` address. Other shows were not checked.
- Sonos documents Ogg Vorbis and MP3 over HTTP and HTTPS, up to 48 kHz.
  <https://docs.sonos.com/docs/supported-audio-formats>

Read from the source of SoCo 0.33.2, a Python library that controls Sonos over the local
network (<https://github.com/SoCo/SoCo>). Use it as the reference for the protocol:

- Speakers accept UPnP/SOAP commands on port 1400, without an account.
- This is not Sonos's official developer route, so an update from Sonos could break it.

## Open questions for Phase 0

1. Does Sonos follow the archive.org 302? If not, resolve it first and send the final URL.
2. Does it play these Ogg files? If not, try the `.mp3` URL.
3. Does `https://` work, or is `http://` needed?
4. Are there gaps between queued tracks? Listen to a pair that runs together.
5. Does the queue show our track titles?
6. Do resolved `ia######` addresses keep working for a whole show, if question 1 needs them?

**Answers**, from a Sonos Amp with software 85.0 on 2026-12-26:

1. Yes, it follows the 302.
2. Yes, Ogg Vorbis plays. So does MP3, but it is not needed.
3. Both work. We send the URLs as they are, with `https://`.
4. The queue moves on by itself, with no buffering state in between. Whether there is a short
   audible gap was not established.
5. Yes, including accents, `&` and `<`.
6. Not needed.

Also seen: a missing file is skipped within a second. When archive.org was slow (16 s to the first
byte), Sonos gave up on the track after about 10 s and went to the next one. `TrackDuration` is
always 0 for these files. At the end of the queue the state is STOPPED and the track is 1.

## Phase 0: test from a computer

Write a throwaway script using SoCo (`uv run --with soco ...`), outside `timemachine/`.

**Ask the user which room to use, and get their OK before playing anything.** This makes sound,
interrupts whatever is playing, and clearing the queue deletes what is in it. Start quietly
(volume 10 of 100), and put the previous volume back afterwards.

Steps: list the rooms; queue two consecutive tracks from 1977-05-08; play; seek near the end of
the first track to hear the change; print the transport state and position once a second. Track
URLs come from:

    https://storage.googleapis.com/spertilo-data/tapes/GratefulDead/1977-05-08/tape_ids.json
    https://storage.googleapis.com/spertilo-data/tapes/GratefulDead/1977-05-08/<tape_id>/trackdata.json

`tape_ids.json` is a list whose items start with the tape id. `trackdata.json` has `collection`,
`tracklist` and `urls`. Record the answers in this file before going on.

## Protocol

**Discovery.** Send this by UDP to `239.255.255.250:1900`, with CRLF line endings and a blank
line at the end, and keep the replies that mention Sonos:

    M-SEARCH * HTTP/1.1
    HOST: 239.255.255.250:1900
    MAN: "ssdp:discover"
    MX: 1
    ST: urn:schemas-upnp-org:device:ZonePlayer:1

Then call `GetZoneGroupState` on any one speaker to get every room's name, address, UID and
group. If discovery fails on the Micro (multicast is untested there), let the user type an IP.

**Commands.** `POST http://<speaker-ip>:1400<control path>` with these headers:

    Content-Type: text/xml; charset="utf-8"
    SOAPACTION: urn:schemas-upnp-org:service:<Service>:1#<Action>

and this body:

    <?xml version="1.0"?>
    <s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"
      s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>
    <u:ACTION xmlns:u="urn:schemas-upnp-org:service:SERVICE:1">...arguments...</u:ACTION>
    </s:Body></s:Envelope>

| Purpose | Service and control path | Action and arguments, in order |
|---|---|---|
| Find rooms | ZoneGroupTopology `/ZoneGroupTopology/Control` | `GetZoneGroupState` |
| Empty queue | AVTransport `/MediaRenderer/AVTransport/Control` | `RemoveAllTracksFromQueue` InstanceID=0 |
| Add track | AVTransport | `AddURIToQueue` InstanceID=0, EnqueuedURI, EnqueuedURIMetaData, DesiredFirstTrackNumberEnqueued=0 (end), EnqueueAsNext=0 |
| Select queue | AVTransport | `SetAVTransportURI` InstanceID=0, CurrentURI=`x-rincon-queue:<UID>#0`, CurrentURIMetaData= |
| Go to track | AVTransport | `Seek` InstanceID=0, Unit=TRACK_NR, Target=(1-based track) |
| Play | AVTransport | `Play` InstanceID=0, Speed=1 |
| Pause, stop | AVTransport | `Pause` / `Stop` InstanceID=0 |
| State | AVTransport | `GetTransportInfo` InstanceID=0, read CurrentTransportState |
| Track, position | AVTransport | `GetPositionInfo` InstanceID=0, read Track and RelTime |
| Volume | RenderingControl `/MediaRenderer/RenderingControl/Control` | `GetVolume` / `SetVolume` InstanceID=0, Channel=Master, DesiredVolume=0..100 |

Details that matter:

- Rooms can be grouped. AVTransport commands must go to the group's **coordinator**, and the UID
  in `x-rincon-queue:` is the coordinator's. Volume goes to each speaker.
- `EnqueuedURIMetaData` is a DIDL-Lite XML document that is itself XML-escaped inside the SOAP
  body. Copy the exact form SoCo generates for a queued HTTP track.
- XML-escape URLs and titles (`&`, `<`, `>`).
- UPnP error 701 is "transition not available", for example pausing when already stopped.
- Transport states include PLAYING, PAUSED_PLAYBACK, STOPPED and TRANSITIONING.

## Phase 1: device code

**Add `timemachine/sonosPlayer.py`**, with a class that `main_loop` can use in place of
`AudioPlayer`. These are the members `livemusic.py` and the screensaver use:

- `audio_pump()`, `play()`, `pause()`, `stop()` (returns True if it was not already stopped),
  `rewind()`, `ffwd()`, `reset_player(reset_head=True)`
- `is_playing()`, `is_paused()`, `is_stopped()`
- `set_playlist(tracklist, urllist)`, also called with two empty lists to clear it
- `track_names()` (names from the current track on, padded to at least 10 with `""`)
- `current_track` (0-based, None when nothing is loaded, and assigned by `main_loop`), `playlist`
- `set_volume(1..11)`, `get_volume()`. `AudioPlayer.set_volume` raises AssertionError out of
  range, and `main_loop` relies on that. Map this to a sensible Sonos range.
- `OutBuffer.buffer_level()`: the screensaver stops drawing below 0.25, so return 1.
- a `callbacks={"display": fn}` argument. Call `fn(*self.track_names())` on a track change.

Check `AudioPlayer` for the exact behaviour of each, and grep for new uses of `player.`.

**`audio_pump()` becomes the status poll.** Ask Sonos for its state about once a second, return
at once otherwise, and detect track changes and the end of the queue there. A slow or missing
speaker must not freeze the buttons, so use short timeouts and tolerate failures. Someone may
also pause or skip from the Sonos app; follow what the speaker reports. Treat TRANSITIONING as
still playing, or the screensaver and the resume logic in `main_loop` will misfire.

**Queue the whole show** when it starts, for the smoothest track changes. One request per track
may be slow over 20+ tracks, so consider starting after the first few and adding the rest from
`audio_pump()`. If the user picks another show meanwhile, drop the remaining additions.

**Choose the output.** Add "Output" to `CONFIG_CHOICES` in `livemusic.py` and handle it in
`configure()`: this device, or a room from discovery, using `utils.select_option`. In `run()`,
create the matching player. If the saved room cannot be found, say so on screen and use local
playback.

## Traps in this codebase

- **State keys are filtered.** `utils.load_livemusic_state` rebuilds the state from a fixed list
  of keys, so a new `sonos_room` key is silently lost unless it is added there, in both branches.
  Save the room's UID, since IP addresses change.
- **The HTTP client is limited.** `async_urequests` computes Content-Length from the number of
  characters, not bytes, and joins the body as `str`. Non-ASCII titles would send a wrong length;
  encode those characters as XML references such as `&#233;`. It also blocks until it finishes,
  and `timeout` defaults to 10 s for POST.
- **New files must be listed in `timemachine/package.json`**, or "Update Code" will not install
  them and the import will fail. Bump `.VERSION` too.
- **Volume buttons.** Rewind and FFwd change the volume only while the screen is off (press the
  Month knob); otherwise they change tracks. `run()` applies the saved volume at startup, which
  must not make a Sonos room suddenly loud.
- **Power** pauses the player and turns the screen off. That should pause Sonos too.
- **Plex URLs contain the user's Plex token**, and Sonos would receive it. Plex addresses may also
  be unreachable for Sonos. Support archive.org only at first, and tell the user when a show
  comes from Plex.
- Only `livemusic.py` is in scope, not the classical, 78rpm or plexalbums apps.

## Testing and release

- Test the player on a computer against a fake speaker (a small HTTP server that answers these
  SOAP calls), including timeouts, errors, and changes made from the Sonos app.
- The device's USB port carries no data, so there is no serial console. Updates go over Wi-Fi:
  push to the fork with `git push fork main`, then Config Menu > Update Code, and
  press Select when prompted. Ask the user before pushing.
- Avoid changing `boot.py`, `main.py`, `board.py` and startup code in `utils.py` beyond the state
  keys above. They keep the Config Menu working, which is the way back from a bad update. Never
  use Update Firmware for this.

## Done when

- A show picked on the Micro plays in the chosen Sonos room, in order, to the end.
- Play/pause, stop, skip, volume and power all act on Sonos.
- The screen and the screensaver follow Sonos, including changes made in the Sonos app.
- Unplugging the speaker does not freeze or crash the Micro.
- With "this device" selected, playback is unchanged.
