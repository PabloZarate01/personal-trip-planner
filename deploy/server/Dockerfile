# The trip planner's web app for an always-on Linux server. Built by scripts/deploy-server.sh
# from a wheel of this repository; settings, data and notes are mounted from the host.
FROM python:3.12-slim

COPY *.whl /tmp/wheels/
RUN pip install --no-cache-dir /tmp/wheels/*.whl && rm -rf /tmp/wheels \
    # HOME for whichever user the container runs as (the host user's id).
    && mkdir -p /home/app && chmod 1777 /home/app

ENV HOME=/home/app PYTHONUNBUFFERED=1
# The app listens on 127.0.0.1 only. Run with --network host so that is the host's loopback.
ENTRYPOINT ["trip-planner", "web", "--no-browser"]
CMD ["--port", "8765"]
