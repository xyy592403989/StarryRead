FROM python:3.12-slim

WORKDIR /app

COPY app/ /app/

RUN pip install --no-cache-dir \
    "fastapi>=0.115,<0.120" \
    "uvicorn[standard]>=0.30,<0.36" \
    "python-multipart>=0.0.9" \
    "websocket-client>=1.8,<2" \
    "cryptography>=45,<52"

ENV DATA_DIR=/data \
    ADMIN_PASSWORD=tomato123 \
    TZ=Asia/Shanghai

VOLUME ["/data"]
EXPOSE 8090

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8090"]
