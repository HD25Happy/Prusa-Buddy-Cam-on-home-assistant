# Prusa Buddy Cam on Home Assistant

A Home Assistant app (add-on) that records the Prusa Buddy3D camera during prints. It watches the printer through PrusaLink, and when a print is stopped or fails it keeps the video. When a print goes well, the video is deleted when the next print starts.

Runs on the Home Assistant Green (aarch64) and on amd64.

## Install

### Option 1: add this repository to Home Assistant

This works when the repository is public.

1. In Home Assistant, go to **Settings → Apps → App store → ⋮ → Repositories**.
2. Add `https://github.com/HD25Happy/Prusa-Buddy-Cam-on-home-assistant`.
3. Find **Prusa Print Recorder** in the store and install it.

### Option 2: copy it in as a local app

1. Install the **Samba share** app in Home Assistant.
2. Copy the `prusa_recorder` folder into the `addons` share, so you get `addons/prusa_recorder/`.
3. Go to **Settings → Apps → App store → ⋮ → Check for updates**. The app shows under **Local apps**. Install it.

## Set up

1. Turn on RTSP for the camera: Prusa app → your printer → Camera → cogwheel → "RTSP stream on local network". Test it in VLC with `rtsp://CAMERA-IP/live`.
2. Open the app's **Configuration** tab and fill in the printer IP, the PrusaLink password (user `maker`, password on the printer under Settings → Network → PrusaLink) and the camera's RTSP address.
3. Start it and check the **Log** tab. It should say "Watching printer…".

See [prusa_recorder/DOCS.md](prusa_recorder/DOCS.md) for all options.

## Printer dashboard

The app adds a **Prusa printer** dashboard that looks like the printer screen, with the live camera next to it. It needs the PrusaLink and Generic Camera integrations. See [Printer dashboard](prusa_recorder/DOCS.md#printer-dashboard).

## See the camera in Home Assistant

Add **Settings → Devices & services → Add integration → Generic Camera** with stream source `rtsp://CAMERA-IP/live` and RTSP transport **TCP**, then put a Picture glance or Camera card on a dashboard.

## Storage

The Green has 32 GB, and HD video uses about 1–2 GB per hour. By default only the last 60 minutes before a problem are kept (`keep_minutes`).

Saved videos can also be uploaded to Google Drive and removed from the box. See [Google Drive upload](prusa_recorder/DOCS.md#google-drive-upload).

## Status

Tested with a simulated printer and a test video. Not yet tested with a real Prusa and Buddy3D camera.
