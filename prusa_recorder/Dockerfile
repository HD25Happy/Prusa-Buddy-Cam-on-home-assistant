ARG BUILD_FROM
FROM $BUILD_FROM
RUN apk add --no-cache python3 py3-requests ffmpeg rclone
COPY prusa_print_recorder.py /prusa_print_recorder.py
CMD ["python3", "-u", "/prusa_print_recorder.py"]
