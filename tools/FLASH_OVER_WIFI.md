# Installing a custom build on a Time Machine Micro over Wi‑Fi

How to put your own `litestream` build on a **Micro Time Machine** (ESP32‑S3) when
USB data isn't available, by turning this Mac into a Wi‑Fi hotspot and serving the
code locally.

## Why this is needed

- The Micro's **USB‑C port is power‑only** on this unit — the Mac never saw a USB
  serial device (not even the ESP32‑S3's always‑on USB‑Serial‑JTAG), so `mpremote`
  / `esptool` / Thonny can't reach it. Data may be on the USB‑A socket or the 10‑pin
  header; confirm the wiring with help@spertilo.net before touching those.
- The stock **"Update Code"** only downloads from `raw.githubusercontent.com`. It has
  no menu option to change the source, and **the firmware does not verify TLS certs**
  (`requests` uses `CERT_NONE`), so a local HTTPS server with a self‑signed cert works.
- This is a one‑time **bootstrap**: once your fork‑pointing build is installed, the
  Micro updates straight from your fork over normal Wi‑Fi and none of this is needed
  again.

> Security note: because certs aren't verified, anyone who controls the network the
> Micro is on could feed it fake code. Only run updates on a network you trust.

## What makes the interception work

The hotspot's DNS **ignores `/etc/hosts`**, so hostname spoofing does nothing for
clients. The real lever is a **pf redirect** that sends *all* port‑443 traffic from
hotspot clients to the local server, regardless of hostname. The server is
owner/branch‑agnostic: it serves this checkout for any `/<owner>/litestream/<branch>/<file>`
request, plus the one Grateful Dead show‑list file the post‑update self‑test fetches.

## Prerequisites

- A **wired uplink** for the Mac (USB/Thunderbolt Ethernet). The Mac can't be a
  Wi‑Fi client and a Wi‑Fi hotspot at once, and you want to stay online. On this
  setup the uplink was **en4** (USB 10/100/1000 LAN).
- Python 3 (system `python3` is fine) and `openssl` (preinstalled on macOS).
- The show‑list cache file (committed under `tools/cache/`, or re‑fetch it — step 2).

## Steps

### 1. Start the Wi‑Fi hotspot

System Settings → General → Sharing → **Internet Sharing**:
- **Share your connection from:** your wired uplink (e.g. *USB 10/100/1000 LAN*) —
  **not** Wi‑Fi, and make sure its cable is plugged in and `status: active`.
- **To devices using:** **Wi‑Fi**. Set **Wi‑Fi Options…** to a 2.4 GHz channel
  (1–11) with **WPA2/WPA3** and a simple password (you'll type it with the knobs).
- Toggle Internet Sharing on. Confirm the AP is up:
  ```sh
  ifconfig bridge100 | awk '/inet /{print $2}'   # expect 192.168.2.1
  ```
  (If the AP won't start, the chosen source has no link — fix that first.)

### 2. Pre‑fetch the show list (only if `tools/cache/` is missing it)

The post‑install self‑test downloads the Grateful Dead show list; serve it locally so
no internet is needed during the test:
```sh
cd ~/src/litestream
curl -f --create-dirs -o tools/cache/GratefulDead_vcs.json \
  https://storage.googleapis.com/spertilo-data/vcs/GratefulDead_vcs.json
```

### 3. Start the local update server

Serves this working tree over HTTPS on the hotspot IP (self‑signed cert, generated
on the fly). Needs `sudo` for port 443. **Leave it running** in its own terminal:
```sh
sudo python3 ~/src/litestream/tools/serve_update.py
# -> Serving v2.3.1-... on 0.0.0.0:443
```

### 4. Add the pf redirect (port 443 from hotspot clients → local server)

Loaded as a sub‑anchor of `com.apple`, which the main ruleset's `rdr-anchor "com.apple/*"`
already evaluates — so Internet Sharing's own NAT rules are left untouched.
```sh
echo 'rdr pass on bridge100 inet proto tcp from any to any port 443 -> 192.168.2.1 port 443' \
  | sudo pfctl -a com.apple/tm -f -

# verify (should list the rule; main ruleset should still show the com.apple anchors):
sudo pfctl -a com.apple/tm -s nat
sudo pfctl -s nat
```

### 5. Test the redirect with a phone (before the Micro)

Join the hotspot with a phone, open
`https://raw.githubusercontent.com/vikrum/litestream/main/.VERSION`.
A **certificate warning** = the redirect is working (tap through to see the version).
While the redirect is on, *all* HTTPS from hotspot devices goes to the local server,
so don't browse anything else on that phone meanwhile.

### 6. Update the Micro

1. Join the hotspot: Config Menu (hold **Power**) → **Wifi → Remove Wifi**, pick the
   hotspot, enter the password. (It may run button‑test / knob calibration — normal.)
2. Config Menu → **Update Code**.
3. Watch the server log: `package.json` 200, then ~38 files 200, then after the reboot
   `GET /spertilo-data/vcs/GratefulDead_vcs.json 200` (the self‑test).
4. When the screen says **"Press Select Button"**, press **Select** to commit. If you
   don't, the Micro keeps its old code (safe — this can't brick it).
5. It reboots into the new build; the boot screen shows the new version.

Leave the hotspot + server up until the version is confirmed (the self‑test needs them).

### 7. Tear down

```sh
# remove the pf redirect
sudo pfctl -a com.apple/tm -F nat

# stop the server: Ctrl-C in its terminal

# turn off Internet Sharing: System Settings → Sharing → Internet Sharing (off)

# put the Micro back on your normal Wi-Fi: Config Menu → Wifi → Remove Wifi → pick home
```
(We never relied on `/etc/hosts`; if you added a line there, remove it too.)

## After bootstrap: normal updates from your fork

The installed build points `update_code()` / `update_firmware()` at
`vikrum/litestream` (branch **main** in prod, **dev** in dev mode). To ship a new
build, push to the fork and run **Update Code** on the Micro over normal Wi‑Fi:
```sh
cd ~/src/litestream
git switch main
# edit .VERSION and code...
git commit -am "..."
git push fork main
```

## Files

- `tools/serve_update.py` — local HTTPS server (owner/branch‑agnostic + show‑list).
- `tools/deploy.py` — USB installer via `mpremote` (unused here; needs a USB data path).
- `tools/cache/GratefulDead_vcs.json` — cached show list for the self‑test.

## Key facts / gotchas

- Hotspot DNS ignores `/etc/hosts`; the **pf rdr rule** is what redirects.
- Port 53 on the AP is held by macOS's sharing DNS proxy — can't run our own DNS there.
- The Micro's `getaddrinfo` on this build returned only IPv4; the hotspot has no IPv6,
  so the v4 redirect catches everything. If a future build prefers IPv6, revisit this.
- `update_firmware` is intentionally left out of this flow — a bad firmware write is
  hard to recover without a working USB data path.
