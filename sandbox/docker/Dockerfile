FROM python:3.13-slim

COPY --chmod=0555 harness.py /opt/harness.py

USER 65534:65534

ENTRYPOINT ["python", "-I", "-B", "-u", "/opt/harness.py"]
