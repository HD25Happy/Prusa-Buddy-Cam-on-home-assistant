# Prusa Print Recorder

Records the Buddy3D camera while your Prusa prints.

- **Print starts:** the video from the last good print is deleted and a new recording starts.
- **Print finishes without problems:** the video is kept until the next print starts, then deleted.
- **Print is stopped, has an error, the printer goes offline, or it needs attention (for example filament runout):** it records `post_roll_seconds` more, then saves the video for good.

Saved videos are in **Media → My media → prusa_recorder → saved**.

## Options

| Option | What it is |
| --- | --- |
| `printer_ip` | The printer's IP address on your network. |
| `prusalink_user` | PrusaLink user, normally `maker`. |
| `prusalink_password` | On the printer under Settings → Network → PrusaLink. |
| `prusalink_api_key` | Optional, use instead of the password on older firmware. |
| `camera_rtsp_url` | The camera's RTSP address, for example `rtsp://192.168.1.51/live`. |
| `keep_minutes` | How many minutes before the problem to keep. `0` keeps the whole print (can fill the disk on long prints). |
| `post_roll_seconds` | How long to keep recording after a problem. |
| `notify_service` | Optional, for example `mobile_app_your_phone` for push alerts. |
| `ntfy_topic` | Optional ntfy.sh topic for alerts. |
| `gdrive_token` | Optional. Turns on upload of saved videos to Google Drive (see below). |
| `gdrive_folder` | The Google Drive folder the videos go into. Default `Prusa recordings`. |
| `gdrive_keep_local_copy` | Off (default): the video is deleted from Home Assistant once it is on Google Drive. On: it is kept in both places. |

Turn on RTSP for the camera first: Prusa app → your printer → Camera → cogwheel → "RTSP stream on local network".

## Google Drive upload

When a print fails or is stopped, the saved video is uploaded to Google Drive and then deleted from Home Assistant, so the box doesn't fill up. Good prints are never uploaded.

To connect your Google account:

1. On your PC, download rclone from https://rclone.org/downloads/ and unzip it.
2. Open a terminal in that folder and run the command below. A browser opens. Log in to Google and allow access.
   - Windows (PowerShell): `.\rclone authorize "drive"`
   - Mac or Linux: `./rclone authorize "drive"`
3. The terminal prints a line that starts with `{"access_token":`. Copy that whole line, from `{` to `}`.
4. Paste it into `gdrive_token` in the app's Configuration tab, save, and restart the app.

The log should say "Google Drive upload is on". The upload starts about 2 minutes after the video is saved, and you get a notification when it's done. If the upload fails (for example no internet), the video stays on Home Assistant and the app tries again every 10 minutes.
