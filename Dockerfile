# USGS Minerals MCP connector (self-contained) — for public hosting.
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY server.py .
ENV MCP_TRANSPORT=http HOST=0.0.0.0
# No API key, no network calls — data is bundled from USGS MCS (CC0 public domain).
# PORT is injected by the host; the server binds to it automatically.
CMD ["python", "server.py"]
