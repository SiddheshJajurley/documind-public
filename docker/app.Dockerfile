# DocuMind API and worker image (one image, two commands: ADR-0001). CPU only (ADR-0022).
#
# Build:  docker compose -p documind build      (from the repository root)
#
# Ubuntu 26.04 ships Tesseract 5.5.0 (the same as docker/tesseract.Dockerfile). Python 3.12 is
# installed by uv from the locked uv.lock, so the image runs exactly the tested versions.
# Pinned by digest (Stage 6.5, ADR-0043): a tag can be moved to another image; a digest cannot.
#
# Two stages (ADR-0076): the first installs Python and the packages, the second gets only the
# result. uv and its download cache stay behind; they were a third of the image.
#
# A trained tagger (DOCUMIND_TAGGER) needs one more library:
#   docker build --build-arg EXTRAS="--extra tagger" ...
FROM ubuntu:26.04@sha256:a8417def3fc37c2d8cf513fe69ef871d415a45a27847779fae461c5047710edd AS build

RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ca-certificates

COPY --from=ghcr.io/astral-sh/uv:0.13.4@sha256:9f130421e930bfbdc563c00740466603f8723158e90297d07957c2294640262b /uv /usr/local/bin/uv

ENV UV_PYTHON_INSTALL_DIR=/opt/python \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1

ARG EXTRAS=""
WORKDIR /app
# Dependencies first, so code changes do not reinstall them.
COPY pyproject.toml uv.lock .python-version README.md ./
RUN uv sync --frozen --no-dev --no-install-project $EXTRAS \
    # The interpreter's own pip and its ensurepip wheels are never used (uv installs, the app
    # runs from /opt/venv), and they carry old copies of certifi, urllib3, msgpack and
    # setuptools that the image scan reports (Stage 6.5, ADR-0043): removed.
    && rm -rf /opt/python/*/lib/python3*/site-packages/pip \
        /opt/python/*/lib/python3*/site-packages/pip-*.dist-info \
        /opt/python/*/lib/python3*/ensurepip/_bundled
COPY src ./src
RUN uv sync --frozen --no-dev $EXTRAS


FROM ubuntu:26.04@sha256:a8417def3fc37c2d8cf513fe69ef871d415a45a27847779fae461c5047710edd AS runtime

# `upgrade`: Ubuntu's security updates since the pinned base was made (2026-12-22: glibc
# CVE-2026-136270, shadow CVE-2026-150246). They stay within the 26.04 release, as Tesseract
# below does. A build may reuse this layer from its cache: to pick up newer updates, build with
# `--no-cache-filter runtime`.
# pebble, Ubuntu's service manager, is in the base image but in no package, so no update reaches
# it. Nothing here uses it, and its Go library has HIGH findings: removed.
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get upgrade -y --no-install-recommends \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        tesseract-ocr tesseract-ocr-eng tesseract-ocr-osd ca-certificates \
    && rm -rf /var/lib/apt/lists/* /usr/bin/pebble

ENV PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1

WORKDIR /app
COPY --from=build /opt/python /opt/python
COPY --from=build /opt/venv /opt/venv
COPY --from=build /app /app

# Run as an unprivileged user; documents live in a volume.
RUN useradd --create-home documind && mkdir -p /data/blobs && chown documind /data/blobs
USER documind
ENV DOCUMIND_BLOB_DIR=/data/blobs
