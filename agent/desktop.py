"""The desktop app (D57): a "Job Agent" icon you double-click.

    uv run python -m agent make-app            # build desktop/Job Agent.app and put a shortcut on the Desktop

Double-clicking it: if the agent is not running yet, start it in the background (scheduled tasks +
dashboard, the same as `agent run`), wait until the dashboard answers, then open the dashboard in a
window of its own (Chrome's app window: no address bar, no tabs). If the agent already runs, just
open the window. Closing the window leaves the agent running (it has scheduled work to do); the
dashboard's pause switch stops its tasks.

The app lives in the project (desktop/, not in git: it is built from desktop/icon.svg); only a
Finder alias goes on the Desktop. Mac only for now; Windows gets its own shortcut when the agent
moves there. Nothing here touches files outside the project except that one alias.
"""
from __future__ import annotations

import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from agent.paths import ROOT

DESKTOP_DIR = ROOT / "desktop"
APP_NAME = "Job Agent"
ICON_SVG = DESKTOP_DIR / "icon.svg"
PORT = 8000

LAUNCHER = r"""#!/bin/bash
# Job Agent: start the agent if it is not running, then open the dashboard in its own window.
# Built by `agent make-app` (agent/desktop.py); the project is four folders up from this file.
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../../../.." && pwd)"
PORT=__PORT__
URL="http://127.0.0.1:$PORT"
LOG="$ROOT/data/logs/desktop-app.log"
mkdir -p "$ROOT/data/logs"

UV=""
for c in "$HOME/.local/bin/uv" /opt/homebrew/bin/uv /usr/local/bin/uv "$(command -v uv 2>/dev/null)"; do
  if [ -n "$c" ] && [ -x "$c" ]; then UV="$c"; break; fi
done

running() { curl -s --max-time 2 "$URL/api/ping" | grep -q '"app":"job-agent"'; }

if ! running; then
  if [ -z "$UV" ]; then
    osascript -e 'display alert "Job Agent" message "找不到 uv，无法启动。请在终端里运行 uv run python -m agent run。\nuv was not found: run `uv run python -m agent run` in Terminal."'
    exit 1
  fi
  osascript -e 'display notification "正在启动，大约十几秒… / Starting, about 15 seconds…" with title "Job Agent"' >/dev/null 2>&1
  # JOB_AGENT_MODE=web starts only the dashboard (used when testing the app); normally the whole agent runs
  cd "$ROOT" && nohup "$UV" run python -m agent "${JOB_AGENT_MODE:-run}" --port "$PORT" >> "$LOG" 2>&1 &
  for i in $(seq 1 60); do
    sleep 1
    if running; then break; fi
  done
  if ! running; then
    osascript -e "display alert \"Job Agent\" message \"启动失败，详情见 data/logs/desktop-app.log\nCould not start: see data/logs/desktop-app.log\""
    exit 1
  fi
fi

if [ -d "/Applications/Google Chrome.app" ]; then
  # One window at a time (D82): if the Job Agent window is already open, bring it to the front instead of
  # opening another. Only a minimized window, or none, opens a new one (an older window then closes itself).
  WPID="$(pgrep -f -- "--user-data-dir=$ROOT/data/app-window --window-size" | head -1)"
  if [ -n "$WPID" ] && [ "$(osascript -l JavaScript - "$WPID" <<'JS' 2>/dev/null
function run(argv) {
  ObjC.import('CoreGraphics'); ObjC.import('AppKit');
  var pid = parseInt(argv[0], 10), list = ObjC.castRefToObject($.CGWindowListCopyWindowInfo(1, 0));
  for (var i = 0; i < list.count; i++) {
    var w = list.objectAtIndex(i);
    if (w.objectForKey('kCGWindowOwnerPID').intValue === pid && w.objectForKey('kCGWindowLayer').intValue === 0
        && w.objectForKey('kCGWindowBounds').objectForKey('Height').intValue > 200) {
      $.NSRunningApplication.runningApplicationWithProcessIdentifier(pid).activateWithOptions(3);
      return 'shown';
    }
  }
  return 'none';
}
JS
)" = "shown" ]; then
    exit 0
  fi
  open -na "Google Chrome" --args --app="$URL" --user-data-dir="$ROOT/data/app-window" --window-size=1440,920 \
    --no-first-run --no-default-browser-check
else
  open "$URL"
fi
"""


def render_icon_pngs(svg: Path, out_dir: Path) -> Path:
    """icon.svg -> a 1024 px PNG with a transparent background, drawn by the installed Chrome."""
    from playwright.sync_api import sync_playwright
    out = out_dir / "icon_1024.png"
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = b.new_page(viewport={"width": 1024, "height": 1024})
            page.set_content(f"<html><body style='margin:0;background:transparent'>{svg.read_text(encoding='utf-8')}</body></html>")
            page.locator("svg").screenshot(path=str(out), omit_background=True)
        finally:
            b.close()
    return out


def make_icns(png: Path, dest: Path) -> Path:
    """The sizes macOS wants, then iconutil (both tools come with macOS)."""
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "icon.iconset"
        iconset.mkdir()
        for size in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                px = size * scale
                name = f"icon_{size}x{size}{'@2x' if scale == 2 else ''}.png"
                subprocess.run(["sips", "-z", str(px), str(px), str(png), "--out", str(iconset / name)],
                               check=True, capture_output=True)
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(dest)], check=True, capture_output=True)
    return dest


INFO = {"CFBundleName": APP_NAME, "CFBundleDisplayName": APP_NAME, "CFBundleIdentifier": "local.job-agent.launcher",
        "CFBundleExecutable": "job-agent", "CFBundleIconFile": "icon", "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": "1.0", "LSMinimumSystemVersion": "11.0", "NSHighResolutionCapable": True, "LSUIElement": False}


def up_to_date(app: Path, port: int, icon_src: Path = ICON_SVG) -> bool:
    """The macOS permission the user gave (Full Disk Access) belongs to this exact build: rebuild only
    when something in it would really change."""
    try:
        script = (app / "Contents" / "MacOS" / "job-agent").read_text(encoding="utf-8")
        info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
        icns = app / "Contents" / "Resources" / "icon.icns"
        return script == LAUNCHER.replace("__PORT__", str(port)) and info == INFO and icns.stat().st_mtime >= icon_src.stat().st_mtime
    except (OSError, ValueError):
        return False


def build_mac_app(dest_dir: Path = DESKTOP_DIR, port: int = PORT, icon_png: Path | None = None, force: bool = False) -> Path:
    app = dest_dir / f"{APP_NAME}.app"
    if not force and up_to_date(app, port, icon_png or ICON_SVG):
        return app
    if app.exists():
        shutil.rmtree(app)                            # rebuilt from the sources in this folder
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "Resources").mkdir()
    script = app / "Contents" / "MacOS" / "job-agent"
    script.write_text(LAUNCHER.replace("__PORT__", str(port)), encoding="utf-8")
    script.chmod(0o755)
    with tempfile.TemporaryDirectory() as tmp:
        png = icon_png or render_icon_pngs(ICON_SVG, Path(tmp))
        make_icns(png, app / "Contents" / "Resources" / "icon.icns")
    with (app / "Contents" / "Info.plist").open("wb") as fh:
        plistlib.dump(INFO, fh)
    # a signature (ad hoc, this computer only) so macOS can remember the permission given to it
    subprocess.run(["xattr", "-cr", str(app)], check=False, capture_output=True)
    subprocess.run(["codesign", "--force", "--deep", "-s", "-", str(app)], check=False, capture_output=True)
    subprocess.run(["touch", str(app)], check=False)   # Finder picks up the new icon
    return app


def desktop_alias(app: Path) -> Path:
    """A Finder alias to the app on the Desktop (replaces an older one with the same name)."""
    desktop = Path.home() / "Desktop"
    alias = desktop / APP_NAME
    if alias.exists() or alias.is_symlink():
        is_alias = alias.is_file() and alias.read_bytes()[:4] == b"book"      # Finder alias (bookmark) files start so
        if not is_alias:                              # something of the user's with the same name: leave it alone
            raise FileExistsError(f"{alias} already exists and is not a shortcut made by job-agent")
        alias.unlink()
    script = (f'tell application "Finder" to make alias file to (POSIX file "{app}" as alias) '
              f'at (POSIX file "{desktop}" as alias) with properties {{name:"{APP_NAME}"}}')
    subprocess.run(["osascript", "-e", script], check=True, capture_output=True)
    return alias


def make_app(alias: bool = True, force: bool = False) -> tuple[Path, Path | None]:
    if sys.platform != "darwin":
        raise RuntimeError("the desktop app is Mac only for now (Windows comes with the move, D57)")
    app = build_mac_app(force=force)
    return app, desktop_alias(app) if alias else None
