"""The single Chromium launcher, shared by the collector and the judge demo (ARCHITECTURE §11,
ADR-011, DATASET.md §3).

Every launch gets a fresh temporary profile (deleted on close) with the configured prefs, the
SOCKS5 proxy with remote DNS only, the noise-disabling flags and ONE merged `--disable-features`
switch. Chromium honours only the last copy of that switch, and Playwright passes its own first,
so a second list would silently re-enable Playwright's (a P3 finding).

`preflight()` launches once (headless, no network) and inspects Chromium's own pages: the effective
command line (every configured flag present, the feature merge intact), the native user agent (to
derive the headed one) and the profile prefs. Call it once per process before visits.
"""

import contextlib
import json
import re
import tempfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from playwright.sync_api import BrowserContext, Playwright

from cipherpeek.collector.config import BrowserConfig, CollectorConfig

FEATURE_SWITCHES = ("--disable-features", "--enable-features")
HEADLESS_TOKEN, HEADED_TOKEN = "HeadlessChrome/", "Chrome/"


class LauncherError(RuntimeError):
    pass


def proxy_args(socks_proxy: str) -> list[str]:
    """SOCKS5 with remote DNS: the host resolves nothing except the proxy's own loopback address."""
    host = urlsplit(socks_proxy).hostname
    if urlsplit(socks_proxy).scheme != "socks5" or not host:
        raise ValueError(f"socks_proxy must be socks5://<host>:<port>, got {socks_proxy!r}")
    return [
        f"--proxy-server={socks_proxy}",
        f"--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE {host}",
    ]


def launch_args(cfg: CollectorConfig, extra: Sequence[str] = ()) -> list[str]:
    b = cfg.browser
    return [
        *proxy_args(cfg.endpoints.socks_proxy),
        *b.args,
        "--disable-features=" + ",".join(dict.fromkeys(b.disable_features)),
        *extra,
    ]


def write_profile(profile: Path, b: BrowserConfig) -> None:
    """Seed a fresh profile: per-profile prefs and browser-wide Local State prefs."""
    (profile / "Default").mkdir(parents=True, exist_ok=True)
    (profile / "Default" / "Preferences").write_text(json.dumps(b.prefs), encoding="utf-8")
    (profile / "Local State").write_text(json.dumps(b.local_state), encoding="utf-8")


def headed_user_agent(native: str) -> str:
    """The UA the same Chromium sends when headed: new headless mode only renames the product."""
    return native.replace(HEADLESS_TOKEN, HEADED_TOKEN)


def feature_switch_problems(command_line: str) -> list[str]:
    """Chromium keeps only the last `--disable-features`/`--enable-features`. Report any earlier
    copy whose features the last one drops (each would silently be re-enabled/disabled)."""
    problems = []
    for switch in FEATURE_SWITCHES:
        values = re.findall(re.escape(switch) + r"=(\S*)", command_line)
        if len(values) < 2:
            continue
        last = set(filter(None, values[-1].split(",")))
        for earlier in values[:-1]:
            lost = sorted(set(filter(None, earlier.split(","))) - last)
            if lost:
                problems.append(f"{switch}: the last copy drops {lost}")
    return problems


def missing_args(command_line: str, expected: Sequence[str]) -> list[str]:
    tokens = set(command_line.split())
    # chrome://version prints values containing spaces (host-resolver-rules) verbatim.
    return [a for a in expected if (a not in command_line if " " in a else a not in tokens)]


def pref_mismatches(prefs_internals: dict[str, Any], wanted: dict[str, Any]) -> list[str]:
    """Compare configured prefs with chrome://prefs-internals ({name: {"value": …}} nested)."""
    out = []

    def walk(want: Any, have: Any, path: str) -> None:
        if isinstance(want, dict):
            for k, v in want.items():
                sub = have.get(k, {}) if isinstance(have, dict) else {}
                walk(v, sub, f"{path}.{k}".lstrip("."))
        else:
            got = have.get("value", "<missing>") if isinstance(have, dict) else "<missing>"
            if got != want:
                out.append(f"{path}: want {want!r}, got {got!r}")

    walk(wanted, prefs_internals, "")
    return out


@dataclass
class Preflight:
    chromium_version: str
    native_user_agent: str
    user_agent: str | None  # the override every launch uses (None: native)
    command_line_ok: bool
    problems: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        # The UA is a public browser identifier; no hostnames, paths or site data are included.
        return {
            "chromium_version": self.chromium_version,
            "user_agent": self.user_agent or self.native_user_agent,
            "user_agent_overridden": self.user_agent is not None,
            "command_line_ok": self.command_line_ok,
            "problems": self.problems,
        }


class Launcher:
    """Launches fresh-profile Chromium contexts with the shared configuration."""

    def __init__(
        self, cfg: CollectorConfig, playwright: Playwright, headless: bool | None = None
    ) -> None:
        self.cfg = cfg
        self.pw = playwright
        self.headless = cfg.browser.headless if headless is None else headless
        self.preflight_result: Preflight | None = None

    @contextlib.contextmanager
    def launch(self, extra_args: Sequence[str] = ()) -> Iterator[BrowserContext]:
        if self.preflight_result is None:
            raise LauncherError("call preflight() before launching visits")
        with self._context(self.headless, extra_args, self.preflight_result.user_agent) as ctx:
            yield ctx

    @contextlib.contextmanager
    def _context(
        self, headless: bool, extra_args: Sequence[str], user_agent: str | None
    ) -> Iterator[BrowserContext]:
        b = self.cfg.browser
        with tempfile.TemporaryDirectory(prefix="cpk-profile-") as tmp:
            write_profile(Path(tmp), b)
            kwargs: dict[str, Any] = {"user_agent": user_agent} if user_agent else {}
            ctx = self.pw.chromium.launch_persistent_context(
                tmp,
                channel=b.channel,
                headless=headless,
                args=launch_args(self.cfg, extra_args),
                service_workers=b.service_workers,
                viewport={"width": b.viewport.width, "height": b.viewport.height},
                device_scale_factor=b.device_scale_factor,
                locale=b.locale,
                timezone_id=b.timezone,
                **kwargs,
            )
            try:
                yield ctx
            finally:
                ctx.close()

    def preflight(self) -> Preflight:
        """Launch once (headless; only chrome:// pages, no network) and verify the setup."""
        with self._context(True, (), None) as ctx:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto("chrome://version")
            command_line = page.inner_text("#command_line")
            native_ua = page.inner_text("#useragent").strip()
            version = ctx.browser.version if ctx.browser else "unknown"
            page.goto("chrome://prefs-internals")
            prefs = json.loads(page.inner_text("body"))
        problems = feature_switch_problems(command_line)
        missing = missing_args(command_line, launch_args(self.cfg))
        problems += [f"missing switch {a}" for a in missing]
        problems += pref_mismatches(prefs, self.cfg.browser.prefs)
        ua = headed_user_agent(native_ua) if self.cfg.browser.headed_user_agent else None
        if ua is not None and HEADED_TOKEN not in ua:
            problems.append("cannot derive the headed user agent")
        self.preflight_result = Preflight(
            chromium_version=version,
            native_user_agent=native_ua,
            user_agent=ua,
            command_line_ok=not problems,
            problems=problems,
        )
        if problems:
            raise LauncherError("browser preflight failed: " + "; ".join(problems))
        return self.preflight_result
