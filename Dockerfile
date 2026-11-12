# certifi/eMudhra fix: pinned tag forces a fresh base image
# instead of reusing cached layers from the earlier build.
FROM python:3.11.18-slim

# Distrust the eMudhra roots removed by certifi 2026.10.23 (G1 stays trusted).
RUN sed -i -E 's#^(mozilla/emSign_(ECC_Root_CA_-_G3|Root_CA_-_C1|ECC_Root_CA_-_C3)\.crt)$#!\1#' /etc/ca-certificates.conf \
    && update-ca-certificates

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8050

CMD ["gunicorn", "app:server", "--bind", "0.0.0.0:8050", "--workers", "2", "--timeout", "300"]
