# SetuHaul agent loop for AWS Bedrock AgentCore Runtime (build from the repository root:
#   docker buildx build --platform linux/arm64 -f agentcore/Dockerfile -t setuhaul-agentcore .)
# AgentCore runs ARM64 images, sends traffic to port 8080 and checks GET /ping.
# No database ships in this image: every tool call goes back to the SetuHaul API.
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY setuhaul/ setuhaul/
COPY agentcore/ agentcore/
RUN rm -rf setuhaul/static

RUN useradd --create-home --uid 10001 app
USER app

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/ping')"
CMD ["uvicorn", "agentcore.app:app", "--host", "0.0.0.0", "--port", "8080"]
