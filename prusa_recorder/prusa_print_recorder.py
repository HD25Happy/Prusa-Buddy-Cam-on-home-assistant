#!/usr/bin/env python3
"""
Prusa print recorder
====================

Watches your Prusa printer through PrusaLink (on your local network) and
records the Buddy3D camera while a print is running.

  * Print starts          -> the recording from the last good print is deleted
                             and a new recording starts.
  * Print FINISHED fine   -> the video is kept in  recordings/last_print/
                             and deleted automatically when the next print starts.
  * Print STOPPED / ERROR -> the video is saved in  recordings/saved/
  * Printer goes offline  -> (power loss, crash)   and is never deleted.
  * Printer needed ATTENTION during the print (filament runout, crash
    detection ...) -> the video is also saved, even if the print finished.

Requirements
------------
  1. Python 3.8+          https://www.python.org/downloads/
  2. ffmpeg on your PATH   https://ffmpeg.org/download.html
                           (Windows: `winget install ffmpeg`,
                            Raspberry Pi / Linux: `sudo apt install ffmpeg`)
  3. The requests library: `pip install requests`
  4. RTSP turned ON for the camera: Prusa app -> your printer -> Camera ->
     cogwheel -> "RTSP stream on local network". Test it in VLC first:
     Media -> Open Network Stream -> rtsp://CAMERA-IP/live

Fill in the SETTINGS below, then run:   python prusa_print_recorder.py
Leave it running (on a PC or a Raspberry Pi that stays on).
"""

import datetime
import hashlib
import logging
import math
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

try:
    import requests
    from requests.auth import HTTPDigestAuth
except ImportError:
    sys.exit("Missing library. Run:  pip install requests")

# =============================== SETTINGS ===================================

PRINTER_IP = "192.168.1.50"           # IP of the printer (shown on the printer: Settings > Network)

# PrusaLink login. On MK4/Core One/XL/MINI the user is "maker" and the
# password is shown on the printer under Settings > Network > PrusaLink.
PRUSALINK_USER = "maker"
PRUSALINK_PASSWORD = "PUT-PASSWORD-HERE"
PRUSALINK_API_KEY = ""                # Only if your printer uses an API key instead. Leave "" otherwise.

CAMERA_RTSP_URL = "rtsp://192.168.1.51/live"   # IP of the Buddy3D camera (see your router or the Prusa app)

RECORDINGS_DIR = Path(__file__).resolve().parent / "recordings"

POLL_SECONDS = 3            # how often to ask the printer for its state
POST_ROLL_SECONDS = 15      # keep recording this long after an error / stop
SEGMENT_SECONDS = 300       # video is recorded in 5-minute pieces (safe if anything crashes)

# 0 = keep the whole print.  60 = only keep the last 60 minutes before the
# error (saves a lot of disk space on long prints: HD video is ~1-2 GB per hour).
KEEP_MINUTES = 0

# Optional phone notification with the free ntfy app (https://ntfy.sh).
# Pick a long random topic name, subscribe to it in the app, and put it here.
NTFY_TOPIC = ""

# Optional: upload saved videos (failed / stopped prints) to Google Drive with
# rclone (https://rclone.org). Run `rclone authorize "drive"` on a PC with a
# browser, log in to Google, and paste the JSON it prints here.
GDRIVE_TOKEN = ""
# Your own Google client ID/secret, if you made one (see DOCS.md). Must be the
# same ones you gave to `rclone authorize "drive" "id" "secret"`.
GDRIVE_CLIENT_ID = ""
GDRIVE_CLIENT_SECRET = ""
GDRIVE_FOLDER = "Prusa recordings"
GDRIVE_KEEP_LOCAL_COPY = False        # False = delete the video here once it is on Google Drive
# Send EVERY print to Google Drive as clips of CLIP_MINUTES, each uploaded as
# soon as it is done, into a folder per print: "<print name> - <start time>".
GDRIVE_ALL_PRINTS = False
CLIP_MINUTES = 60
RCLONE = "rclone"
RCLONE_CONFIG = Path(__file__).resolve().parent / "rclone.conf"

OFFLINE_POLLS_BEFORE_SAVING = 20      # 20 x 3 s = 1 minute without answer -> save video
FFMPEG = "ffmpeg"                     # or the full path to ffmpeg(.exe)

# ============================================================================

# When running as a Home Assistant app, the settings come from the app's
# Configuration page (/data/options.json) instead of the values above.
import json
import os

HA_OPTIONS = Path("/data/options.json")
HA_NOTIFY_SERVICE = ""
CREATE_DASHBOARD = False
DASHBOARD_CAMERA = ""
if HA_OPTIONS.exists():
    _o = json.loads(HA_OPTIONS.read_text())
    PRINTER_IP = _o.get("printer_ip", PRINTER_IP)
    PRUSALINK_USER = _o.get("prusalink_user", PRUSALINK_USER)
    PRUSALINK_PASSWORD = _o.get("prusalink_password", PRUSALINK_PASSWORD)
    PRUSALINK_API_KEY = _o.get("prusalink_api_key", "") or ""
    CAMERA_RTSP_URL = _o.get("camera_rtsp_url", CAMERA_RTSP_URL)
    KEEP_MINUTES = int(_o.get("keep_minutes", 60))
    POST_ROLL_SECONDS = int(_o.get("post_roll_seconds", POST_ROLL_SECONDS))
    HA_NOTIFY_SERVICE = (_o.get("notify_service", "") or "").replace("notify.", "")
    NTFY_TOPIC = _o.get("ntfy_topic", "") or ""
    GDRIVE_TOKEN = (_o.get("gdrive_token", "") or "").strip()
    GDRIVE_CLIENT_ID = (_o.get("gdrive_client_id", "") or "").strip()
    GDRIVE_CLIENT_SECRET = (_o.get("gdrive_client_secret", "") or "").strip()
    CREATE_DASHBOARD = bool(_o.get("create_dashboard", True))
    DASHBOARD_CAMERA = (_o.get("dashboard_camera", "") or "").strip()
    GDRIVE_FOLDER = (_o.get("gdrive_folder", "") or "").strip() or GDRIVE_FOLDER
    GDRIVE_KEEP_LOCAL_COPY = bool(_o.get("gdrive_keep_local_copy", False))
    GDRIVE_ALL_PRINTS = bool(_o.get("gdrive_all_prints", True))
    CLIP_MINUTES = int(_o.get("clip_minutes", 60))
    RECORDINGS_DIR = Path("/media/prusa_recorder")
    RCLONE_CONFIG = Path("/data/rclone.conf")
SUPERVISOR_TOKEN = os.environ.get("SUPERVISOR_TOKEN", "")

WORK_DIR = RECORDINGS_DIR / "_recording_now"
LAST_OK_DIR = RECORDINGS_DIR / "last_print"
SAVED_DIR = RECORDINGS_DIR / "saved"
CLIPS_DIR = RECORDINGS_DIR / "clips_to_upload"

ACTIVE_STATES = {"PRINTING", "PAUSED", "ATTENTION", "BUSY"}

logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
log = logging.getLogger("recorder")


# ------------------------------- printer ------------------------------------

class Printer:
    def __init__(self):
        self.s = requests.Session()
        if PRUSALINK_API_KEY:
            self.s.headers["X-Api-Key"] = PRUSALINK_API_KEY
        else:
            self.s.auth = HTTPDigestAuth(PRUSALINK_USER, PRUSALINK_PASSWORD)
        self.base = f"http://{PRINTER_IP}/api/v1"
        self._warned_auth = False

    def state(self):
        """Return the printer state as a string (PRINTING, FINISHED, ...) or None if unreachable."""
        try:
            r = self.s.get(f"{self.base}/status", timeout=5)
            if r.status_code == 401:
                if not self._warned_auth:
                    log.error("PrusaLink says wrong password / API key (401). Check SETTINGS.")
                    self._warned_auth = True
                return None
            r.raise_for_status()
            return str(r.json()["printer"]["state"]).upper()
        except Exception as e:
            log.debug("status failed: %s", e)
            return None

    def job_name(self):
        try:
            r = self.s.get(f"{self.base}/job", timeout=5)
            if r.status_code != 200:
                return ""
            f = r.json().get("file", {}) or {}
            name = f.get("display_name") or f.get("name") or ""
            return re.sub(r"\.(b?gcode|bgc)$", "", name, flags=re.I)
        except Exception:
            return ""


# ------------------------------- recorder -----------------------------------

class Recorder:
    def __init__(self, work_dir: Path, segment_seconds=SEGMENT_SECONDS):
        self.work = work_dir
        self.segment_seconds = segment_seconds
        self.clip_no = 0
        self.proc = None
        self.last_start = 0.0
        self.ffmpeg_log = RECORDINGS_DIR / "ffmpeg.log"

    def segments(self):
        return sorted(p for p in self.work.glob("seg_*.ts") if p.stat().st_size > 0)

    def start(self):
        self.work.mkdir(parents=True, exist_ok=True)
        cmd = [FFMPEG, "-hide_banner", "-loglevel", "warning", "-nostdin"]
        if CAMERA_RTSP_URL.lower().startswith("rtsp"):
            cmd += ["-rtsp_transport", "tcp"]
        cmd += [
            "-i", CAMERA_RTSP_URL,
            "-map", "0:v", "-c", "copy",
            "-f", "segment", "-segment_time", str(self.segment_seconds),
            "-segment_format", "mpegts", "-reset_timestamps", "1",
            str(self.work / f"seg_{time.strftime('%Y%m%d_%H%M%S')}_%05d.ts"),
        ]
        # -nostdin: we stop ffmpeg with a signal/terminate instead of 'q'
        logf = open(self.ffmpeg_log, "ab")
        self.proc = subprocess.Popen(cmd, stdout=logf, stderr=logf)
        self.last_start = time.time()
        log.info("Camera recording started")

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def stop(self):
        if self.running():
            self.proc.terminate()          # ffmpeg closes the current piece cleanly
            try:
                self.proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None

    def keep_alive(self):
        """Restart ffmpeg if it died or stopped writing (camera Wi-Fi drop etc.)."""
        if time.time() - self.last_start < 20:
            return
        if not self.running():
            log.warning("Camera recording stopped - restarting (see recordings/ffmpeg.log)")
            self.start()
            return
        segs = self.segments()
        newest = segs[-1].stat().st_mtime if segs else self.last_start
        if time.time() - newest > 60:
            log.warning("No video data for 60 s - restarting camera recording")
            self.stop()
            self.start()

    def prune(self):
        if KEEP_MINUTES <= 0:
            return
        keep = math.ceil(KEEP_MINUTES * 60 / self.segment_seconds) + 1
        segs = self.segments()
        for p in segs[:-keep]:
            p.unlink(missing_ok=True)

    def export(self, dest: Path):
        """Join all pieces into one .mp4. Returns the path that was written."""
        segs = self.segments()
        if not segs:
            log.warning("No video was recorded (is the camera reachable?)")
            return None
        dest.parent.mkdir(parents=True, exist_ok=True)
        listfile = self.work / "list.txt"
        listfile.write_text("".join("file '%s'\n" % p.as_posix().replace("'", r"'\''") for p in segs))
        cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-nostdin",
               "-f", "concat", "-safe", "0", "-i", str(listfile),
               "-c", "copy", "-movflags", "+faststart", str(dest)]
        ok = subprocess.run(cmd).returncode == 0 and dest.exists() and dest.stat().st_size > 0
        if ok:
            return dest
        # Fallback: keep the raw pieces (they play in VLC)
        folder = dest.with_suffix("")
        folder.mkdir(parents=True, exist_ok=True)
        for p in segs:
            shutil.move(str(p), folder / p.name)
        log.warning("Could not join the video, kept the pieces in %s", folder)
        return folder

    def ship_clips(self, folder: Path, started, all_of_them=False, last_suffix=""):
        """Turn finished pieces into .mp4 clips in `folder` (for upload).
        Without all_of_them, the piece still being recorded is left alone.
        Returns how many clips were made."""
        segs = self.segments()
        if not all_of_them:
            segs = segs[:-1]
        folder.mkdir(parents=True, exist_ok=True)
        for i, seg in enumerate(segs):
            self.clip_no += 1
            start = started + datetime.timedelta(seconds=(self.clip_no - 1) * self.segment_seconds)
            name = f"{self.clip_no:02d} - {start:%H.%M}"
            if all_of_them and i == len(segs) - 1 and last_suffix:
                name += f" - {last_suffix}"
            tmp = self.work / "clip_tmp.mp4"
            cmd = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-nostdin", "-i", str(seg),
                   "-c", "copy", "-movflags", "+faststart", str(tmp)]
            if subprocess.run(cmd).returncode == 0 and tmp.exists() and tmp.stat().st_size > 0:
                shutil.move(str(tmp), folder / f"{name}.mp4")
                seg.unlink(missing_ok=True)
            else:
                shutil.move(str(seg), folder / f"{name}.ts")   # plays in VLC
            log.info("Clip ready for Google Drive: %s/%s", folder.name, name)
        return len(segs)

    def clear(self):
        if self.work.exists():
            shutil.rmtree(self.work, ignore_errors=True)


# -------------------------------- helpers -----------------------------------

def ha_call(domain, service, data):
    r = requests.post(f"http://supervisor/core/api/services/{domain}/{service}",
                      headers={"Authorization": f"Bearer {SUPERVISOR_TOKEN}"},
                      json=data, timeout=10)
    r.raise_for_status()


def notify(msg):
    log.info(msg)
    if SUPERVISOR_TOKEN:
        try:  # shows up under Notifications in the Home Assistant sidebar
            ha_call("persistent_notification", "create",
                    {"title": "Prusa printer", "message": msg, "notification_id": "prusa_recorder"})
            if HA_NOTIFY_SERVICE:   # e.g. mobile_app_your_phone -> push to the HA phone app
                ha_call("notify", HA_NOTIFY_SERVICE, {"title": "Prusa printer", "message": msg})
        except Exception as e:
            log.warning("Home Assistant notification failed: %s", e)
    if NTFY_TOPIC:
        try:
            requests.post(f"https://ntfy.sh/{NTFY_TOPIC}", data=msg.encode("utf-8"),
                          headers={"Title": "Prusa printer"}, timeout=10)
        except Exception as e:
            log.warning("Notification failed: %s", e)


def safe(name):
    return re.sub(r"[^A-Za-z0-9._ -]+", "_", name).strip()[:60] or "print"


def empty_folder(folder: Path):
    if folder.exists():
        for p in folder.iterdir():
            shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)


# ----------------------------- Google Drive ---------------------------------

class DriveUploader(threading.Thread):
    """Sends everything in the saved folder to Google Drive in the background,
    so a slow upload never holds up watching the printer. If an upload fails
    (no internet, Google down) it is tried again later; nothing is deleted here
    until rclone has confirmed the file is on Google Drive."""

    RETRY_SECONDS = 600
    AGE_SECONDS = 120    # skip files that are still being written

    def __init__(self, folder: Path, remote: str = "gdrive", clips: Path = None):
        super().__init__(daemon=True, name="drive-upload")
        self.folder = folder
        self.clips = clips
        self.dest = f"{remote}:{GDRIVE_FOLDER}"
        self.wake = threading.Event()
        # With "keep local copy" the files stay here, so remember what was sent.
        self.done_list = RCLONE_CONFIG.parent / "uploaded_to_drive.txt"

    @staticmethod
    def setup():
        """Write the rclone config. Returns True if Google Drive upload can be used."""
        if not GDRIVE_TOKEN:
            return False
        if shutil.which(RCLONE) is None:
            log.error("Google Drive upload is turned on, but rclone is not installed.")
            return False
        try:
            token = json.loads(GDRIVE_TOKEN)
            if "refresh_token" not in token:
                raise ValueError("no refresh_token in it")
        except Exception as e:
            log.error("The Google Drive token is not valid (%s). Paste the whole {...} line "
                      "that `.\\rclone authorize \"drive\"` printed.", e)
            return False
        RCLONE_CONFIG.parent.mkdir(parents=True, exist_ok=True)
        old = RCLONE_CONFIG.read_text() if RCLONE_CONFIG.exists() else ""
        # rclone refreshes the token and writes it back to this file. Only
        # overwrite it when a different token was pasted in the settings.
        marker = "# source-token: " + hashlib.sha256(
            (GDRIVE_TOKEN + GDRIVE_CLIENT_ID + GDRIVE_CLIENT_SECRET).encode()).hexdigest()[:16]
        if marker not in old:
            client = ""
            if GDRIVE_CLIENT_ID:
                client = f"client_id = {GDRIVE_CLIENT_ID}\nclient_secret = {GDRIVE_CLIENT_SECRET}\n"
            RCLONE_CONFIG.write_text(
                f"{marker}\n[gdrive]\ntype = drive\nscope = drive\n{client}"
                f"token = {json.dumps(token)}\n")
        return True

    def trigger(self):
        self.wake.set()

    def pending(self, folder=None):
        folder = folder or self.folder
        if not folder.exists():
            return []
        cutoff = time.time() - self.AGE_SECONDS
        done = set(self.done_list.read_text().splitlines()) if self.done_list.exists() else set()
        prefix = "" if folder == self.folder else folder.name + "/"
        if folder == self.folder:   # whole videos, or folders of pieces
            items = [p for p in folder.iterdir() if p.stat().st_mtime < cutoff]
        else:                       # clips inside a folder per print
            items = [p for p in folder.rglob("*") if p.is_file() and p.stat().st_mtime < cutoff]
        names = [prefix + p.relative_to(folder).as_posix() for p in items]
        return sorted(n for n in names if n not in done)

    def upload_once(self):
        self._upload(self.folder, announce=True)
        if self.clips:
            self._upload(self.clips, announce=False)

    def _upload(self, folder, announce):
        before = self.pending(folder)
        if not before:
            return
        verb = "copy" if GDRIVE_KEEP_LOCAL_COPY else "move"
        cmd = [RCLONE, verb, str(folder), self.dest, "--config", str(RCLONE_CONFIG),
               "--min-age", f"{self.AGE_SECONDS}s", "--retries", "3", "--low-level-retries", "10",
               "--log-level", "ERROR"]
        if verb == "move":
            cmd.append("--delete-empty-src-dirs")
        log.info("Uploading %d video(s) to Google Drive...", len(before))
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            log.warning("Google Drive upload failed, will try again in %d min: %s",
                        self.RETRY_SECONDS // 60, (r.stderr or "").strip()[-500:])
            return
        if verb == "move":
            folder.mkdir(parents=True, exist_ok=True)   # rclone may remove the empty folder
        else:
            with open(self.done_list, "a") as f:
                f.write("".join(n + "\n" for n in before))
        if announce:
            notify(f"Uploaded to Google Drive ({GDRIVE_FOLDER}): " + ", ".join(before))
        else:
            log.info("On Google Drive (%s): %s", GDRIVE_FOLDER,
                     ", ".join(n.split("/", 1)[-1] for n in before))

    def run(self):
        log.info("Google Drive upload is on (folder: %s)", GDRIVE_FOLDER)
        while True:
            woke = self.wake.wait(self.RETRY_SECONDS)
            self.wake.clear()
            if woke:
                time.sleep(self.AGE_SECONDS + 10)   # let the new video pass the age check
            try:
                self.upload_once()
            except Exception as e:
                log.warning("Google Drive upload error: %s", e)


# --------------------------------- main -------------------------------------

def main():
    if shutil.which(FFMPEG) is None and not Path(FFMPEG).exists():
        sys.exit("ffmpeg was not found. Install it and/or set FFMPEG in the settings.")
    for d in (RECORDINGS_DIR, LAST_OK_DIR, SAVED_DIR):
        d.mkdir(parents=True, exist_ok=True)

    printer = Printer()
    uploader = None
    if DriveUploader.setup():
        uploader = DriveUploader(SAVED_DIR, clips=CLIPS_DIR if GDRIVE_ALL_PRINTS else None)
        uploader.start()
        uploader.trigger()   # send anything left over from before
    clip_mode = bool(uploader and GDRIVE_ALL_PRINTS)
    if GDRIVE_ALL_PRINTS and not uploader:
        log.info("Every print to Google Drive is on, but Google Drive is not set up: "
                 "only failed / stopped prints are saved here.")
    if clip_mode:
        log.info("Every print goes to Google Drive in %d-minute clips", CLIP_MINUTES)
    rec = Recorder(WORK_DIR, CLIP_MINUTES * 60 if clip_mode else SEGMENT_SECONDS)
    if CREATE_DASHBOARD and SUPERVISOR_TOKEN:
        try:
            from printer_dashboard import DashboardThread
            DashboardThread(SUPERVISOR_TOKEN, Path("/data/dashboard_hash"), DASHBOARD_CAMERA).start()
        except Exception as e:
            log.warning("Dashboard could not start: %s", e)

    recording = False
    flagged = None
    job = ""
    started = None
    offline = 0
    last_state = None

    def begin():
        nonlocal recording, flagged, job, started
        empty_folder(LAST_OK_DIR)          # previous good print is not needed any more
        rec.clear()
        job = printer.job_name()
        started = datetime.datetime.now()
        flagged = None
        rec.clip_no = 0
        rec.start()
        recording = True
        log.info("Print started: %s", job or "(unknown file)")

    def print_folder():
        return CLIPS_DIR / f"{safe(job)} - {started:%Y-%m-%d %H.%M}"

    def finish(reason, save):
        nonlocal recording
        rec.stop()
        base = f"{started:%Y-%m-%d_%H-%M}_{safe(job)}"
        if clip_mode:
            rec.ship_clips(print_folder(), started, all_of_them=True, last_suffix=reason if save else "")
            uploader.trigger()
            if save:
                notify(f"Print problem ({reason}): {job}. The video goes to Google Drive: "
                       f"{GDRIVE_FOLDER}/{print_folder().name}")
            else:
                log.info("Print finished OK. Last clip goes to Google Drive.")
        elif save:
            out = rec.export(SAVED_DIR / f"{base}_{reason}.mp4")
            if out:
                notify(f"Print problem ({reason}): {job}. Video saved: {out}")
                if uploader:
                    uploader.trigger()
        else:
            out = rec.export(LAST_OK_DIR / f"{base}.mp4")
            log.info("Print finished OK. Video kept until next print: %s", out)
        rec.clear()
        recording = False

    # Leftovers from a previous run (recorder was closed / PC restarted)
    state = printer.state()
    if rec.segments():
        if state in ACTIVE_STATES:
            log.info("Continuing the recording of the print in progress")
            started, job = datetime.datetime.now(), printer.job_name()
            rec.start()
            recording = True
        else:
            started, job = datetime.datetime.now(), "unknown"
            finish("RECORDER_INTERRUPTED", save=True)

    log.info("Watching printer %s  (Ctrl+C to quit)", PRINTER_IP)
    try:
        while True:
            state = printer.state()

            if state is None:
                offline += 1
                if offline == 3:
                    log.warning("Printer not answering...")
                if recording and offline >= OFFLINE_POLLS_BEFORE_SAVING:
                    finish("PRINTER_OFFLINE", save=True)
                time.sleep(POLL_SECONDS)
                continue
            if offline >= 3:
                log.info("Printer is back")
            offline = 0

            if state != last_state:
                log.info("Printer state: %s", state)
                last_state = state

            if not recording:
                if state == "PRINTING":
                    begin()
            else:
                if state == "ATTENTION" and not flagged:
                    flagged = "ATTENTION"
                    notify("Printer needs attention - recording continues")

                if state in ("ERROR", "STOPPED"):
                    time.sleep(POST_ROLL_SECONDS)
                    finish(state, save=True)
                elif state == "FINISHED":
                    finish(flagged or "OK", save=bool(flagged))
                elif state in ACTIVE_STATES:
                    rec.keep_alive()
                    if clip_mode:
                        if rec.ship_clips(print_folder(), started):
                            uploader.trigger()
                    else:
                        rec.prune()
                else:  # IDLE / READY without FINISHED -> something odd happened
                    finish("ENDED_UNEXPECTEDLY", save=True)

            time.sleep(POLL_SECONDS)
    except KeyboardInterrupt:
        log.info("Quitting. If a print is running, the recording continues when you start me again.")
        rec.stop()


if __name__ == "__main__":
    main()
