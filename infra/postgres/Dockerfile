# PostgreSQL for local use and the trial, with the two extensions Tride needs. Cloud SQL provides both.
# pg_textsearch works with PostgreSQL 17 and 18 on Cloud SQL, not yet with 19.
FROM alpine:3 AS textsearch
ARG TARGETARCH
ARG VERSION=1.6.1
RUN case "$TARGETARCH" in \
      amd64) sum=752454dbdd822042320ed8476d40b1607ef5ec8b3c38dcb869828eee603a4994 ;; \
      arm64) sum=23748b2e143ae73d209ee8a6d199e333d73173efd56b4cbd90b3ccba514c5b58 ;; \
      *) echo "unsupported architecture: $TARGETARCH" && exit 1 ;; \
    esac \
    && wget -q -O /tmp/p.zip "https://github.com/timescale/pg_textsearch/releases/download/v${VERSION}/pg-textsearch-v${VERSION}-pg18-${TARGETARCH}.zip" \
    && echo "$sum  /tmp/p.zip" | sha256sum -c - \
    && unzip -p /tmp/p.zip > /pg_textsearch.deb

FROM pgvector/pgvector:1.0.0-pg18-trixie
COPY --from=textsearch /pg_textsearch.deb /tmp/
RUN dpkg -i /tmp/pg_textsearch.deb && rm /tmp/pg_textsearch.deb
