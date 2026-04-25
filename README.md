# netcup-ddns-stack

Small Netcup Dynamic DNS updater using the CCP JSON API endpoint at `https://ccp.netcup.net/run/webservice/servers/endpoint.php?JSON`.

## What it does

- Detects the current external IPv4 or IPv6 address using `ipify`-style endpoints.
- Logs in to the Netcup CCP API.
- Reads the full DNS record set for the configured domain.
- Updates the matching `A` or `AAAA` record and preserves the rest of the zone.
- Runs once or continuously on a configurable interval.

## Required environment variables

- `NETCUP_CUSTOMER_NUMBER`
- `NETCUP_API_KEY`
- `NETCUP_API_PASSWORD`
- `NETCUP_DOMAIN_NAME`

## Optional environment variables

- `NETCUP_RECORD_HOSTNAME` default: `@`
- `NETCUP_RECORD_TYPE` default: `A`
- `NETCUP_RECORD_PRIORITY` default: `0`
- `NETCUP_RECORD_TTL` default: unset
- `NETCUP_CREATE_IF_MISSING` default: `false`
- `CHECK_INTERVAL_SECONDS` default: `300`
- `REQUEST_TIMEOUT_SECONDS` default: `15`
- `RUN_ONCE` default: `false`
- `LOG_LEVEL` default: `INFO`
- `IPV4_CHECK_URLS`
- `IPV6_CHECK_URLS`

## Local run

```bash
cp .env.example .env
export $(grep -v '^#' .env | xargs)
python3 netcup_ddns.py
```

For a single execution:

```bash
RUN_ONCE=true python3 netcup_ddns.py
```

## Docker

```bash
docker build -t netcup-ddns-stack .
docker run --rm --env-file .env netcup-ddns-stack
```

For local Compose use:

```bash
docker compose up -d --build
```

## Portainer stack

Use [`docker-compose.portainer.yml`](./docker-compose.portainer.yml) as the stack definition. Replace the example values with your Netcup credentials and record settings.

## GitHub Actions / GHCR

The workflow at [`.github/workflows/ghcr.yml`](./.github/workflows/ghcr.yml) builds and pushes the container image to `ghcr.io/<owner>/<repo>` on:

- pushes to `main`
- version tags matching `v*`
- manual runs via `workflow_dispatch`

Tag behavior:

- `latest` is published only for version tags like `v1.0.0`
- branch pushes publish branch and commit-based tags, but not `latest`

## Notes

- The target domain must use Netcup nameservers.
- By default, the script expects the target record to already exist.
- Set `NETCUP_CREATE_IF_MISSING=true` if you want the updater to create the record when it is not present.
