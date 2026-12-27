# API ve çalıştırıcı için tek imaj (iki ayrı komutla çalışır: `posta sunucu` ve `posta calistir`).
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1
# İsteğe bağlı ek paketler: docker build --build-arg EKLER=api,postgres (PostgreSQL bağlayıcısı için)
ARG EKLER=api
WORKDIR /uygulama

# Bağımlılıklar kaynak koddan önce kurulur ki kod değişince katman yeniden kurulmasın.
COPY pyproject.toml ./
RUN mkdir -p src/posta && touch src/posta/__init__.py && pip install -e ".[${EKLER}]"
COPY src ./src
COPY profiles ./profiles
COPY templates ./templates
COPY connectors ./connectors
COPY program_sablonlari ./program_sablonlari
COPY data/ornek ./data/ornek
COPY docker/giris.sh /usr/local/bin/giris
RUN chmod +x /usr/local/bin/giris && useradd --system --uid 10001 --home /veri posta && mkdir -p /veri && chown posta /veri

USER posta
VOLUME ["/veri"]
EXPOSE 8000
ENTRYPOINT ["giris"]
CMD ["posta", "sunucu", "--veritabani", "/veri/posta.db", "--adres", "0.0.0.0"]
