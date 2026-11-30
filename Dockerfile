FROM composer/composer:2-bin AS composer
FROM php:8.3-cli-bookworm

LABEL org.opencontainers.image.source="https://github.com/dipeshsukhia/AutoTunePackages" \
      org.opencontainers.image.description="Composer dependency updates for GitHub repositories" \
      org.opencontainers.image.licenses="MIT"

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       ca-certificates git unzip python3 python3-venv \
       libicu-dev libonig-dev libzip-dev \
    && docker-php-ext-install -j"$(nproc)" bcmath intl mbstring zip \
    && rm -rf /var/lib/apt/lists/*

COPY --from=composer /composer /usr/local/bin/composer
WORKDIR /opt/autotune
COPY requirements.txt ./
RUN python3 -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home --uid 10001 autotune
COPY py-script/ ./py-script/

ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONDONTWRITEBYTECODE=1
USER autotune
ENTRYPOINT ["python3", "/opt/autotune/py-script/package_upgrade.py"]
