# /// script
# requires-python = ">=3.9"
# dependencies = ["mpremote==1.29.0", "pyserial"]
# ///
"""Install this checkout on a Time Machine Micro over USB.

    uv run tools/deploy.py --dry-run     # stage the files only
    uv run tools/deploy.py [--port /dev/cu.usbmodemXXXX]

Files go to /test_download, as "Update Code" does. After the reboot, boot.py tests
them and prompts "Press Select Button". Without that press, the old code is kept.
"""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import serial
from serial.tools import list_ports

ROOT = Path(__file__).resolve().parent.parent
PREFIX = "github:vikrum/litestream/"
ESPRESSIF_VID = 0x303A


def stage(dest):
    """Copy the files listed in package.json, taking them from this checkout."""
    urls = json.loads((ROOT / "timemachine/package.json").read_text())["urls"]
    for target, url in urls:
        if not url.startswith(PREFIX):
            sys.exit(f"Unexpected url in package.json: {url}")
        out = dest / target
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / url[len(PREFIX):], out)
    size = sum(f.stat().st_size for f in dest.rglob("*") if f.is_file())
    print(f"Staged {len(urls)} files, {size / 1024:.0f} KB, version {(dest / '.VERSION').read_text()}")


def find_port():
    ports = [p.device for p in list_ports.comports() if p.vid == ESPRESSIF_VID]
    if len(ports) != 1:
        sys.exit(f"Expected one Espressif USB device, found {ports}. Check the cable, or use --port.")
    return ports[0]


def interrupt(port):
    """Stop the app. The first Ctrl-C only drops into the Config Menu, so send several."""
    with serial.Serial(port, 115200, timeout=1) as s:
        for _ in range(4):
            s.write(b"\x03")
            time.sleep(2.5)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "test_download"
        stage(src)
        if args.dry_run:
            return
        port = args.port or find_port()

        def mpremote(*cmd):
            # "resume" skips the soft reset, which would run boot.py and restart the app.
            subprocess.run([sys.executable, "-m", "mpremote", "connect", port, "resume", *cmd], check=True)

        interrupt(port)
        # Clear leftovers from an earlier attempt; boot.py rejects a package marked "tried".
        clean = "import utils; utils.remove_dir('/test_download')"
        mpremote("exec", clean)
        try:
            mpremote("fs", "cp", "-r", str(src), ":/test_download")
        except (subprocess.CalledProcessError, KeyboardInterrupt):
            print("Copy failed; removing the partial copy")
            mpremote("exec", clean)
            raise
        mpremote("reset")
    print('Copied. When the device shows "Press Select Button", press Select to install.')


if __name__ == "__main__":
    main()
