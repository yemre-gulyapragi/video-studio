# Video Studio RunPod Serverless imajı (Faz 8).
# Derleme bağlamı depo köküdür:   docker build -f cloud/Dockerfile -t videostudio-runpod .
# Modelsiz (yerel deneme için):   docker build -f cloud/Dockerfile --build-arg BAKE_MODELS=0 -t videostudio-runpod:dev .
#
# Üç ayrı Python ortamı, laptoptakilerin birebir aynısı:
#   /opt/comfy/venv  ComfyUI 0.38.0 + torch 2.14 (CUDA 12.6); LoRA eğitimi de burada (diffusers, peft)
#   /opt/voice/venv  Chatterbox, faster-whisper, MuseTalk + torch 2.6 (CUDA 12.4)
#   /opt/app/venv    uygulama kodu (backend) + runpod; handler bunu kullanır
# Lisanslar: tüm modeller ve paketler ücretsiz ve ticari kullanıma açık (videostudio.md bölüm 12).

FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 python3-venv python3-dev build-essential git ca-certificates curl xz-utils \
        fontconfig fonts-liberation fonts-dejavu-core libglib2.0-0 libgl1 \
    && rm -rf /var/lib/apt/lists/*
# Ubuntu'nun ffmpeg'i 6.1; birleştirme `-/filter_complex` (ffmpeg 7+) kullanır. Laptoptakiyle aynı ana sürüm.
ARG FFMPEG_URL=https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-n9.0-latest-linux64-gpl-9.0.tar.xz
RUN curl -fsSL "$FFMPEG_URL" | tar -xJ -C /tmp \
    && mv /tmp/ffmpeg-*/bin/ffmpeg /tmp/ffmpeg-*/bin/ffprobe /usr/local/bin/ \
    && rm -rf /tmp/ffmpeg-* \
    && ffmpeg -version | head -1
# Altyazı yazı tipi: laptopta Arial / Arial Black. Linux'ta metrikleri aynı olan Liberation Sans (SIL OFL).
COPY cloud/fonts.conf /etc/fonts/local.conf

# --- ComfyUI (video) + LoRA eğitimi ---
ARG COMFY_REF=v0.38.0
RUN git clone --depth 1 --branch ${COMFY_REF} https://github.com/comfyanonymous/ComfyUI /opt/comfy/ComfyUI \
    && python3 -m venv /opt/comfy/venv \
    && /opt/comfy/venv/bin/pip install torch==2.14.0 torchvision --index-url https://download.pytorch.org/whl/cu126 \
    && /opt/comfy/venv/bin/pip install -r /opt/comfy/ComfyUI/requirements.txt \
    && /opt/comfy/venv/bin/pip install diffusers==0.40.0 peft==0.21.2 accelerate==1.15.0

# --- ses, altyazı ve dudak motorları ---
COPY cloud/requirements-voice.txt /tmp/requirements-voice.txt
RUN python3 -m venv /opt/voice/venv \
    && /opt/voice/venv/bin/pip install torch==2.6.0 torchaudio==2.6.0 --index-url https://download.pytorch.org/whl/cu124 \
    && /opt/voice/venv/bin/pip install -r /tmp/requirements-voice.txt \
    && /opt/voice/venv/bin/python -c "from spacy_pkuseg import pkuseg; pkuseg()"
# Chatterbox açılışta bu sözlüğü GitHub'dan indirir (~35 MB); her soğuk başlangıçta inmesin diye imajda.
# faster-whisper'ın cuBLAS/cuDNN yolu genel ENV olarak verilmez; app/voice.py yalnızca ses sürecine verir.

# --- uygulama ---
COPY backend/requirements.txt /tmp/requirements-app.txt
RUN python3 -m venv /opt/app/venv \
    && /opt/app/venv/bin/pip install -r /tmp/requirements-app.txt runpod==1.12.0

# --- modeller (~20 GB). Kod değişince bu katman yeniden inmez. ---
ARG BAKE_MODELS=1
COPY scripts/comfyui_kur.py /app/scripts/comfyui_kur.py
COPY backend/sidecar/models.json /app/backend/sidecar/models.json
COPY cloud/download_models.py /app/cloud/download_models.py
RUN if [ "$BAKE_MODELS" = "1" ]; then \
        /opt/app/venv/bin/python /app/cloud/download_models.py \
            --comfy /opt/comfy/ComfyUI --voice /opt/voice/models --sdxl-config /opt/models/sdxl-config; \
    fi

COPY backend /app/backend
COPY cloud /app/cloud

ENV VS_COMFY_DIR=/opt/comfy \
    VS_COMFY_PYTHON=/opt/comfy/venv/bin/python \
    VS_VOICE_DIR=/opt/voice \
    VS_VOICE_PYTHON=/opt/voice/venv/bin/python \
    VS_SDXL_CONFIG=/opt/models/sdxl-config \
    VS_WORK_DIR=/tmp \
    HF_HUB_OFFLINE=1 \
    HF_HUB_DISABLE_TELEMETRY=1

WORKDIR /app
CMD ["/opt/app/venv/bin/python", "-u", "/app/cloud/handler.py"]
