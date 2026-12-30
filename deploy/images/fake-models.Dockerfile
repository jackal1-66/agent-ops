# Stand-in for the model servers in CI: fixed answers, no model.
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
COPY tests/fake_model_server.py /app/
USER 10001:10001
ENTRYPOINT ["python", "-u", "/app/fake_model_server.py"]
CMD ["8080"]
