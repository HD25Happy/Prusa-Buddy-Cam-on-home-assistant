"""
Creates a "Prusa printer" dashboard in Home Assistant that looks like the
printer's screen (status, print preview, progress, time left, temperatures,
pause / resume / cancel) with the live camera next to it.

It reads the entities of Home Assistant's built-in PrusaLink integration, so
that integration has to be added first. The dashboard is only rewritten while
nobody has edited it: once you change it in Home Assistant, it is left alone.
"""

import asyncio
import hashlib
import json
import logging
import threading
from pathlib import Path

import aiohttp

log = logging.getLogger("recorder")

URL_PATH = "prusa-printer"
WS_URL = "ws://supervisor/core/websocket"

# PrusaLink entities are found by the end of their unique id ("<entry>_<key>").
KEYS = {
    "state": "printer.state",
    "online": "printer.status_connect",
    "preview": "job_preview",
    "progress": "job.progress",
    "filename": "job.filename",
    "finish": "job.finish",
    "start": "job.start",
    "nozzle": "printer.telemetry.temp-nozzle",
    "nozzle_target": "printer.telemetry.temp-nozzle.target",
    "bed": "printer.telemetry.temp-bed",
    "bed_target": "printer.telemetry.temp-bed.target",
    "material": "printer.telemetry.material",
    "speed": "printer.telemetry.print-speed",
    "z": "printer.telemetry.z-height",
    "fan": "printer.telemetry.fan-print",
    "pause": "job.pause_job",
    "resume": "job.resume_job",
    "continue": "job.continue_job",
    "cancel": "printer.cancel_job",
}

BUSY = ["printing", "paused", "attention"]
HAS_JOB = BUSY + ["finished", "stopped", "error"]


def find_prusalink(entities, devices):
    """Return (title, {name: entity_id}) for the first PrusaLink printer, or (None, {})."""
    mine = [e for e in entities if e.get("platform") == "prusalink" and not e.get("disabled_by")]
    if not mine:
        return None, {}
    entry = mine[0].get("config_entry_id")
    found = {}
    for e in mine:
        if e.get("config_entry_id") != entry:
            continue
        uid = e.get("unique_id") or ""
        for name, key in KEYS.items():
            if uid == f"{entry}_{key}":
                found[name] = e["entity_id"]
    title = "Prusa printer"
    dev_id = next((e.get("device_id") for e in mine if e.get("device_id")), None)
    for d in devices:
        if d.get("id") == dev_id:
            title = d.get("name_by_user") or d.get("name") or title
    return title, found


def find_camera(entities, wanted=""):
    """The live camera: the one set in the options, else the first Generic Camera."""
    if wanted:
        return wanted if wanted.startswith("camera.") else f"camera.{wanted}"
    for e in entities:
        if (e.get("platform") == "generic" and e["entity_id"].startswith("camera.")
                and not e.get("disabled_by")):
            return e["entity_id"]
    return None


def _when(entity, states):
    return [{"condition": "state", "entity": entity, "state": states}]


def _tile(entity, cols=12, **extra):
    card = {"type": "tile", "entity": entity, "grid_options": {"columns": cols}}
    card.update(extra)
    return card


def _press(entity, confirm=None):
    action = {"action": "perform-action", "perform_action": "button.press",
              "target": {"entity_id": entity}}
    if confirm:
        action["confirmation"] = {"text": confirm}
    return {"tap_action": action, "icon_tap_action": action}


def build_config(title, e, camera):
    st = e.get("state")
    cards = [{"type": "heading", "heading": title, "icon": "mdi:printer-3d",
              "badges": [{"type": "entity", "entity": e["online"]}] if "online" in e else []}]
    if st:
        cards.append(_tile(st))

    def add(card, visible=None):
        if visible and st:
            card["visibility"] = _when(st, visible)
        cards.append(card)

    if "preview" in e:
        add({"type": "picture-entity", "entity": e["preview"], "show_name": False,
             "show_state": False, "camera_view": "auto"}, HAS_JOB)
    if "progress" in e:
        add({"type": "gauge", "entity": e["progress"], "min": 0, "max": 100,
             "grid_options": {"columns": 6}}, BUSY)
    if "finish" in e:
        add(_tile(e["finish"], 6), BUSY)
    if "filename" in e:
        add(_tile(e["filename"]), HAS_JOB)
    for name in ("nozzle", "nozzle_target", "bed", "bed_target", "material", "speed", "z", "fan"):
        if name in e:
            cards.append(_tile(e[name], 6))
    if "pause" in e:
        add(_tile(e["pause"], 6, **_press(e["pause"])), ["printing"])
    if "resume" in e:
        add(_tile(e["resume"], 6, **_press(e["resume"])), ["paused"])
    if "continue" in e:
        add(_tile(e["continue"], 6, **_press(e["continue"])), ["attention"])
    if "cancel" in e:
        add(_tile(e["cancel"], 6, **_press(e["cancel"], "Cancel the print?")), BUSY)

    if camera:
        cam_cards = [{"type": "heading", "heading": "Camera", "icon": "mdi:cctv"},
                     {"type": "picture-entity", "entity": camera, "camera_view": "live",
                      "show_name": False, "show_state": False}]
    else:
        cam_cards = [{"type": "heading", "heading": "Camera", "icon": "mdi:cctv"},
                     {"type": "markdown", "content":
                      "**No camera found yet.**\n\nAdd it in **Settings → Devices & services → "
                      "Add integration → Generic Camera**, with stream source "
                      "`rtsp://CAMERA-IP/live` and RTSP transport **TCP**. "
                      "It shows up here within 5 minutes."}]

    return {"views": [{"title": title, "path": "printer", "type": "sections",
                       "max_columns": 2,
                       "sections": [{"type": "grid", "cards": cards},
                                    {"type": "grid", "cards": cam_cards}]}]}


def config_hash(config):
    return hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()


class HAWebsocket:
    def __init__(self, ws):
        self.ws = ws
        self.n = 0

    async def call(self, msg_type, **data):
        self.n += 1
        await self.ws.send_json({"id": self.n, "type": msg_type, **data})
        while True:
            msg = await self.ws.receive_json()
            if msg.get("id") == self.n and msg.get("type") == "result":
                if not msg.get("success"):
                    raise RuntimeError(f"{msg_type}: {msg.get('error')}")
                return msg.get("result")


async def sync_dashboard(token, state_file: Path, camera_option="", ws_url=WS_URL):
    """Create or update the dashboard. Returns a short text saying what happened."""
    async with aiohttp.ClientSession() as session:
        async with session.ws_connect(ws_url, heartbeat=30) as ws:
            await ws.receive_json()                                   # auth_required
            await ws.send_json({"type": "auth", "access_token": token})
            if (await ws.receive_json()).get("type") != "auth_ok":
                raise RuntimeError("Home Assistant did not accept the login")
            ha = HAWebsocket(ws)
            entities = await ha.call("config/entity_registry/list")
            devices = await ha.call("config/device_registry/list")
            title, ents = find_prusalink(entities, devices)
            if not ents:
                return "waiting"
            config = build_config(title, ents, find_camera(entities, camera_option))

            dashboards = await ha.call("lovelace/dashboards/list")
            last = state_file.read_text().strip() if state_file.exists() else ""
            if not any(d.get("url_path") == URL_PATH for d in dashboards):
                await ha.call("lovelace/dashboards/create", url_path=URL_PATH,
                              title="Prusa printer", icon="mdi:printer-3d",
                              show_in_sidebar=True, require_admin=False)
                current = None
            else:
                try:
                    current = await ha.call("lovelace/config", url_path=URL_PATH)
                except RuntimeError:
                    current = None                    # created but never saved
            if current is not None and config_hash(current) == config_hash(config):
                state_file.write_text(config_hash(config))
                return "unchanged"
            if current is not None and config_hash(current) != last:
                return "edited"                       # someone changed it: leave it alone
            await ha.call("lovelace/config/save", url_path=URL_PATH, config=config)
            state_file.write_text(config_hash(config))
            return "created" if current is None else "updated"


class DashboardThread(threading.Thread):
    """Keeps the dashboard in step every 5 minutes, so it appears as soon as
    the PrusaLink integration or the Generic Camera is added."""

    def __init__(self, token, state_file: Path, camera_option="", interval=300):
        super().__init__(daemon=True, name="dashboard")
        self.args = (token, state_file, camera_option)
        self.interval = interval
        self.stop = threading.Event()

    def run(self):
        said = None
        while not self.stop.is_set():
            try:
                result = asyncio.run(sync_dashboard(*self.args))
            except Exception as e:
                result = f"error: {e}"
            if result != said:
                said = result
                log.info({
                    "waiting": "Dashboard: add the PrusaLink integration in Home Assistant "
                               "(Settings → Devices & services) and it appears in the sidebar.",
                    "created": "Dashboard: 'Prusa printer' added to the sidebar.",
                    "updated": "Dashboard: 'Prusa printer' updated.",
                    "unchanged": "Dashboard: 'Prusa printer' is up to date.",
                    "edited": "Dashboard: you have edited 'Prusa printer', so it is left as it is.",
                }.get(result, f"Dashboard could not be made ({result})"))
            self.stop.wait(self.interval)
