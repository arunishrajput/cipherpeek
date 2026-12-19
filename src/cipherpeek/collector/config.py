"""Schemas for `configs/collector.yaml` and `configs/sites.yaml`. Like the other config modules,
fields have no defaults: the YAML files are the only source of tunables."""

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import Field, NonNegativeFloat, PositiveFloat, PositiveInt, field_validator

from cipherpeek.common.config import StrictModel, load_yaml

# Bump when the visit procedure changes in a way the config doesn't capture (2: late_start, P3).
COLLECTOR_SCHEMA = 2
SITE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")  # a label, never a hostname (no dots)
Kind = Literal["monitored", "unmonitored"]


class Endpoints(StrictModel):
    socks_proxy: str
    client_api: str
    observer_api: str
    exit_api: str
    http_timeout_s: PositiveFloat


class Viewport(StrictModel):
    width: PositiveInt
    height: PositiveInt


class BrowserConfig(StrictModel):
    channel: str
    headless: bool
    headed_user_agent: bool
    viewport: Viewport
    device_scale_factor: PositiveFloat
    locale: str
    timezone: str
    service_workers: Literal["allow", "block"]
    args: tuple[str, ...]
    disable_features: tuple[str, ...]
    prefs: dict[str, Any]
    local_state: dict[str, Any]

    @field_validator("args")
    @classmethod
    def _no_managed_switches(cls, args: tuple[str, ...]) -> tuple[str, ...]:
        managed = ("--disable-features", "--proxy-server", "--host-resolver-rules", "--user-data")
        bad = [a for a in args if a.startswith(managed) or not a.startswith("--")]
        if bad:
            raise ValueError(f"set by the launcher itself, not in browser.args: {bad}")
        return args


class VisitConfig(StrictModel):
    nav_timeout_s: PositiveFloat
    idle_margin_s: NonNegativeFloat
    idle_wait_max_s: PositiveFloat
    idle_confirm_s: PositiveFloat
    record_start_timeout_s: PositiveFloat
    dwell_min_s: NonNegativeFloat
    dwell_max_s: PositiveFloat
    record_finish_timeout_s: PositiveFloat
    launch_tolerance_s: NonNegativeFloat
    poll_interval_s: PositiveFloat
    infra_wait_max_s: PositiveFloat


class QualityConfig(StrictModel):
    min_packets: PositiveInt
    min_bytes_in: PositiveInt
    cap_hit_policy: Literal["keep", "quarantine"]
    quarantine_consent: bool
    max_retries: int = Field(ge=0)
    site_block_after: PositiveInt
    captcha_title_patterns: tuple[str, ...]
    captcha_selectors: tuple[str, ...]
    consent_selectors: tuple[str, ...]

    @field_validator("captcha_title_patterns")
    @classmethod
    def _valid_regexes(cls, patterns: tuple[str, ...]) -> tuple[str, ...]:
        for p in patterns:
            re.compile(p)
        return patterns


class RoundsConfig(StrictModel):
    seed: int
    min_site_gap_s: NonNegativeFloat


class ProbeConfig(StrictModel):
    visits: PositiveInt


class LeakcheckConfig(StrictModel):
    idle_s: PositiveFloat
    dwell_s: NonNegativeFloat
    capture_mode: Literal["Default", "IncludeSensitive", "Everything"]


class OutageConfig(StrictModel):
    """P9: the host's internet went away (the exit can't open any connection). Not part of
    collector_version: it only decides when to wait, never how a visit is done or assessed."""

    probe_port: int = Field(ge=1, le=65535)  # TCP connect to the site's host from this Mac
    probe_timeout_s: float = Field(gt=0)
    poll_s: float = Field(gt=0)
    wait_max_s: float = Field(gt=0)  # then the run stops (collect_resilient.sh re-runs it)


class CollectorConfig(StrictModel):
    endpoints: Endpoints
    outage: OutageConfig
    browser: BrowserConfig
    visit: VisitConfig
    quality: QualityConfig
    rounds: RoundsConfig
    probe: ProbeConfig
    leakcheck: LeakcheckConfig


def load_collector_config(path: str | Path | None = None) -> CollectorConfig:
    return CollectorConfig.model_validate(load_yaml(path or "collector"))


def collector_version(cfg: CollectorConfig) -> str:
    """`<schema>-<8 hex>`: changes whenever the browser, visit or quality settings change."""
    parts = {k: getattr(cfg, k).model_dump(mode="json") for k in ("browser", "visit", "quality")}
    blob = json.dumps(parts, sort_keys=True, separators=(",", ":"))
    return f"{COLLECTOR_SCHEMA}-{hashlib.sha256(blob.encode()).hexdigest()[:8]}"


# --- sites ---------------------------------------------------------------------------------------


class Site(StrictModel):
    id: str
    url: str
    kind: Kind
    group_hint: str
    notes: str
    final_hosts: tuple[str, ...] = ()

    @field_validator("id")
    @classmethod
    def _id_is_label(cls, v: str) -> str:
        if not SITE_ID.fullmatch(v):
            raise ValueError(f"site id must match {SITE_ID.pattern} (a label, not a host): {v!r}")
        return v

    @field_validator("url")
    @classmethod
    def _https_landing_page(cls, v: str) -> str:
        parts = urlsplit(v)
        if parts.scheme != "https" or not parts.hostname or parts.query or parts.fragment:
            raise ValueError(f"url must be a plain https URL: {v!r}")
        return v

    @property
    def host(self) -> str:
        host = urlsplit(self.url).hostname
        assert host
        return host

    def final_host_ok(self, final_url: str) -> bool:
        """The page ended on the site's own host (or a subdomain), or an explicitly allowed one."""
        host = (urlsplit(final_url).hostname or "").lower()
        base = self.host.lower().removeprefix("www.")
        return host == base or host.endswith("." + base) or host in self.final_hosts


class SitesConfig(StrictModel):
    sites: tuple[Site, ...]
    spares: tuple[Site, ...]

    @field_validator("spares")
    @classmethod
    def _unique(cls, spares: tuple[Site, ...], info: Any) -> tuple[Site, ...]:
        everything = [*info.data.get("sites", ()), *spares]
        ids = [s.id for s in everything]
        hosts = [s.host.removeprefix("www.") for s in everything]
        for name, values in (("id", ids), ("host", hosts)):
            dup = sorted({v for v in values if values.count(v) > 1})
            if dup:
                raise ValueError(f"duplicate site {name}s: {dup}")
        return spares

    def by_kind(self, kind: Kind) -> list[Site]:
        return [s for s in self.sites if s.kind == kind]

    def get(self, site_id: str) -> Site:
        for s in (*self.sites, *self.spares):
            if s.id == site_id:
                return s
        raise KeyError(f"unknown site id {site_id!r}")


def load_sites(path: str | Path | None = None) -> SitesConfig:
    return SitesConfig.model_validate(load_yaml(path or "sites"))
