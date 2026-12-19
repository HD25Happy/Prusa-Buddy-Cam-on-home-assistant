ARG BUILD_FROM
FROM $BUILD_FROM
RUN apk add --no-cache python3 py3-requests py3-aiohttp ffmpeg rclone
COPY prusa_print_recorder.py printer_dashboard.py /
CMD ["python3", "-u", "/prusa_print_recorder.py"]
