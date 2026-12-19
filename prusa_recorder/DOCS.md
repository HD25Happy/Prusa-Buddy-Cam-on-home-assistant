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

Turn on RTSP for the camera first: Prusa app → your printer → Camera → cogwheel → "RTSP stream on local network".
