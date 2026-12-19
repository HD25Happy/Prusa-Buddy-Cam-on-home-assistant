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
| `create_dashboard` | On (default): adds a "Prusa printer" dashboard to the sidebar. |
| `dashboard_camera` | Optional. The camera to show on the dashboard, for example `camera.prusa_camera`. Empty uses the first Generic Camera. |
| `gdrive_token` | Optional. Turns on upload of saved videos to Google Drive (see below). |
| `gdrive_client_id` | Optional. Your own Google client ID (see below). |
| `gdrive_client_secret` | Optional. The secret that goes with `gdrive_client_id`. |
| `gdrive_folder` | The Google Drive folder the videos go into. Default `Prusa recordings`. |
| `gdrive_all_prints` | On (default): every print goes to Google Drive as clips, in a folder per print. Off: only failed or stopped prints. |
| `clip_minutes` | Clip length when every print goes to Google Drive. Default 60. |
| `gdrive_keep_local_copy` | Off (default): the video is deleted from Home Assistant once it is on Google Drive. On: it is kept in both places. |

Turn on RTSP for the camera first: Prusa app → your printer → Camera → cogwheel → "RTSP stream on local network".

## Printer dashboard

The app adds a **Prusa printer** dashboard to the Home Assistant sidebar. It looks like the printer screen: status, a picture of the model, progress, time left, temperatures, material and speed, with pause, resume and cancel buttons. The live camera is shown next to it.

It needs two things in Home Assistant, under **Settings → Devices & services → Add integration**:

1. **PrusaLink**: the printer IP, user `maker` and the PrusaLink password.
2. **Generic Camera**: stream source `rtsp://CAMERA-IP/live`, RTSP transport **TCP**.

The dashboard shows up within 5 minutes after you add them. If you edit the dashboard yourself, the app leaves it alone from then on. To get the app's version back, delete the dashboard and restart the app.

## Google Drive upload

With `gdrive_all_prints` on (the default), every print goes to Google Drive from start to end in 1-hour clips. Each clip is uploaded as soon as it's done and then deleted from Home Assistant, so the box doesn't fill up. Each print gets its own folder:

```
Prusa recordings/
  Benchy_0.4n_PLA - 2026-12-19 14.05/
    01 - 14.05.mp4
    02 - 15.05.mp4
    03 - 16.05.mp4
```

If the print fails or is stopped, the last clip's name ends with the reason, for example `03 - 16.05 - STOPPED.mp4`, and you get a notification.

With `gdrive_all_prints` off, only failed or stopped prints are uploaded, as one video.

To connect your Google account:

1. On your PC, download rclone from https://rclone.org/downloads/ and unzip it.
2. Open a terminal in that folder and run the command below. A browser opens. Log in to Google and allow access.
   - Windows (PowerShell): `.\rclone authorize "drive"`
   - Mac or Linux: `./rclone authorize "drive"`
3. The terminal prints a line that starts with `{"access_token":`. Copy that whole line, from `{` to `}`.
4. Paste it into `gdrive_token` in the app's Configuration tab, save, and restart the app.

The log should say "Google Drive upload is on". The upload starts about 2 minutes after the video is saved, and you get a notification when it's done. If the upload fails (for example no internet), the video stays on Home Assistant and the app tries again every 10 minutes.

### If Google says "rate_limit_exceeded" (Error 403)

rclone's built-in Google login is shared by everyone who uses rclone, and Google sometimes blocks it for a while. Making your own free Google login for rclone fixes that. It takes about 10 minutes:

1. Go to https://console.cloud.google.com/ and log in. Create a new project (any name, for example "Prusa recorder").
2. Open **APIs & Services → Library**, search for **Google Drive API** and click **Enable**.
3. Open **Google Auth Platform** (also called **OAuth consent screen**) and click **Get started**. Give it any app name, pick your own email, choose **External** as the audience, and finish.
4. Under **Audience**, click **Publish app** and confirm. If you skip this, Google stops the login after 7 days and uploads stop.
5. Under **Clients**, click **Create client**, choose **Desktop app**, and create it. Copy the **Client ID** and **Client secret**.
6. In the rclone folder on your PC, run (with your own ID and secret):
   - Windows (PowerShell): `.\rclone authorize "drive" "CLIENT-ID" "CLIENT-SECRET"`
   - Mac or Linux: `./rclone authorize "drive" "CLIENT-ID" "CLIENT-SECRET"`
7. Google may warn that the app isn't verified. That's your own app, so click **Advanced → Go to (your app name)** and allow access.
8. In the app's Configuration tab, paste the `{"access_token": ...}` line into `gdrive_token`, and the ID and secret into `gdrive_client_id` and `gdrive_client_secret`. Save and restart the app.
