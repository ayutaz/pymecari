# Supply a glibc-based Python image by digest. The context must contain
# exactly one prebuilt Linux wheel for the target architecture.
ARG PYTHON_IMAGE
FROM ${PYTHON_IMAGE}
ARG WHEEL_SHA256
COPY *.whl /tmp/wheels/
RUN set -eu; set -- /tmp/wheels/*.whl; test "$#" = 1; \
    printf '%s  %s\n' "$WHEEL_SHA256" "$1" | sha256sum --check -; \
    python -m pip install --no-cache-dir --no-index --no-deps "$1"; \
    python -c 'import pymecari'
ENV PYMECARI_OFFLINE=1 PYMECARI_CACHE_DIR=/cache PYTHONDONTWRITEBYTECODE=1
WORKDIR /work
ENTRYPOINT ["python", "-m", "pymecari"]
CMD ["info"]
