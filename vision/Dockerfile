# Service vision : caméras Reolink + reconnaissance faciale (OpenCV YuNet + SFace).
# Contexte de construction : la racine du dépôt.
FROM python:3.12-slim

ARG NELLY_VERSION=0.0.0-dev
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    NELLY_VERSION=${NELLY_VERSION} \
    PYTHONPATH=/app:/app/libs \
    NELLY_VISION_MODELS=/app/models \
    TZ=Europe/Brussels

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl tzdata libglib2.0-0 ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY vision/requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt

# Modèles de visage (quelques Mo), téléchargés une fois pendant la construction de l'image.
RUN mkdir -p /app/models && cd /app/models \
    && (curl -fsSL -o face_detection_yunet_2023mar.onnx https://huggingface.co/opencv/face_detection_yunet/resolve/main/face_detection_yunet_2023mar.onnx \
        || curl -fsSL -o face_detection_yunet_2023mar.onnx https://github.com/opencv/opencv_zoo/raw/fd2da740ebc6d0fe489d86cb55133148978cd82e/models/face_detection_yunet/face_detection_yunet_2023mar.onnx) \
    && (curl -fsSL -o face_recognition_sface_2021dec.onnx https://huggingface.co/opencv/face_recognition_sface/resolve/main/face_recognition_sface_2021dec.onnx \
        || curl -fsSL -o face_recognition_sface_2021dec.onnx https://github.com/opencv/opencv_zoo/raw/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx) \
    && test "$(stat -c%s face_detection_yunet_2023mar.onnx)" -gt 100000 \
    && test "$(stat -c%s face_recognition_sface_2021dec.onnx)" -gt 1000000 \
    && python -c "import cv2; cv2.FaceDetectorYN.create('/app/models/face_detection_yunet_2023mar.onnx', '', (320, 320)); cv2.FaceRecognizerSF.create('/app/models/face_recognition_sface_2021dec.onnx', ''); print('modèles OK')"

COPY libs /app/libs
COPY vision/vision /app/vision

CMD ["python", "-m", "vision.main"]
