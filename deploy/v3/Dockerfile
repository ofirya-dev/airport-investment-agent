# v3 demo image: the Rust agent behind Caddy, which adds an access code (HTTP basic auth).
# Build from the repository root:
#   docker build -f deploy/v3/Dockerfile -t airport-agent:v3 .
FROM rust:1-bookworm AS build
WORKDIR /src
COPY v3/ ./
RUN cargo build --release --locked

FROM caddy:2.8 AS caddy

FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates \
    && rm -rf /var/lib/apt/lists/* && useradd --system --create-home app
COPY --from=caddy /usr/bin/caddy /usr/bin/caddy
COPY --from=build /src/target/release/airport /app/airport
COPY v3/data /app/data
COPY deploy/v3/Caddyfile /etc/caddy/Caddyfile
COPY --chmod=755 deploy/v3/start.sh /app/start.sh
USER app
EXPOSE 8000
CMD ["/app/start.sh"]
