# litestream
Time Machine live music streaming for microcontroller

## About This Fork

This is [vikrum/litestream](https://github.com/vikrum/litestream), a fork of
[eichblatt/litestream](https://github.com/eichblatt/litestream). It adds a screensaver and
Sonos support to the live music app. **Config Menu > Update Code** installs from this fork.

### Screensaver

After 30 seconds of playing without a button press or knob turn, the 160x128 screen shows a
full-screen animation. Touch any control to get the show back. This is the one on the device:

<img src="screensaver/stealie-16-colors.gif" width="480" alt="Skeletons in top hats marching under a Steal Your Face skull, in 16 colors">

The other versions are in [`screensaver/`](screensaver). They have more than the 16 colors the
player supports, so they need converting before they can go on the device:

| `stealie-parade.gif` | `stealie-32-colors.gif` |
|---|---|
| <img src="screensaver/stealie-parade.gif" width="320" alt="The same parade in full color"> | <img src="screensaver/stealie-32-colors.gif" width="320" alt="The same parade in 32 colors"> |
| **`electric-parade.gif`** | **`parade.gif`** |
| <img src="screensaver/electric-parade.gif" width="320" alt="Skeletons marching under a tie-dye skull"> | <img src="screensaver/parade.gif" width="320" alt="A skeleton in a striped top hat above a row of dancing bears"> |

To use your own 160x128 GIF, see [tools/LOGO.md](tools/LOGO.md).

### Sonos Support

Play shows on a Sonos room on the same network. The speaker streams the show itself, and the
device works as the remote control.

1. Hold **Stop** for about a second to list the rooms.
2. Turn the **Year** knob to a room and press **Select**. The choice is remembered.
3. Press **Play/Pause** to start the show there.

The buttons work as usual, and the screen follows changes made in the Sonos app. Starting a show
replaces that room's Sonos queue, and shows from Plex can't play on Sonos. See
[Playing on Sonos](docs/interface_livemusic.md#playing-on-sonos) for the details.

#### Volume

1. Press the **Month** knob to turn the screen off. The music keeps playing.
2. Press **FFwd** for louder or **Rewind** for quieter. Each press changes the room's volume by 3
   out of 100. With the screen on, these buttons skip tracks instead.
3. Turn any knob to bring the screen back. This can change the date at the top, but not the show
   that is playing.

The Sonos app works too, and the two can be mixed: the device always adjusts from the room's
current volume. In a group, it changes only the room you picked, so use the app for the others.

The device uses the speaker's local `RenderingControl` service on port 1400, without a Sonos
account. To change the step size, edit `VOLUME_STEP` in
[`timemachine/sonosPlayer.py`](timemachine/sonosPlayer.py).

## Firmware Compatibility

If Classical requires firmware features missing from the device, an on-screen
warning appears and live music opens instead. **Config Menu > Update Firmware**
remains available. The saved app choice is preserved, so Classical can load
again after a compatible firmware update.

## Live Music Artist Setup

In **Config Menu > Artists**, add or remove artists using **Add Another** or
**Remove Another** to keep editing. **Finished** returns to the Artists menu,
as do artist presets. **Continue** (or Stop) from Artists returns to live music
without rebooting. Changes are saved as you make them. Cancelling an add/remove
selection returns to Artists without undoing saved changes.

## Plex Album Browser

The bare-bones `plexalbums` app shares Plex accounts and connection logic with
`livemusic`, but selects its own music libraries through its Plex configuration
menu. Here, "collection" means those selected music libraries, not a Plex
collection-tag filter. Album titles do not need dates.

Existing `livemusic` library selections are preserved. `plexalbums` starts with
none selected: add libraries from its **Plex > Add Library** menu. Selecting or
removing a library affects only the current app. Accounts are shared, so deleting
an account removes its library selections from both apps.

- Left knob: album artists, alphabetically (case-insensitive).
- The Artist page starts with up to 15 recently played artists, newest first,
  followed by the complete alphabetical list (including those recent artists).
  History is saved in the `plexalbums` state and updated when playback starts.
- Center knob: that artist's albums, oldest release first using Plex release
	date/year metadata. Unknown dates sort last; ties sort by title.
  Opening Albums from the Artist page starts on the first album; subsequent
  knob turns advance the selection. Returning from Tracks preserves the album.
- Right knob: playable tracks, in disc/track order.
- Turning Artist or Album immediately changes the next knob's choices and resets
	the child selections. Browsing does not interrupt current playback.
- Select on Artist opens Albums; Select on Album plays from the beginning;
	Select on Track plays from that track through the rest of the album.
- Play/Pause controls the current playlist. Stop, Rewind, and Fast Forward use
	the existing audio player. Left knob press hides the screen; Center/Right
	knob presses open Albums/Tracks. Rewind/Fast Forward adjust volume when the
	screen is hidden. Hold Power to return to configuration.
- A red triangle indicates playback; two red bars indicate pause. The icon is
  at the lower-right above the knob labels on browsing, track-list, and cover
  screens, and disappears when stopped. Track text is clipped above the icon
  row so long or multiline titles cannot overlap it.
- When paused or stopped, the screen turns off after 30 minutes without any
  button or knob activity. Playback keeps the idle timer reset.
- Completing an album or playlist stops playback and rewinds the current
  playlist to its first track, ready for Play/Pause to start it again.
- During playback, after five seconds without control activity, other controls are checked
  every 50 ms while Play/Pause and Stop remain checked each audio-pump cycle.
  Normal polling resumes when activity is detected or playback is paused or stopped.

In Dev Mode, use **Choose App > plexalbums**, or run `import plexalbums;
plexalbums.run()` on the device. Normal non-dev startup remains `livemusic`.
The app remembers artist, album, and volume separately from the other apps.

Startup loads album metadata from the selected libraries to build the artist
and album lists. Track lists and cover art remain deferred until needed.
The catalog is held in RAM for the current run, not cached on disk.

When available, Plex cover art is resized and downloaded before playback starts.
After 30 seconds showing the playing tracks, the screen switches to the cover.
Turning a knob returns to browsing. Missing artwork, download errors, or firmware
without JPEG display support leave the track list visible. Only the current
cover is stored, in `/config/plexalbums_cover.jpg`.

MP3 and Ogg tracks stream directly. FLAC and M4A tracks (including AAC and ALAC
in M4A files) are transcoded by Plex to MP3 at 320 kbps.

Pausing stops audio output but continues buffering until the buffers are full.

Serial logs may contain Plex tokens. Treat them as sensitive and remove tokens
before sharing them.

## History
This project is a continuation of the deadstream project (https://github.com/eichblatt/deadstream)
but designed to work on a microcontroller like the ESP32.
