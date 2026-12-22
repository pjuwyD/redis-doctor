# Two images: the command line (default) and, with --target gui, the web dashboard.
FROM python:3.13-slim AS build

WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY redis_doctor ./redis_doctor
COPY rules ./rules

# The version normally comes from git tags, which are not in the build context.
ARG VERSION=0.0.0
RUN SETUPTOOLS_SCM_PRETEND_VERSION="$VERSION" pip wheel --no-cache-dir --no-deps -w /wheels .

FROM python:3.13-slim AS base
ARG VERSION=0.0.0
LABEL org.opencontainers.image.title="redis-doctor" \
      org.opencontainers.image.source="https://github.com/pjuwyD/redis-doctor" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.version="$VERSION"
# History and muted findings live in this directory.
RUN useradd --create-home --uid 10001 doctor \
    && install -d -o doctor -g doctor /home/doctor/.redis-doctor
WORKDIR /home/doctor
ENTRYPOINT ["redis-doctor"]

FROM base AS gui
# Pango and a font are for the PDF export.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /wheels /wheels
RUN pip install --no-cache-dir "$(ls /wheels/*.whl)[gui]" && rm -rf /wheels
# Numeric, so that Kubernetes can check runAsNonRoot.
USER 10001
VOLUME /home/doctor/.redis-doctor
EXPOSE 8787
CMD ["serve", "--host", "0.0.0.0"]

FROM base AS cli
COPY --from=build /wheels /wheels
RUN pip install --no-cache-dir /wheels/*.whl && rm -rf /wheels
USER 10001
CMD ["--help"]
