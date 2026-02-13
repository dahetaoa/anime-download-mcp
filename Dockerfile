FROM python:3.14-alpine

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# 直接安装运行时依赖，避免额外引入 uv 体积
RUN pip install --no-cache-dir \
    "httpx>=0.28.1" \
    "mcp[cli]>=1.26.0" \
    "qbittorrent-api>=2025.11.1"

COPY server.py ./

EXPOSE 8080

CMD ["python", "server.py"]
