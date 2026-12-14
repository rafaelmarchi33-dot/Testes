# Alternativa ao systemd (mini PC com Docker). Use network_mode: host para descoberta SSDP das Bambu Lab.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg ca-certificates && rm -rf /var/lib/apt/lists/*
RUN useradd --system --create-home gateway
WORKDIR /app
COPY pyproject.toml ./
COPY m2m_gateway ./m2m_gateway
RUN pip install --no-cache-dir .
ENV M2M_GATEWAY_DIR=/data
RUN mkdir /data && chown gateway /data
USER gateway
VOLUME ["/data"]
ENTRYPOINT ["m2m-gateway"]
CMD ["run"]
