FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml README.md ./
COPY acko_owe_mcp ./acko_owe_mcp
RUN pip install --no-cache-dir ".[http]"

# stdio is the default; deployments override via env:
#   MCP_TRANSPORT=streamable-http MCP_HOST=0.0.0.0 MCP_PORT=8080 MCP_AUTH_TOKEN=...
# Credentials come from the runtime environment (Cloud Run service account,
# Secret Manager) - never from the image.
ENV MCP_TRANSPORT=streamable-http MCP_HOST=0.0.0.0 MCP_PORT=8080
EXPOSE 8080

CMD ["python", "-m", "acko_owe_mcp"]
