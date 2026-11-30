FROM python:3.13-slim

RUN pip install --no-cache-dir uv==0.13.8

WORKDIR /opt/geoserver
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev

ENV PATH="/opt/geoserver/.venv/bin:$PATH"

WORKDIR /usr/config/geoserver
COPY publish.py ./
COPY layers/ ./layers/
COPY styles/ ./styles/
ENTRYPOINT ["python", "-B", "/usr/config/geoserver/publish.py"]
