# Tesseract OCR in a container, for machines where it is not installed natively
# (the development laptop: see docs/ENVIRONMENT.md).
#
# Build once:  docker build -t documind/tesseract:5.5 -f docker/tesseract.Dockerfile docker
# Use:         TesseractEngine.docker("documind/tesseract:5.5")
#
# ubuntu:26.04 ships Tesseract 5.5.0 (checked 2026-10-21). The `eng` model and the `osd`
# model (orientation and script detection) are installed; add other languages here.
FROM ubuntu:26.04

RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-eng tesseract-ocr-osd \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /data
ENTRYPOINT ["tesseract"]
