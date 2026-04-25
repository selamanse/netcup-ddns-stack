#!/usr/bin/env python3
"""Update a Netcup DNS record to the current external IP."""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import sys
import time
from dataclasses import dataclass
from typing import Any
from urllib import error, request

API_URL = "https://ccp.netcup.net/run/webservice/servers/endpoint.php?JSON"
DEFAULT_IPV4_SOURCES = (
    "https://api.ipify.org",
    "https://ipv4.icanhazip.com",
    "https://ifconfig.me/ip",
)
DEFAULT_IPV6_SOURCES = (
    "https://api64.ipify.org",
    "https://ipv6.icanhazip.com",
    "https://ifconfig.me/ip",
)


class ConfigError(RuntimeError):
    """Raised when required configuration is missing or invalid."""


class NetcupApiError(RuntimeError):
    """Raised when the Netcup API returns an error payload."""


@dataclass(frozen=True)
class Config:
    customer_number: str
    api_key: str
    api_password: str
    domain_name: str
    record_hostname: str
    record_type: str
    record_priority: str
    ttl: str
    check_interval_seconds: int
    request_timeout_seconds: int
    create_if_missing: bool
    run_once: bool
    log_level: str


def env_flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer") from exc


def load_config() -> Config:
    required = {
        "NETCUP_CUSTOMER_NUMBER": os.getenv("NETCUP_CUSTOMER_NUMBER"),
        "NETCUP_API_KEY": os.getenv("NETCUP_API_KEY"),
        "NETCUP_API_PASSWORD": os.getenv("NETCUP_API_PASSWORD"),
        "NETCUP_DOMAIN_NAME": os.getenv("NETCUP_DOMAIN_NAME"),
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise ConfigError(f"Missing required environment variables: {', '.join(missing)}")

    record_type = os.getenv("NETCUP_RECORD_TYPE", "A").strip().upper()
    if record_type not in {"A", "AAAA"}:
        raise ConfigError("NETCUP_RECORD_TYPE must be A or AAAA")

    record_hostname = os.getenv("NETCUP_RECORD_HOSTNAME", "@").strip() or "@"
    record_priority = os.getenv("NETCUP_RECORD_PRIORITY", "0").strip() or "0"
    ttl = os.getenv("NETCUP_RECORD_TTL", "").strip()

    return Config(
        customer_number=required["NETCUP_CUSTOMER_NUMBER"] or "",
        api_key=required["NETCUP_API_KEY"] or "",
        api_password=required["NETCUP_API_PASSWORD"] or "",
        domain_name=(required["NETCUP_DOMAIN_NAME"] or "").strip().rstrip("."),
        record_hostname=record_hostname,
        record_type=record_type,
        record_priority=record_priority,
        ttl=ttl,
        check_interval_seconds=env_int("CHECK_INTERVAL_SECONDS", 300),
        request_timeout_seconds=env_int("REQUEST_TIMEOUT_SECONDS", 15),
        create_if_missing=env_flag("NETCUP_CREATE_IF_MISSING", False),
        run_once=env_flag("RUN_ONCE", False),
        log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper() or "INFO",
    )


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)s %(message)s",
    )


def get_ip_sources(record_type: str) -> list[str]:
    env_name = "IPV6_CHECK_URLS" if record_type == "AAAA" else "IPV4_CHECK_URLS"
    configured = os.getenv(env_name)
    if configured:
        return [value.strip() for value in configured.split(",") if value.strip()]
    return list(DEFAULT_IPV6_SOURCES if record_type == "AAAA" else DEFAULT_IPV4_SOURCES)


def validate_ip(ip_text: str, record_type: str) -> str:
    parsed = ipaddress.ip_address(ip_text)
    if record_type == "A" and parsed.version != 4:
        raise ValueError(f"Expected an IPv4 address, got {ip_text}")
    if record_type == "AAAA" and parsed.version != 6:
        raise ValueError(f"Expected an IPv6 address, got {ip_text}")
    return str(parsed)


def fetch_text(url: str, timeout: int) -> str:
    req = request.Request(url, headers={"User-Agent": "netcup-ddns-stack/1.0"})
    with request.urlopen(req, timeout=timeout) as response:
        return response.read().decode("utf-8").strip()


def get_external_ip(config: Config) -> str:
    last_error: Exception | None = None
    for url in get_ip_sources(config.record_type):
        try:
            candidate = fetch_text(url, timeout=config.request_timeout_seconds)
            ip_text = validate_ip(candidate, config.record_type)
            logging.info("Detected external %s address %s via %s", config.record_type, ip_text, url)
            return ip_text
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            logging.warning("Failed to obtain IP from %s: %s", url, exc)
    raise RuntimeError(f"Unable to determine external {config.record_type} address") from last_error


class NetcupClient:
    def __init__(self, config: Config) -> None:
        self.config = config
        self.api_session_id: str | None = None

    def call(self, action: str, param: dict[str, Any]) -> dict[str, Any]:
        payload = json.dumps({"action": action, "param": param}).encode("utf-8")
        req = request.Request(
            API_URL,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "netcup-ddns-stack/1.0",
            },
            method="POST",
        )
        try:
            with request.urlopen(req, timeout=self.config.request_timeout_seconds) as response:
                data = json.loads(response.read().decode("utf-8"))
        except error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            raise NetcupApiError(f"HTTP {exc.code} from Netcup API: {body}") from exc
        except error.URLError as exc:
            raise NetcupApiError(f"Netcup API request failed: {exc}") from exc

        if data.get("status") != "success":
            raise NetcupApiError(
                "Netcup API error "
                f"{data.get('statuscode')}: {data.get('shortmessage')} - {data.get('longmessage')}"
            )
        return data

    def login(self) -> None:
        response = self.call(
            "login",
            {
                "customernumber": self.config.customer_number,
                "apikey": self.config.api_key,
                "apipassword": self.config.api_password,
            },
        )
        self.api_session_id = response["responsedata"]["apisessionid"]
        logging.info("Authenticated against Netcup API")

    def logout(self) -> None:
        if not self.api_session_id:
            return
        try:
            self.call(
                "logout",
                self.auth_params(),
            )
            logging.info("Closed Netcup API session")
        finally:
            self.api_session_id = None

    def auth_params(self) -> dict[str, Any]:
        if not self.api_session_id:
            raise NetcupApiError("Missing Netcup API session")
        return {
            "customernumber": self.config.customer_number,
            "apikey": self.config.api_key,
            "apisessionid": self.api_session_id,
        }

    def info_dns_records(self) -> list[dict[str, Any]]:
        response = self.call(
            "infoDnsRecords",
            {
                **self.auth_params(),
                "domainname": self.config.domain_name,
            },
        )
        return response["responsedata"]["dnsrecords"]

    def update_dns_records(self, records: list[dict[str, Any]]) -> None:
        self.call(
            "updateDnsRecords",
            {
                **self.auth_params(),
                "domainname": self.config.domain_name,
                "dnsrecordset": {"dnsrecords": records},
            },
        )


def normalize_hostname(hostname: str) -> str:
    hostname = hostname.strip()
    return "@" if hostname in {"", "@"} else hostname.rstrip(".")


def normalize_record(record: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(record)
    normalized["hostname"] = normalize_hostname(str(normalized.get("hostname", "@")))
    normalized["type"] = str(normalized.get("type", "")).upper()
    return normalized


def make_record(config: Config, ip_address: str) -> dict[str, Any]:
    record = {
        "hostname": config.record_hostname,
        "type": config.record_type,
        "priority": config.record_priority,
        "destination": ip_address,
        "deleterecord": False,
        "state": "yes",
    }
    if config.ttl:
        record["ttl"] = config.ttl
    return record


def update_target_records(records: list[dict[str, Any]], config: Config, ip_address: str) -> tuple[bool, list[dict[str, Any]]]:
    updated_records: list[dict[str, Any]] = []
    target_hostname = normalize_hostname(config.record_hostname)
    changed = False
    matches = 0

    for original in records:
        record = normalize_record(original)
        if record.get("hostname") == target_hostname and record.get("type") == config.record_type:
            matches += 1
            destination = str(record.get("destination", "")).strip()
            if destination != ip_address:
                record["destination"] = ip_address
                if "ttl" in record and config.ttl:
                    record["ttl"] = config.ttl
                changed = True
        updated_records.append(record)

    if matches == 0:
        if not config.create_if_missing:
            raise RuntimeError(
                f"No matching DNS record found for hostname={target_hostname!r} type={config.record_type}. "
                "Set NETCUP_CREATE_IF_MISSING=true to create it."
            )
        updated_records.append(make_record(config, ip_address))
        changed = True
        logging.info(
            "Target record hostname=%s type=%s was missing and will be created",
            target_hostname,
            config.record_type,
        )

    return changed, updated_records


def run_once(config: Config) -> bool:
    external_ip = get_external_ip(config)
    client = NetcupClient(config)
    client.login()
    try:
        records = client.info_dns_records()
        changed, updated_records = update_target_records(records, config, external_ip)
        if not changed:
            logging.info(
                "No DNS change required for %s %s.%s",
                config.record_type,
                config.record_hostname,
                config.domain_name,
            )
            return False

        client.update_dns_records(updated_records)
        logging.info(
            "Updated %s record %s.%s to %s",
            config.record_type,
            config.record_hostname,
            config.domain_name,
            external_ip,
        )
        return True
    finally:
        client.logout()


def main() -> int:
    try:
        config = load_config()
        configure_logging(config.log_level)
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    while True:
        try:
            run_once(config)
        except Exception as exc:  # noqa: BLE001
            logging.exception("Update cycle failed: %s", exc)
            if config.run_once:
                return 1

        if config.run_once:
            return 0

        time.sleep(config.check_interval_seconds)


if __name__ == "__main__":
    raise SystemExit(main())
