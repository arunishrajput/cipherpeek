"""Pure parts of the shared launcher (cipherpeek.collector.browser)."""

import json
from pathlib import Path

import pytest

from cipherpeek.collector.browser import (
    feature_switch_problems,
    headed_user_agent,
    launch_args,
    missing_args,
    pref_mismatches,
    proxy_args,
    write_profile,
)
from cipherpeek.collector.config import load_collector_config

CFG = load_collector_config()


def test_launch_args_have_one_merged_feature_switch_and_remote_dns() -> None:
    args = launch_args(CFG)
    features = [a for a in args if a.startswith("--disable-features=")]
    assert len(features) == 1
    listed = features[0].split("=", 1)[1].split(",")
    assert listed == list(dict.fromkeys(CFG.browser.disable_features))
    assert "--proxy-server=socks5://127.0.0.1:1080" in args
    assert "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1" in args
    assert "--disable-quic" in args


def test_proxy_args_require_socks5() -> None:
    with pytest.raises(ValueError):
        proxy_args("http://127.0.0.1:1080")


def test_feature_switch_problems() -> None:
    ok = "chrome --disable-features=A,B --x --disable-features=A,B,C"
    assert feature_switch_problems(ok) == []
    bad = "chrome --disable-features=A,B --disable-features=C"
    assert feature_switch_problems(bad) == ["--disable-features: the last copy drops ['A', 'B']"]
    assert feature_switch_problems("chrome --enable-features=X") == []


def test_missing_args() -> None:
    cl = "chrome --a --b=1 --rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"
    assert missing_args(cl, ["--a", "--b=1", "--rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"]) == []
    assert missing_args(cl, ["--b", "--c"]) == ["--b", "--c"]  # a prefix is not a match


def test_pref_mismatches() -> None:
    internals = {
        "safebrowsing": {"enabled": {"value": False}, "enhanced": {"value": True}},
        "net": {"network_prediction_options": {"value": 2}},
    }
    wanted = {"safebrowsing": {"enabled": False, "enhanced": False}, "net": {"x": 1}}
    assert pref_mismatches(internals, wanted) == [
        "safebrowsing.enhanced: want False, got True",
        "net.x: want 1, got '<missing>'",
    ]


def test_headed_user_agent() -> None:
    native = "Mozilla/5.0 (X) AppleWebKit/537.36 (KHTML, like Gecko) HeadlessChrome/160.0.0.0 S"
    assert headed_user_agent(native) == native.replace("HeadlessChrome/", "Chrome/")
    assert headed_user_agent("… Chrome/160 …") == "… Chrome/160 …"


def test_write_profile(tmp_path: Path) -> None:
    write_profile(tmp_path, CFG.browser)
    prefs = json.loads((tmp_path / "Default" / "Preferences").read_text())
    local = json.loads((tmp_path / "Local State").read_text())
    assert prefs["safebrowsing"]["enabled"] is False
    assert prefs["net"]["network_prediction_options"] == 2
    assert local["dns_over_https"]["mode"] == "off"
