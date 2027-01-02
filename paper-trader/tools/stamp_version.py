"""Stamp one VERSION into computer + iPhone sources, then rebuild phone + zips.

Usage:
  python3 tools/stamp_version.py              # stamp current VERSION file
  python3 tools/stamp_version.py --bump       # bump patch (1.10.41 -> 1.10.42) then stamp
  python3 tools/stamp_version.py 1.10.42      # set exact version then stamp

Every new download must change the number — use --bump before shipping.
"""

from __future__ import annotations

import argparse
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent


def parse_version(text: str) -> tuple[int, ...]:
    parts = [int(piece) for piece in str(text).strip().split(".") if piece.isdigit()]
    if len(parts) < 2:
        raise ValueError(f"Bad version: {text!r}")
    return tuple(parts)


def format_version(parts: tuple[int, ...]) -> str:
    return ".".join(str(piece) for piece in parts)


def bump_patch(version: str) -> str:
    parts = list(parse_version(version))
    while len(parts) < 3:
        parts.append(0)
    parts[-1] += 1
    return format_version(tuple(parts))


def cache_tag(version: str) -> str:
    return "".join(ch for ch in version if ch.isdigit())


def replace_file(path: Path, pattern: str, repl: str, *, flags: int = 0, required: bool = True) -> None:
    text = path.read_text(encoding="utf-8")
    next_text, count = re.subn(pattern, repl, text, flags=flags)
    if required and count < 1:
        raise RuntimeError(f"No match in {path} for {pattern!r}")
    path.write_text(next_text, encoding="utf-8")


def stamp(version: str) -> None:
    parse_version(version)  # validate
    tag = cache_tag(version)
    (ROOT / "VERSION").write_text(version + "\n", encoding="utf-8")

    replace_file(ROOT / "paper_trader" / "__init__.py", r'__version__\s*=\s*"[^"]*"', f'__version__ = "{version}"')
    replace_file(ROOT / "web" / "app.js", r'const VERSION = "[^"]*";', f'const VERSION = "{version}";')
    replace_file(ROOT / "web" / "desk_tools_engine.js", r'const VERSION = "[^"]*";', f'const VERSION = "{version}";')
    replace_file(
        ROOT / "web" / "index.html",
        r'<meta name="paper-build" content="[^"]*">',
        f'<meta name="paper-build" content="{version}">',
    )
    replace_file(
        ROOT / "web" / "index.html",
        r'(<span id="build-tag" class="build-tag">)[^<]*(</span>)',
        rf"\g<1>{version}\g<2>",
    )
    replace_file(
        ROOT / "web" / "index.html",
        r'(src="(?:live|engine|study|frames|fibs|volume_spike_engine|volume_spike_ui|range_print_engine|range_print_ui|alerts_ui|options_tools|f401k|options_desk|master_finance_ui|booster|desk_tools_engine|first_principles_engine|future_proof_quant_guard|master_elite_engine|aegis9_green_signals|quant_bridge|daily_trade_ledger|about_to_fire_radar|desk_tools_panel|app)\.js)\?v=[^"]*"',
        rf'\1?v={tag}"',
    )
    replace_file(ROOT / "paper_trader" / "install.py", r'KEEP_VERSION = "[^"]*"', f'KEEP_VERSION = "{version}"')
    parts = version.split(".")
    keep_tuple = "(" + ",".join(str(int(p)) for p in parts[:3]) + ")"
    replace_file(
        ROOT / "tools" / "pick_upgrade_zip.py",
        r"KEEP_SEAL = \([^)]*\)",
        f"KEEP_SEAL = {keep_tuple}",
        required=False,
    )
    replace_file(
        ROOT / "Start-Paper-Trader.bat",
        r"echo keep=\([^)]*\)",
        f"echo keep={keep_tuple}",
        required=False,
    )
    # Keep Windows path backslashes doubled in source (Documents\\Paper Trader).
    replace_file(
        ROOT / "paper_trader" / "install.py",
        r"(Documents(?:\\\\)+Paper Trader \()\d+\.\d+\.\d+(\))",
        rf"\g<1>{version}\g<2>",
        required=False,
    )
    replace_file(
        ROOT / "paper_trader" / "install.py",
        r"(Guides keep Documents(?:\\\\)+Paper Trader )\d+\.\d+\.\d+( only\.)",
        rf"\g<1>{version}\g<2>",
        required=False,
    )
    replace_file(
        ROOT / "paper_trader" / "install.py",
        r"(default )\d+\.\d+\.\d+",
        rf"\g<1>{version}",
        required=False,
    )
    replace_file(
        ROOT / "paper_trader" / "cli.py",
        r"Keep Paper Trader \d+\.\d+\.\d+ only",
        f"Keep Paper Trader {version} only",
        required=False,
    )
    replace_file(
        ROOT / "paper_trader" / "sync.py",
        r'PaperTrader-Desk/\d+\.\d+\.\d+',
        f"PaperTrader-Desk/{version}",
    )
    replace_file(
        ROOT / "paper_trader" / "desk_pool.py",
        r'PaperTrader-DeskPool/\d+\.\d+\.\d+',
        f"PaperTrader-DeskPool/{version}",
    )
    replace_file(
        ROOT / "paper_trader" / "desk_pool.py",
        r'"version": "\d+\.\d+\.\d+"',
        f'"version": "{version}"',
    )

    for bat_name, patterns in (
        (
            "Erase-Other-Paper-Traders.bat",
            [
                (r"keep \d+\.\d+\.\d+ only", f"keep {version} only"),
                (r"Keep Paper Trader \d+\.\d+\.\d+", f"Keep Paper Trader {version}"),
            ],
        ),
        (
            "1 Allow Paper Trader.bat",
            [
                (r"Paper Trader \d+\.\d+\.\d+", f"Paper Trader {version}"),
            ],
        ),
    ):
        path = ROOT / bat_name
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for pattern, repl in patterns:
            text, _ = re.subn(pattern, repl, text)
        path.write_text(text, encoding="utf-8")


    # Windows launchers — never leave a hard-locked old seal that refuses the new zip.
    start_bat = ROOT / "Start-Paper-Trader.bat"
    if start_bat.is_file():
        start_text = start_bat.read_text(encoding="utf-8", errors="ignore")
        if 'set "KEEP_SEAL=' in start_text:
            start_text = re.sub(r'set "KEEP_SEAL=[^"]*"', f'set "KEEP_SEAL={version}"', start_text)
        else:
            start_text = start_text.replace(
                "setlocal EnableExtensions EnableDelayedExpansion\n",
                "setlocal EnableExtensions EnableDelayedExpansion\n"
                f'set "KEEP_SEAL={version}"\n',
                1,
            )
        start_text = re.sub(r"echo keep=\([^)]*\)", f"echo keep={keep_tuple}", start_text)
        start_text = re.sub(r"Paper-Trader-\d+\.\d+\.\d+\.zip", f"Paper-Trader-{version}.zip", start_text)
        start_text = re.sub(r"need \d+\.\d+\.\d+ with Master 401k", f"need {version} with Master 401k", start_text)
        start_text = re.sub(r"seal \d+\.\d+\.\d+ with Master 401k", f"seal {version} with Master 401k", start_text)
        start_text = re.sub(r"seal says \d+\.\d+\.\d+ but Master", f"seal says {version} but Master", start_text)
        start_text = re.sub(r"\(need \d+\.\d+\.\d+\^\)", f"(need {version}^)", start_text)
        start_bat.write_text(start_text, encoding="utf-8")

    for bat_name in (
        "0 FIX Desk Now.bat",
        "FORCE-UPGRADE.bat",
        "EXTRACT-THEN-UPGRADE.txt",
        "UNLOCK-THEN-FIX.bat",
        "INSTALL.bat",
    ):
        bat = ROOT / bat_name
        if not bat.is_file():
            continue
        bat_text = bat.read_text(encoding="utf-8", errors="ignore")
        bat_text = re.sub(r"Paper Trader \d+\.\d+\.\d+", f"Paper Trader {version}", bat_text)
        bat_text = re.sub(r"Paper-Trader-\d+\.\d+\.\d+\.zip", f"Paper-Trader-{version}.zip", bat_text)
        bat_text = re.sub(r"Paper-Trader-\d+(?=\\b|/|\"|\s|$)", f"Paper-Trader-{version.replace('.', '')}", bat_text)
        bat_text = re.sub(r'if /I not "!CHECK!"=="\d+\.\d+\.\d+"', f'if /I not "!CHECK!"=="{version}"', bat_text)
        bat_text = re.sub(r'if /I "!HERESEAL!"=="\d+\.\d+\.\d+"', f'if /I "!HERESEAL!"=="{version}"', bat_text)
        bat_text = re.sub(r"\(need \d+\.\d+\.\d+\^\)", f"(need {version}^)", bat_text)
        bat_text = re.sub(r"Still not \d+\.\d+\.\d+\.", f"Still not {version}.", bat_text)
        bat_text = re.sub(r"starting \d+\.\d+\.\d+ from Documents", f"starting {version} from Documents", bat_text)
        bat_text = re.sub(r"Header must say Version \d+\.\d+\.\d+", f"Header must say Version {version}", bat_text)
        bat.write_text(bat_text, encoding="utf-8")

    replace_file(
        ROOT / "paper_trader" / "install.py",
        r"download Paper-Trader-\d+\.\d+\.\d+\.zip from the chat",
        f"download Paper-Trader-{version}.zip from the chat",
        required=False,
    )

    note = ROOT / f"Paper-Trader-{version}-slim.txt"
    note.write_text(
        f"Paper Trader {version} — computer zip + iPhone single-file desk. Seal must read {version}.\n",
        encoding="utf-8",
    )


def build_phone() -> None:
    from tools.build_phone import build

    out = build()
    print(out, out.stat().st_size)


# Never ship secrets / local desk state / build junk in the download zip.
_ZIP_SKIP_NAMES = {
    ".env",
    "schwab_tokens.json",
    "paper_state.json",
    "paper_book.json",
    "options_book.json",
    "learn_state.json",
    "learn_watch.json",
    "learn.lock",
    "breaker.json",
    "scan_state.json",
    "sizing_prefs.json",
    "precision_log.jsonl",
    "command_center_pin.json",
    "command_center_state.json",
    "risk_kill.json",
    "order_ids.json",
    "alerts_log.jsonl",
    "risk_prefs.json",
    "risk_week.json",
    "quants_loss.json",
    "brackets.json",
    "schwab_reconcile.json",
    "schwab_token.json",
    "live_orders.json",
}
# secrets/ is a directory skip below
_ZIP_SKIP_DIR_NAMES = {
    "__pycache__",
    ".git",
    "node_modules",
    "tests",
    ".pytest_cache",
    "artifacts",  # never nest download zips inside the bot pack
    "runtime",  # copied from previous full zip (Windows python.exe bundle)
    "secrets",
    "logs",
    "desk_state",
    "ai_models",
    "backups",
    ".venv",
    "venv",
}


def _zip_skip_path(rel: Path) -> bool:
    """True when this relative path under paper-trader/ must not ship."""
    parts = rel.parts
    if not parts:
        return True
    if rel.as_posix() in {"tests/test_desk_invariants.py", "tests/test_smoke.py"}:
        return False
    if parts[0] in _ZIP_SKIP_DIR_NAMES:
        return True
    if any(part in _ZIP_SKIP_DIR_NAMES for part in parts):
        return True
    name = parts[-1]
    if name in _ZIP_SKIP_NAMES:
        return True
    if name.endswith((".pyc", ".pyo", ".tmp", ".zip")):
        return True
    if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
        return True
    # Old slim companion notes — never nest inside the pack.
    if name.startswith("Paper-Trader-") and name.endswith("-slim.txt"):
        return True
    return False


def _iter_ship_files() -> list[Path]:
    """Every file under ROOT that belongs in Paper-Trader.zip (except runtime/)."""
    files: list[Path] = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT)
        if _zip_skip_path(rel):
            continue
        files.append(path)
    return sorted(files, key=lambda p: p.relative_to(ROOT).as_posix())


def _copy_runtime_from_zip(zout: zipfile.ZipFile, donor: Path) -> int:
    """Pull Windows runtime/ from the previous full zip (not on the Linux build host)."""
    if not donor.is_file():
        return 0
    count = 0
    with zipfile.ZipFile(donor, "r") as zin:
        for info in zin.infolist():
            name = info.filename.replace("\\", "/")
            if not name.startswith("paper-trader/runtime/"):
                continue
            if name.endswith("/"):
                continue
            zout.writestr(info, zin.read(info.filename))
            count += 1
    return count


def build_zips(version: str) -> None:
    """Rebuild Paper-Trader.zip from the LIVE tree — never patch a stale zip file list."""
    full_zip = REPO / "Paper-Trader.zip"
    slim_zip = ROOT / f"Paper-Trader-{version}-slim.zip"
    # Keep prior full zip only long enough to copy runtime/, then replace it.
    donor = full_zip if full_zip.is_file() else None
    donor_tmp = None
    if donor is not None:
        donor_tmp = full_zip.with_suffix(".zip.runtime-donor")
        donor_tmp.write_bytes(donor.read_bytes())
        donor = donor_tmp

    ship = _iter_ship_files()
    if not ship:
        raise RuntimeError("No files found to pack into Paper-Trader.zip")

    def write_pack(zip_path: Path, *, slim: bool) -> None:
        tmp = zip_path.with_suffix(zip_path.suffix + ".tmp")
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            for path in ship:
                rel = path.relative_to(ROOT).as_posix()
                zout.write(path, "paper-trader/" + rel)
            note = ROOT / f"Paper-Trader-{version}-slim.txt"
            if note.is_file():
                zout.write(note, "paper-trader/" + note.name)
            if not slim:
                copied = _copy_runtime_from_zip(zout, donor) if donor else 0
                if copied < 1:
                    raise RuntimeError(
                        "Full zip needs paper-trader/runtime/ from the previous Paper-Trader.zip "
                        "(Windows python.exe bundle). Donor zip missing or empty."
                    )
        tmp.replace(zip_path)
        print(zip_path.name, zip_path.stat().st_size)

    try:
        write_pack(full_zip, slim=False)
        write_pack(slim_zip, slim=True)
    finally:
        if donor_tmp is not None and donor_tmp.is_file():
            donor_tmp.unlink()


def verify(version: str) -> None:
    tag = cache_tag(version)
    checks = [
        (ROOT / "VERSION", version),
        (ROOT / "paper_trader" / "__init__.py", f'__version__ = "{version}"'),
        (ROOT / "web" / "app.js", f'const VERSION = "{version}"'),
        (ROOT / "web" / "index.html", f'content="{version}"'),
        (ROOT / "web" / "index.html", f"?v={tag}"),
        (ROOT / "iphone" / "index.html", f'content="{version}"'),
        (ROOT / "iphone" / "index.html", f'const VERSION = "{version}"'),
        (ROOT / "paper_trader" / "install.py", f'KEEP_VERSION = "{version}"'),
    ]
    for path, needle in checks:
        text = path.read_text(encoding="utf-8")
        if needle not in text:
            raise RuntimeError(f"Missing {needle!r} in {path}")
    with zipfile.ZipFile(REPO / "Paper-Trader.zip") as zin:
        ver = zin.read("paper-trader/VERSION").decode().strip()
        html = zin.read("paper-trader/web/index.html").decode()
        phone = zin.read("paper-trader/iphone/index.html").decode()
        init = zin.read("paper-trader/paper_trader/__init__.py").decode()
        schwab_env = zin.read("paper-trader/paper_trader/schwab_env.py").decode()
        names = {name.replace("\\", "/") for name in zin.namelist()}
        if "paper-trader/web/fibs.js" not in names:
            raise RuntimeError("zip missing paper-trader/web/fibs.js")
        if "paper-trader/web/volume_spike_engine.js" not in names:
            raise RuntimeError("zip missing paper-trader/web/volume_spike_engine.js")
        if "paper-trader/web/volume_spike_ui.js" not in names:
            raise RuntimeError("zip missing paper-trader/web/volume_spike_ui.js")
        if "paper-trader/web/range_print_engine.js" not in names:
            raise RuntimeError("zip missing paper-trader/web/range_print_engine.js")
        if "paper-trader/web/range_print_ui.js" not in names:
            raise RuntimeError("zip missing paper-trader/web/range_print_ui.js")
        if "paper-trader/launch.py" not in names:
            raise RuntimeError("zip missing launch.py")
        if "paper-trader/runtime/python.exe" not in names:
            raise RuntimeError("zip missing runtime/python.exe")
        fibs = zin.read("paper-trader/web/fibs.js").decode("utf-8", errors="ignore")
        # Byte-match every live module/page so the zip can never ship a stale patch again.
        required_dirs = ("paper_trader", "backend", "web", "iphone", "tools")
        stale: list[str] = []
        missing: list[str] = []
        for folder in required_dirs:
            for path in (ROOT / folder).rglob("*"):
                if not path.is_file():
                    continue
                rel = path.relative_to(ROOT)
                if _zip_skip_path(rel):
                    continue
                arc = "paper-trader/" + rel.as_posix()
                if arc not in names:
                    missing.append(arc)
                    continue
                if zin.read(arc) != path.read_bytes():
                    stale.append(arc)
        for rel_name in (
            "launch.py",
            "VERSION",
            "FORCE-UPGRADE.bat",
            "Start-Paper-Trader.bat",
            "Connect-Schwab.bat",
            "Schwab-Status.bat",
            ".env.example",
            "SCHWAB-KEYS.txt",
        ):
            path = ROOT / rel_name
            if not path.is_file():
                continue
            arc = "paper-trader/" + rel_name
            if arc not in names:
                missing.append(arc)
            elif zin.read(arc) != path.read_bytes():
                stale.append(arc)
        if missing:
            raise RuntimeError("zip missing live files: " + ", ".join(missing[:12]))
        if stale:
            raise RuntimeError("zip stale vs disk: " + ", ".join(stale[:12]))
    if ver != version:
        raise RuntimeError(f"zip VERSION {ver} != {version}")
    if f'__version__ = "{version}"' not in init:
        raise RuntimeError("zip __init__ version mismatch")
    if f'content="{version}"' not in html or f'content="{version}"' not in phone:
        raise RuntimeError("zip html/phone seal mismatch")
    if 'data-dock="fibs"' not in html or "fibs.js" not in html:
        raise RuntimeError("zip index.html missing Fibs Lab wiring")
    if "PaperFibs" not in fibs:
        raise RuntimeError("zip fibs.js missing PaperFibs export")
    if "def merge_modal_credentials" not in schwab_env:
        raise RuntimeError("zip schwab_env.py missing merge_modal_credentials")
    print("verify ok", version)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", nargs="?", help="Exact version to stamp")
    parser.add_argument("--bump", action="store_true", help="Bump patch on current VERSION first")
    parser.add_argument("--no-zip", action="store_true", help="Stamp + phone only")
    args = parser.parse_args(argv)

    current = (ROOT / "VERSION").read_text(encoding="utf-8").strip() if (ROOT / "VERSION").is_file() else "1.10.0"
    if args.version:
        version = args.version.strip()
    elif args.bump:
        version = bump_patch(current)
    else:
        version = current

    if args.bump and args.version:
        raise SystemExit("Use either --bump or an exact version, not both")

    print("stamping", version, "(was", current + ")")
    stamp(version)
    # Ensure import path for build_phone
    sys.path.insert(0, str(ROOT))
    build_phone()
    if not args.no_zip:
        build_zips(version)
    verify(version)
    print("computer:", REPO / "Paper-Trader.zip")
    print("slim:", ROOT / f"Paper-Trader-{version}-slim.zip")
    print("iphone:", ROOT / "iphone" / "index.html")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
