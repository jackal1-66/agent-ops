# The service, its migrations and the ingestion. No PyTorch: the models run in other containers.
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76 AS build
WORKDIR /build
RUN python -m venv /venv
# First only the dependencies: this layer is reused until one of these two files changes.
COPY pyproject.toml constraints.txt ./
RUN python -c "import tomllib; print(*tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies'], sep='\n')" \
      >requirements.txt \
  && /venv/bin/pip install --no-cache-dir -c constraints.txt -r requirements.txt
COPY README.md LICENSE ./
COPY src ./src
RUN /venv/bin/pip install --no-cache-dir --no-deps . && rm -rf /venv/lib/python3.12/site-packages/pip*

FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
COPY --from=build /venv /venv
ENV PATH=/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
# The questions of the evaluation, for the job that runs it in the cluster.
COPY eval ./eval
# A number, not a name: Kubernetes can then check that it is not root.
USER 10001:10001
ENTRYPOINT ["agent-ops"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8000", "--metrics-port", "9000"]
