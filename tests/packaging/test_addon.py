"""Phase 5 criteria 1 (automatic part), 2b and 4d: the add-on declaration (SPEC 11)."""

from __future__ import annotations

import tomllib
from pathlib import Path, PurePosixPath

import yaml

from app.api.config import VERSION

REPO = Path(__file__).resolve().parents[2]
ADDON = REPO / "addon"
CONFIG = yaml.safe_load((ADDON / "config.yaml").read_text("utf-8"))


def test_access_and_isolation() -> None:
    assert CONFIG["ingress"] is True
    assert CONFIG["panel_admin"] is False  # SPEC 11 and D-11: the levels are applied by Caudal
    assert CONFIG["homeassistant_api"] is False
    assert CONFIG["hassio_api"] is False and CONFIG["auth_api"] is False
    assert CONFIG["docker_api"] is False and CONFIG["full_access"] is False
    assert CONFIG["host_network"] is False
    assert CONFIG["map"] == []
    assert CONFIG["apparmor"] is True
    assert "ports" not in CONFIG and "ports_description" not in CONFIG
    for dangerous in ("privileged", "devices", "udev", "kernel_modules", "usb", "uart", "gpio"):
        assert dangerous not in CONFIG
    assert CONFIG["services"] == ["mqtt:want"]


def test_architectures_and_image() -> None:
    assert CONFIG["arch"] == ["amd64", "aarch64"]
    assert CONFIG["image"].startswith("ghcr.io/")
    assert CONFIG["init"] is False


def test_version_matches_the_application() -> None:
    project = tomllib.loads((REPO / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    assert CONFIG["version"] == VERSION == project


def test_options_and_schema() -> None:
    assert CONFIG["options"]["admins"] == []  # nobody is admin by default (SPEC 9.1)
    assert set(CONFIG["options"]) == set(CONFIG["schema"])
    assert CONFIG["schema"]["admins"] == ["str(1,64)"]


def test_cold_backup_takes_the_whole_data_directory() -> None:
    """The add-on is stopped and nothing of /data but tmp/ is left out (DECISIONS, 1.0.0rc2)."""
    assert CONFIG["backup"] == "cold"
    assert "backup_pre" not in CONFIG and "backup_post" not in CONFIG
    assert CONFIG["backup_exclude"] == ["tmp/*", "pre-migration/*", "snapshot/*"]
    # the Supervisor matches from the right of the full path: nothing needed may match
    for name in ("caudal.db", "caudal.db-wal", "caudal.db-shm", "secret.key", "pepper.key",
                 "provider_keys.json", "install_id", "options.json", "tls/key.pem"):  # fmt: skip
        full = PurePosixPath("/mnt/data/supervisor/addons/data/local_caudal") / name
        assert not any(full.match(p) for p in CONFIG["backup_exclude"]), name
    live = PurePosixPath("/data/caudal.db")
    assert not any(live.match(p) for p in CONFIG["backup_exclude"])
    for name in ("pre-migration/caudal-0019.db", "pre-migration/caudal-0019.db.partial"):
        assert (PurePosixPath("/data") / name).match("pre-migration/*"), name
    assert PurePosixPath("/data/snapshot/caudal.db").match("snapshot/*")
    assert not PurePosixPath("/data/snapshot").match("snapshot/*")
    assert (REPO / "docker" / "dbtool.py").is_file()
    assert (REPO / "docker" / "drop.sh").stat().st_mode & 0o111


def test_translations_cover_every_option_in_both_languages() -> None:
    en = yaml.safe_load((ADDON / "translations" / "en.yaml").read_text("utf-8"))
    es = yaml.safe_load((ADDON / "translations" / "es.yaml").read_text("utf-8"))
    for catalog in (en, es):
        assert set(catalog["configuration"]) == set(CONFIG["options"])
        for entry in catalog["configuration"].values():
            assert entry["name"].strip() and entry["description"].strip()
    assert en["configuration"]["admins"]["name"] != es["configuration"]["admins"]["name"]


def test_docs_and_checklist_exist_and_document_the_mqtt_warning() -> None:
    docs = (ADDON / "DOCS.md").read_text("utf-8")
    assert "Every Home Assistant user" in docs and "Todo usuario de Home" in docs
    checklist = (REPO / "docs" / "addon-checklist.es.md").read_text("utf-8")
    for needle in ("amd64", "aarch64", "aplicación móvil", "172.30.32.2", "copia de seguridad"):
        assert needle.lower() in checklist.lower()
    assert (REPO / "repository.yaml").is_file()


def test_own_apparmor_profile_named_after_the_slug() -> None:
    """F5-B9: ``apparmor: true`` with a profile of our own (THREAT_MODEL CON-E3)."""
    import re

    assert CONFIG["apparmor"] is True
    text = (ADDON / "apparmor.txt").read_text("utf-8")
    assert re.search(rf"^profile {CONFIG['slug']} flags=\(", text, re.M)
    rules = [
        ln.strip() for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith("#")
    ]
    assert "network inet tcp," in rules
    assert "file," in rules  # reads allowed: the shape of the Home Assistant documentation
    assert "deny network raw," in rules and "deny mount," in rules and "deny ptrace," in rules
    # writes and execution denied where it matters; no admin capabilities
    for tree in ("/opt", "/usr", "/bin", "/sbin", "/lib", "/etc"):
        assert f"deny {tree}/** wl," in rules, tree
    for tree in ("/data", "/tmp", "/var", "/run", "/dev/shm", "/home", "/root"):
        assert f"deny {tree}/** mx," in rules, tree  # nothing writable runs or maps code
    for tree in ("/home", "/srv", "/mnt", "/media"):
        assert f"deny {tree}/** wl," in rules, tree
    assert not any(r.startswith("capability sys_") or r == "capability," for r in rules)
    # no explicit write grants beyond `file,`
    assert not [r for r in rules if re.match(r"/\S+ [a-z]*w[a-z]*,", r)]


def test_the_add_on_has_its_own_icon_and_logo() -> None:
    # Home Assistant shows icon.png (square) on the add-on card and logo.png on its page.
    for name, size in (("icon.png", (128, 128)), ("logo.png", (250, 100))):
        data = (ADDON / name).read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n", name
        width, height = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
        assert (width, height) == size, name
        assert len(data) < 64 * 1024, name
