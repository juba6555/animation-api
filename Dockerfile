FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    DATA_DIR=/data \
    PORT=7860

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg curl ca-certificates libgomp1 libglib2.0-0 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# The 2.5D tier's depth model (99 MB) and face detector are baked in: the free instance has 512 MB
# of RAM and an ephemeral disk, so a runtime download would race the render and be lost on restart.
RUN mkdir -p /app/models \
 && curl -fsSL -o /app/models/depth_small.onnx \
      https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model.onnx \
 && curl -fsSL -o /app/models/yunet.onnx \
      https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx \
 && python -c "import os;[print(f, os.path.getsize('/app/models/'+f)) for f in os.listdir('/app/models')]"

ENV ANIMATE_MODELS_DIR=/app/models

COPY app ./app

RUN useradd -m -u 1000 appuser \
 && mkdir -p /data/videos /data/uploads \
 && chown -R appuser:appuser /data /app
USER appuser

EXPOSE 7860
ENV PORT=7860

HEALTHCHECK --interval=60s --timeout=10s --start-period=40s --retries=3 \
  CMD curl -fsS http://127.0.0.1:7860/health || exit 1

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860} --workers 1 --timeout-keep-alive 75"]
