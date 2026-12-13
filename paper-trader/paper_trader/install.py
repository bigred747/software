"""Keep one Paper Trader folder: the newest copy in Documents."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from paper_trader import __version__
from paper_trader.guard import assert_safe_install, path_looks_foreign
from paper_trader.proclock import stop_holder as stop_monthly_lock

LAUNCHER = "Start-Paper-Trader.bat"
PACKAGE = Path("paper_trader") / "__init__.py"
SKIP_DIRS = {"__pycache__", "tests", ".git"}
SKIP_FILES = {
    ".env",
    "schwab_tokens.json",
    "paper_state.json",
    "learn_state.json",
    "learn_watch.json",
    "breaker.json",
    "paper_book.json",
    "desk.pid",
    "event_log.jsonl",
    "fills_archive.jsonl",
    "day_buys.json",
    "scan_state.json",
    "desk_prefs.json",
    "carried_over.json",
}
# Folders that hold the trader's own data; an upgrade in place must leave them alone.
KEEP_DIRS = {"models", "quote_history"}


def version_key(text: str) -> tuple[int, ...]:
    parts: list[int] = []
    for piece in text.strip().split("."):
        digits = ""
        for char in piece:
            if char.isdigit():
                digits += char
            else:
                break
        parts.append(int(digits or "0"))
    return tuple(parts or (0,))


def canonical_folder(home: Path) -> Path:
    return home / "Documents" / "Paper Trader"


def search_roots(home: Path) -> list[Path]:
    """Places we look for Paper Trader copies (and leftover Bot scores)."""
    roots = [
        home / "Documents",
        home / "Desktop",
        home / "Downloads",
        home / "OneDrive" / "Documents",
        home / "OneDrive" / "Desktop",
        home / "OneDrive" / "Downloads",
    ]
    one_drive = os.environ.get("OneDrive")
    if one_drive:
        roots.extend(
            [
                Path(one_drive) / "Documents",
                Path(one_drive) / "Desktop",
                Path(one_drive) / "Downloads",
            ]
        )
    found: list[Path] = []
    seen: set[Path] = set()
    for folder in roots:
        try:
            if not folder.is_dir():
                continue
            resolved = folder.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        found.append(folder)
    return found


def is_install(folder: Path) -> bool:
    """A real desk copy: launcher + package + VERSION. Half-deleted extracts do not count."""
    if path_looks_foreign(folder):
        return False
    name = folder.name.lower()
    if name in {"__macosx", "runtime", "node_modules", "tests", ".git"}:
        return False
    if not (folder / LAUNCHER).is_file():
        return False
    if not (folder / PACKAGE).is_file():
        return False
    # VERSION marks a finished install. Incomplete unzip leftovers inflate the old count.
    if not (folder / "VERSION").is_file():
        return False
    return True


def find_installs(home: Path) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()

    def _add(folder: Path) -> None:
        if not is_install(folder):
            return
        try:
            resolved = folder.resolve()
        except OSError:
            return
        if resolved in seen:
            return
        seen.add(resolved)
        found.append(resolved)

    for root in search_roots(home):
        for folder in _nearby_dirs(root):
            _add(folder)
        # Extra hunt: setup / extract trees Windows leaves under Documents + Downloads.
        try:
            children = list(root.iterdir())
        except OSError:
            continue
        for child in children:
            if not child.is_dir():
                continue
            name = child.name.lower()
            if not (
                name.startswith("papertrader-setup")
                or name.startswith("paper-trader")
                or name.startswith("paper trader")
            ):
                continue
            _add(child)
            try:
                for nested in child.iterdir():
                    if nested.is_dir():
                        _add(nested)
            except OSError:
                continue
    return found


def desk_folders(home: Path) -> list[Path]:
    documents = home / "Documents"
    return [
        documents / "paper-trader",
        documents / "Paper Trader",
        documents / "PaperTrader-setup" / "paper-trader",
    ]


def install_newest(source: Path, home: Path, *, force: bool = False) -> tuple[Path, str]:
    source = source.resolve()
    dest = canonical_folder(home).resolve()
    assert_safe_install(source, dest)
    if not is_install(source):
        raise ValueError("This folder is not a Paper Trader install")
    from paper_trader.learn import ask_learners_to_close

    ask_learners_to_close(home, source)
    dest_version = _installed_version(dest)
    source_version = version_key(__version__)
    try:
        # Force upgrade always replaces Documents\Paper Trader from this pack.
        if not force and source != dest and dest_version > source_version and is_install(dest):
            _resume_learner(dest)
            return dest, "remove-source"
        if source == dest and not force:
            # Running Allow from the already-installed folder cannot pull newer files.
            dest.mkdir(parents=True, exist_ok=True)
            (dest / "VERSION").write_text(__version__ + "\n", encoding="utf-8")
            from paper_trader.schwab_env import ensure_env_file

            ensure_env_file(dest)
            _resume_learner(dest)
            return dest, "keep-source"
        if source != dest:
            _replace_install(source, dest)
        elif force:
            # Same path + force: still refresh VERSION / env markers.
            pass
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "VERSION").write_text(__version__ + "\n", encoding="utf-8")
        from paper_trader.schwab_env import ensure_env_file

        ensure_env_file(dest)
    except OSError as exc:
        raise ValueError("Could not replace the older copy. Opening the new copy instead.") from exc
    _resume_learner(dest)
    if source == dest:
        return dest, "keep-source"
    return dest, "remove-source"


def _has_runtime(folder: Path) -> bool:
    return (folder / "runtime" / "python.exe").is_file()


def _restore_runtime(dest: Path, *fallbacks: Path | None) -> None:
    """Slim packs omit runtime. Keep the working python.exe from the old desk when upgrading."""
    if _has_runtime(dest):
        return
    for folder in fallbacks:
        if not folder:
            continue
        try:
            if not _has_runtime(folder):
                continue
            src = folder / "runtime"
            target = dest / "runtime"
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(src, target)
            return
        except OSError:
            continue


def force_upgrade(source: Path, home: Path) -> Path:
    """Replace Documents\\Paper Trader by moving the old folder aside, then copying this pack in."""
    import time

    source = source.resolve()
    dest = canonical_folder(home).resolve()
    if not is_install(source):
        raise ValueError("This folder is not a Paper Trader install")
    if source == dest:
        raise ValueError(
            "Run FORCE-UPGRADE.bat from the NEW extracted zip folder, not from Documents\\Paper Trader. "
            "Right-click Paper-Trader.zip → Extract All → open that folder → FORCE-UPGRADE.bat"
        )
    # Source pack itself must already be the new seal.
    src_ver = read_install_version(source) or ""
    if src_ver and src_ver != __version__:
        raise ValueError(
            f"This extracted folder is seal {src_ver}, but the package code is {__version__}. "
            "Extract a fresh Paper-Trader.zip and run FORCE-UPGRADE.bat from that new folder."
        )
    app_src = (source / "web" / "app.js").read_text(encoding="utf-8", errors="ignore")
    if f'const VERSION = "{__version__}"' not in app_src:
        raise ValueError(
            f"This extracted folder's web/app.js is not {__version__}. "
            "You opened an old extract. Delete old Paper-Trader (1).zip extracts, download again, Extract All, retry."
        )
    assert_safe_install(source, dest)
    from paper_trader.learn import ask_learners_to_close, end_learner_pid, stop_learner

    # Politely ask, then force-end Bot score processes so Documents can be renamed.
    ask_learners_to_close(home, source, killer=end_learner_pid)
    if dest.exists():
        try:
            stop_learner(dest / "learn_state.json", killer=end_learner_pid)
        except OSError:
            pass

    saved: dict[str, bytes] = {}
    old_seal = read_install_version(dest) if dest.exists() else ""
    aside: Path | None = None
    if dest.exists():
        for name in SKIP_FILES:
            path = dest / name
            if path.is_file():
                try:
                    saved[name] = path.read_bytes()
                except OSError:
                    continue
        aside = dest.parent / f"Paper Trader-OLD-{old_seal or 'unknown'}-{int(time.time())}"
        renamed = False
        last_exc: OSError | None = None
        for _attempt in range(6):
            try:
                dest.rename(aside)
                renamed = True
                break
            except OSError as exc:
                last_exc = exc
                time.sleep(0.75)
                try:
                    stop_learner(dest / "learn_state.json", killer=end_learner_pid)
                except OSError:
                    pass
        if not renamed:
            # Files locked by a running desk — fall back to in-place replace.
            runtime_tmp: Path | None = None
            try:
                if _has_runtime(dest):
                    runtime_tmp = dest.parent / f"PaperTrader-runtime-keep-{int(time.time())}"
                    if runtime_tmp.exists():
                        shutil.rmtree(runtime_tmp)
                    shutil.copytree(dest / "runtime", runtime_tmp)
                _replace_install(source, dest)
                _restore_runtime(dest, runtime_tmp, source)
            except OSError as inner:
                raise ValueError(
                    "Could not move or replace Documents\\Paper Trader. "
                    "Close EVERY Paper Trader window, Edge desk tab, and black cmd window, then run FORCE-UPGRADE again. "
                    f"({last_exc}; {inner})"
                ) from inner
            finally:
                if runtime_tmp and runtime_tmp.exists():
                    try:
                        shutil.rmtree(runtime_tmp)
                    except OSError:
                        pass
        else:
            try:
                shutil.copytree(
                    source,
                    dest,
                    ignore=shutil.ignore_patterns(*SKIP_DIRS, "*.pyc", *SKIP_FILES),
                )
            except OSError as exc:
                # Roll the old desk back if the fresh copy failed.
                try:
                    if dest.exists():
                        shutil.rmtree(dest)
                    aside.rename(dest)
                except OSError:
                    pass
                raise ValueError(
                    "Could not copy the new pack into Documents\\Paper Trader. "
                    f"Close Paper Trader windows and retry. ({exc})"
                ) from exc
            _restore_runtime(dest, aside, source)
    else:
        shutil.copytree(
            source,
            dest,
            ignore=shutil.ignore_patterns(*SKIP_DIRS, "*.pyc", *SKIP_FILES),
        )
        _restore_runtime(dest, source)

    dest.mkdir(parents=True, exist_ok=True)
    for name, payload in saved.items():
        try:
            (dest / name).write_bytes(payload)
        except OSError:
            continue
    if aside is not None and aside.is_dir():
        for name in KEEP_DIRS:
            old_dir = aside / name
            if old_dir.is_dir() and not (dest / name).exists():
                try:
                    shutil.copytree(old_dir, dest / name)
                except OSError:
                    continue
    (dest / "VERSION").write_text(__version__ + "\n", encoding="utf-8")
    (dest / "SEAL.txt").write_text(
        f"Paper Trader {__version__}\nInstalled to: {dest}\nIf the desk seal still shows an older number, you opened an old window.\n",
        encoding="utf-8",
    )
    from paper_trader.schwab_env import ensure_env_file

    ensure_env_file(dest)
    app_js = (dest / "web" / "app.js").read_text(encoding="utf-8", errors="ignore")
    if f'const VERSION = "{__version__}"' not in app_js:
        raise ValueError(f"Upgrade wrote VERSION {__version__} but web/app.js did not update. Close Paper Trader and retry.")
    html = (dest / "web" / "index.html").read_text(encoding="utf-8", errors="ignore")
    if f'content="{__version__}"' not in html:
        raise ValueError(f"Upgrade wrote VERSION {__version__} but web/index.html did not update. Close Paper Trader and retry.")
    init = (dest / "paper_trader" / "__init__.py").read_text(encoding="utf-8", errors="ignore")
    if f'__version__ = "{__version__}"' not in init:
        raise ValueError(f"Upgrade wrote VERSION {__version__} but paper_trader/__init__.py did not update. Retry FORCE-UPGRADE.")
    # Do not erase older Paper Trader folders. Erase-Other-Paper-Traders.bat is opt-in only.
    _resume_learner(dest)
    write_desktop_opener(dest, home)
    return dest


def desk_seal_report(home: Path | None = None) -> str:
    """Plain-text report of what Documents\\Paper Trader actually contains."""
    home = Path(home or Path.home())
    dest = canonical_folder(home)
    lines = [
        f"Expected package seal: {__version__}",
        f"Desk folder: {dest}",
        f"Folder exists: {dest.is_dir()}",
    ]
    if not dest.is_dir():
        lines.append("RESULT: Documents\\Paper Trader is missing. Run FORCE-UPGRADE.bat from a fresh extract.")
        return "\n".join(lines)
    ver = read_install_version(dest)
    lines.append(f"VERSION file: {ver or '(missing)'}")
    app = dest / "web" / "app.js"
    html = dest / "web" / "index.html"
    init = dest / "paper_trader" / "__init__.py"
    for label, path, needle in (
        ("web/app.js", app, 'const VERSION = "'),
        ("web/index.html", html, 'content="'),
        ("paper_trader/__init__.py", init, '__version__ = "'),
    ):
        if not path.is_file():
            lines.append(f"{label}: MISSING")
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        found = ""
        start = text.find(needle)
        if start >= 0:
            chunk = text[start + len(needle) : start + len(needle) + 16]
            found = chunk.split('"', 1)[0]
        lines.append(f"{label}: {found or '(no version string)'}")
    ok = ver == __version__ and all(
        f"{__version__}" in (dest / rel).read_text(encoding="utf-8", errors="ignore")
        for rel in ("web/app.js", "web/index.html", "paper_trader/__init__.py")
        if (dest / rel).is_file()
    )
    lines.append("RESULT: " + ("OK — desk is " + __version__ if ok else "STUCK — still not " + __version__ + ". Close all desk windows and run FORCE-UPGRADE.bat again from a NEW extract."))
    return "\n".join(lines)


def _resume_learner(dest: Path) -> None:
    """Windows sign-in starts the score again. Other systems leave that to the desk window."""
    if os.name != "nt":
        return
    from paper_trader.learn import ensure_learner

    try:
        ensure_learner(dest, dest / "learn_state.json")
    except OSError:
        return


def desktop_folders(home: Path) -> list[Path]:
    """Desktop folders to receive Paper Trader.bat. Creates the user Desktop if missing."""
    names = [home / "Desktop", home / "OneDrive" / "Desktop"]
    one_drive = os.environ.get("OneDrive")
    if one_drive:
        names.append(Path(one_drive) / "Desktop")
    # Create the normal Desktop so the shortcut always has a place to land.
    try:
        (home / "Desktop").mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    found: list[Path] = []
    seen: set[Path] = set()
    for folder in names:
        try:
            if not folder.is_dir():
                continue
            resolved = folder.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        found.append(folder)
    return found


def write_desktop_opener(install: Path, home: Path, *, name: str | None = None) -> list[Path]:
    """Write loud desktop Start + Stop controls for THIS folder only.

    Main desk: Desktop\\!!! PAPER TRADER\\ folder + !!! START/STOP bats on the Desktop
    (sort to the top). Fibs Lab uses its own names and never overwrites the main desk.
    """
    install = install.resolve()
    lab = is_fibs_lab(install)
    start_bat = install / ("Start-Fibs-Lab.bat" if lab else "Start-Paper-Trader.bat")
    if not start_bat.is_file():
        start_bat = install / "Start-Paper-Trader.bat"
    if not start_bat.is_file():
        start_bat = install / "2 Open Paper Trader.bat"
    stop_bat = install / ("Stop-Fibs-Lab.bat" if lab else "Stop-Paper-Trader.bat")
    if not stop_bat.is_file():
        stop_bat = install / "Stop-Paper-Trader.bat"
    if not start_bat.is_file():
        return []
    title = "Paper Trader Fibs Lab" if lab else "Paper Trader"
    link_name = name or opener_name_for(install)
    if lab and link_name == OPENER_NAME:
        link_name = LAB_OPENER_NAME
    if (not lab) and link_name == LAB_OPENER_NAME:
        link_name = OPENER_NAME
    stop_name = stopper_name_for(install)
    control_folder = LAB_CONTROL_FOLDER if lab else CONTROL_FOLDER
    # Blink the console a couple times so the click is obvious, then run.
    start_script = (
        "@echo off\r\n"
        f'cd /d "{install}"\r\n'
        f"title START {title}\r\n"
        "echo.\r\n"
        f"echo  STARTING {title}\r\n"
        "echo.\r\n"
        "for %%I in (1 2 3) do (\r\n"
        "  color 0A\r\n"
        "  ping -n 1 127.0.0.1 >nul\r\n"
        "  color 2F\r\n"
        "  ping -n 1 127.0.0.1 >nul\r\n"
        ")\r\n"
        "color 0A\r\n"
        f'call "{start_bat.name}"\r\n'
    )
    stop_script = (
        "@echo off\r\n"
        f'cd /d "{install}"\r\n'
        f"title STOP {title}\r\n"
        "echo.\r\n"
        f"echo  STOPPING {title}\r\n"
        "echo.\r\n"
        "for %%I in (1 2 3) do (\r\n"
        "  color 0C\r\n"
        "  ping -n 1 127.0.0.1 >nul\r\n"
        "  color 4F\r\n"
        "  ping -n 1 127.0.0.1 >nul\r\n"
        ")\r\n"
        "color 0C\r\n"
        f'call "{stop_bat.name}"\r\n'
    )
    erase_bat = install / "Erase-Other-Paper-Traders.bat"
    erase_script = (
        "@echo off\r\n"
        f'cd /d "{install}"\r\n'
        "title ERASE OLD PAPER TRADER BOTS\r\n"
        "color 0E\r\n"
        "echo.\r\n"
        "echo  ERASE OLD BOTS — keeps only the 2 most recent\r\n"
        "echo  Deletes PaperTrader-setup-* and older extracts\r\n"
        "echo  First rescues every paper_book.json ticket fill to Desktop\r\n"
        "echo.\r\n"
        f'call "{erase_bat.name}"\r\n'
    )
    collect_bat = install / "Collect-All-Ticket-Fills.bat"
    collect_script = (
        "@echo off\r\n"
        f'cd /d "{install}"\r\n'
        "title COLLECT ALL PAPER TICKET FILLS\r\n"
        "color 0B\r\n"
        "echo.\r\n"
        "echo  COLLECT ticket buys/sells from EVERY bot folder\r\n"
        "echo  Writes Desktop\\PT-ticket-rescue\\\r\n"
        "echo  Paper only. Live locked.\r\n"
        "echo.\r\n"
        f'call "{collect_bat.name}"\r\n'
    )
    collect_erase_bat = install / "Collect-Then-Erase.bat"
    collect_erase_script = (
        "@echo off\r\n"
        f'cd /d "{install}"\r\n'
        "title COLLECT THEN ERASE OLD BOTS\r\n"
        "color 0B\r\n"
        "echo.\r\n"
        "echo  COLLECT every ticket book, then ERASE older bots\r\n"
        "echo  Keeps 2 newest · rescue on Desktop\\PT-ticket-rescue\\\r\n"
        "echo.\r\n"
        f'call "{collect_erase_bat.name}"\r\n'
    )
    readme = (
        "PAPER TRADER — LOOK HERE\r\n"
        "========================\r\n"
        "\r\n"
        "1) Double-click:  !!! START Paper Trader.bat\r\n"
        "2) To shut down:  !!! STOP Paper Trader.bat\r\n"
        "3) Clean house: !!! COLLECT THEN ERASE.bat  (type YES)\r\n"
        "   — saves all ticket fills, then erases older bots\r\n"
        "4) Collect only: !!! COLLECT ALL TICKET FILLS.bat\r\n"
        "5) Erase only: !!! ERASE OLD BOTS.bat\r\n"
        "\r\n"
        "The window BLINKS green (start) or red (stop) a couple times so you know it took.\r\n"
        "These icons also sit on your Desktop (names start with !!! so they float to the top).\r\n"
        "Leave the black window open while trading paper.\r\n"
        "Live stays locked. Paper only.\r\n"
    )
    if lab:
        readme = (
            "PAPER TRADER FIBS LAB — LOOK HERE\r\n"
            "=================================\r\n"
            "\r\n"
            f"1) Double-click:  {LAB_OPENER_NAME}\r\n"
            f"2) To shut down:  {LAB_STOPPER_NAME}\r\n"
            "\r\n"
            "The window blinks a couple times when you click Start or Stop.\r\n"
            "Main Paper Trader desk is separate.\r\n"
            "Live stays locked. Paper only.\r\n"
        )
    blink_html = (
        "<!DOCTYPE html><html><head><meta charset=\"utf-8\">"
        "<title>PAPER TRADER — LOOK HERE</title>"
        "<style>"
        "html,body{margin:0;height:100%;font-family:Segoe UI,Arial,sans-serif;}"
        "body{display:flex;align-items:center;justify-content:center;"
        "background:#06140a;color:#b8ffb0;text-align:center;}"
        ".box{padding:2rem 2.5rem;border:4px solid #39ff14;border-radius:12px;"
        "animation:blink 0.55s ease-in-out 6;}"
        "@keyframes blink{0%,100%{background:#06140a;border-color:#39ff14;transform:scale(1)}"
        "50%{background:#1fff55;border-color:#fff;color:#003300;transform:scale(1.04)}}"
        "h1{font-size:2.4rem;margin:0 0 0.6rem;letter-spacing:0.04em}"
        "p{font-size:1.25rem;margin:0.35rem 0;max-width:28rem}"
        "code{background:#0b2212;padding:0.15rem 0.4rem;border-radius:4px}"
        "</style></head><body><div class=\"box\">"
        "<h1>PAPER TRADER</h1>"
        "<p><b>Double-click</b> on your Desktop:</p>"
        f"<p><code>{link_name if not lab else LAB_OPENER_NAME}</code></p>"
        f"<p>Stop with <code>{stop_name if not lab else LAB_STOPPER_NAME}</code></p>"
        "<p>This page blinks a couple times so you can find the controls.</p>"
        "</div>"
        "<script>setTimeout(function(){}, 4000);</script>"
        "</body></html>\r\n"
    )
    written: list[Path] = []
    for folder in desktop_folders(home):
        # Drop quiet old names so the loud ones are what you see.
        for old in LEGACY_DESKTOP_NAMES:
            if lab and "Fibs" not in old:
                continue  # Lab never deletes main-desk shortcuts.
            if (not lab) and "Fibs" in old:
                continue
            old_path = folder / old
            try:
                if old_path.is_file():
                    text = old_path.read_text(encoding="utf-8", errors="ignore")
                    if any(
                        marker in text
                        for marker in (
                            "Start-Paper-Trader.bat",
                            "2 Open Paper Trader.bat",
                            "Stop-Paper-Trader.bat",
                            "Stop-Fibs-Lab.bat",
                            "Start-Fibs-Lab.bat",
                        )
                    ):
                        old_path.unlink()
            except OSError:
                pass

        start_path = folder / link_name
        try:
            start_path.write_bytes(start_script.encode("utf-8"))
        except OSError:
            continue
        written.append(start_path)
        if stop_bat.is_file():
            stop_path = folder / stop_name
            try:
                stop_path.write_bytes(stop_script.encode("utf-8"))
                written.append(stop_path)
            except OSError:
                pass
        if (not lab) and erase_bat.is_file():
            erase_path = folder / ERASE_NAME
            try:
                erase_path.write_bytes(erase_script.encode("utf-8"))
                written.append(erase_path)
            except OSError:
                pass
        if (not lab) and collect_bat.is_file():
            collect_path = folder / COLLECT_NAME
            try:
                collect_path.write_bytes(collect_script.encode("utf-8"))
                written.append(collect_path)
            except OSError:
                pass
        if (not lab) and collect_erase_bat.is_file():
            collect_erase_path = folder / COLLECT_ERASE_NAME
            try:
                collect_erase_path.write_bytes(collect_erase_script.encode("utf-8"))
                written.append(collect_erase_path)
            except OSError:
                pass

        # Loud control folder on the Desktop (easy to spot).
        try:
            box = folder / control_folder
            box.mkdir(parents=True, exist_ok=True)
            (box / link_name).write_bytes(start_script.encode("utf-8"))
            written.append(box / link_name)
            if stop_bat.is_file():
                (box / stop_name).write_bytes(stop_script.encode("utf-8"))
                written.append(box / stop_name)
            if (not lab) and erase_bat.is_file():
                (box / ERASE_NAME).write_bytes(erase_script.encode("utf-8"))
                written.append(box / ERASE_NAME)
            if (not lab) and collect_bat.is_file():
                (box / COLLECT_NAME).write_bytes(collect_script.encode("utf-8"))
                written.append(box / COLLECT_NAME)
            if (not lab) and collect_erase_bat.is_file():
                (box / COLLECT_ERASE_NAME).write_bytes(collect_erase_script.encode("utf-8"))
                written.append(box / COLLECT_ERASE_NAME)
            guide = box / ("READ ME - CLICK START.txt" if not lab else "READ ME - FIBS LAB.txt")
            guide.write_bytes(readme.encode("utf-8"))
            written.append(guide)
            beacon = box / ("!!! BLINKS - LOOK HERE.html" if not lab else "!!! BLINKS - FIBS LAB.html")
            beacon.write_bytes(blink_html.encode("utf-8"))
            written.append(beacon)
            # Also drop a blinking beacon on the Desktop root (easy to spot).
            root_beacon = folder / (
                "!!! BLINKS - PAPER TRADER.html" if not lab else "!!! BLINKS - FIBS LAB.html"
            )
            root_beacon.write_bytes(blink_html.encode("utf-8"))
            written.append(root_beacon)
        except OSError:
            pass
    return written

def rescue_from_temp_zip(source: Path, home: Path | None = None) -> Path:
    """Copy a Windows Temp zip extract into Documents and write the desktop shortcut.

    This is the only install path allowed to read from a Temp\\.zip. folder.
    Older Paper Trader folders are left alone. Destination is Documents\\Paper Trader
    when possible; otherwise a unique Documents\\PaperTrader-setup-* copy.
    """
    import time

    from paper_trader.guard import is_temp_zip_extract

    home = Path(home or Path.home())
    source = source.resolve()
    if not (source / LAUNCHER).is_file() or not (source / PACKAGE).is_file():
        raise ValueError(
            "This zip Temp folder is incomplete (Start-Paper-Trader.bat / package missing)."
        )
    if path_looks_foreign(source):
        raise ValueError("Will not rescue from a foreign-bot path.")
    documents = home / "Documents"
    documents.mkdir(parents=True, exist_ok=True)
    # Fibs Lab always lands in its own folder — never Documents\\Paper Trader.
    if is_fibs_lab(source):
        dest = lab_folder(home)
        targets: list[Path] = [dest]
    else:
        dest = canonical_folder(home)
        # Prefer Documents\\Paper Trader; if locked, land in a unique setup folder.
        targets: list[Path] = [dest]
    if is_temp_zip_extract(source) or source != dest:
        targets.append(documents / f"PaperTrader-setup-{int(time.time())}" / "paper-trader")

    last_error: Exception | None = None
    landed: Path | None = None
    for target in targets:
        try:
            if path_looks_foreign(target):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists() and target.resolve() != source:
                saved: dict[str, bytes] = {}
                for name in SKIP_FILES:
                    path = target / name
                    if path.is_file():
                        try:
                            saved[name] = path.read_bytes()
                        except OSError:
                            pass
                _replace_install(source, target)
                for name, payload in saved.items():
                    try:
                        (target / name).write_bytes(payload)
                    except OSError:
                        pass
            elif not target.exists():
                shutil.copytree(
                    source,
                    target,
                    ignore=shutil.ignore_patterns(*SKIP_DIRS, "*.pyc", *SKIP_FILES),
                )
            (target / "VERSION").write_text(__version__ + "\n", encoding="utf-8")
            from paper_trader.schwab_env import ensure_env_file

            ensure_env_file(target)
            landed = target
            break
        except (OSError, ValueError) as exc:
            last_error = exc
            continue
    if landed is None:
        raise ValueError(
            "Could not copy out of the zip Temp folder. "
            f"Close Paper Trader windows and retry. ({last_error})"
        )
    written = write_desktop_opener(landed, home)
    if not written:
        # Last chance: force-create user Desktop and write again.
        try:
            (home / "Desktop").mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        written = write_desktop_opener(landed, home)
    return landed


def other_copies(home: Path, running: Path) -> list[Path]:
    """Other Paper Trader folders on this computer. This only lists them and never deletes anything."""
    running = running.resolve()
    found = [folder for folder in find_installs(home) if folder != running]
    return found


def _copy_label(folder: Path) -> str:
    version = "—"
    version_file = folder / "VERSION"
    if version_file.is_file():
        try:
            version = version_file.read_text(encoding="utf-8").strip() or "—"
        except OSError:
            version = "—"
    try:
        home = Path.home().resolve()
        shown = str(folder.resolve().relative_to(home))
    except (OSError, ValueError):
        shown = folder.name
    return f"{shown} ({version})"


def _install_recency_key(folder: Path) -> tuple:
    """Higher = more recent bot (VERSION first, then folder mtime)."""
    try:
        mtime = folder.stat().st_mtime
    except OSError:
        mtime = 0.0
    # Prefer Fibs Lab over a random same-version extract when picking the 2nd keep.
    lab_bonus = 1 if is_fibs_lab(folder) else 0
    return (_installed_version(folder), lab_bonus, mtime)


def pick_recent_installs(home: Path, keep: Path | None = None, *, limit: int = 2) -> list[Path]:
    """Keep the N most recent Paper Trader bots (by VERSION, then mtime)."""
    home = Path(home)
    preferred = (keep or canonical_folder(home)).resolve()
    installs: list[Path] = []
    seen: set[Path] = set()
    for folder in find_installs(home):
        try:
            resolved = folder.resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        installs.append(resolved)
    if not installs:
        return []
    ranked = sorted(installs, key=_install_recency_key, reverse=True)
    chosen: list[Path] = []
    # Always keep the folder erase/upgrade is running from when it is a real install,
    # then fill remaining slots with the newest other bots.
    if preferred in seen:
        chosen.append(preferred)
    for folder in ranked:
        if folder in chosen:
            continue
        chosen.append(folder)
        if len(chosen) >= limit:
            break
    return chosen[:limit]


def allowed_installs(home: Path, keep: Path | None = None) -> list[Path]:
    """The two most recent desks that may remain."""
    return pick_recent_installs(home, keep=keep, limit=2)


def single_copy_status(home: Path) -> dict[str, str | bool]:
    """Target: at most two most-recent installs. Extras need Erase-Other."""
    copies = sorted(find_installs(home), key=_install_recency_key, reverse=True)
    allowed = {path.resolve() for path in allowed_installs(home)}
    if not copies:
        return {"name": "Install", "ok": True, "detail": "No installs yet · keep the 2 most recent bots"}
    extras = [path for path in copies if path.resolve() not in allowed]
    if not extras and len(copies) <= 2:
        labels = " · ".join(_copy_label(path) for path in copies)
        return {
            "name": "Install",
            "ok": True,
            "detail": f"{len(copies)} of 2 kept · {labels}. Erase-Other removes older bots only.",
        }
    shown = ", ".join(_copy_label(path) for path in extras[:4])
    more = f" +{len(extras) - 4} more" if len(extras) > 4 else ""
    detail = (
        f"{len(copies)} bots · keep the 2 most recent · erase older {shown}{more}. "
        "Run Erase-Other-Paper-Traders.bat (type YES)."
    )
    return {"name": "Install", "ok": False, "detail": detail}


def _installed_version(folder: Path) -> tuple[int, ...]:
    version_file = folder / "VERSION"
    if not version_file.is_file():
        return (0,)
    return version_key(version_file.read_text(encoding="utf-8"))


def _nearby_dirs(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    found = [root]
    children = _child_dirs(root)
    found.extend(children)
    for child in children:
        found.extend(_child_dirs(child))
    return found


def _child_dirs(folder: Path) -> list[Path]:
    try:
        return [path for path in folder.iterdir() if path.is_dir() and not path.name.startswith(".")]
    except OSError:
        return []


def _replace_install(source: Path, dest: Path) -> None:
    saved = {}
    if dest.exists():
        for name in SKIP_FILES:
            path = dest / name
            if path.is_file():
                saved[name] = path.read_bytes()
        for child in list(dest.iterdir()):
            if child.name in SKIP_FILES or child.name in KEEP_DIRS:
                continue
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
    else:
        dest.mkdir(parents=True)
    for path in source.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts) or path.suffix == ".pyc":
            continue
        if path.name in SKIP_FILES:
            continue
        target = dest / path.relative_to(source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    for name, payload in saved.items():
        (dest / name).write_bytes(payload)


# Loud names sort near the top of the Desktop (!!!).
OPENER_NAME = "!!! START Paper Trader.bat"
STOPPER_NAME = "!!! STOP Paper Trader.bat"
ERASE_NAME = "!!! ERASE OLD BOTS.bat"
COLLECT_NAME = "!!! COLLECT ALL TICKET FILLS.bat"
COLLECT_ERASE_NAME = "!!! COLLECT THEN ERASE.bat"
CONTROL_FOLDER = "!!! PAPER TRADER"

LAB_MARKER = "FIBS-LAB.txt"
LAB_OPENER_NAME = "!!! START Paper Trader Fibs Lab.bat"
LAB_STOPPER_NAME = "!!! STOP Paper Trader Fibs Lab.bat"
LAB_CONTROL_FOLDER = "!!! PAPER TRADER FIBS LAB"
LAB_FOLDER_NAME = "PaperTrader-Fibs-Lab"
LAB_PORT = 8787
DESK_PID_NAME = "desk.pid"

# Older quiet names — remove when writing the loud ones so only one set shows.
LEGACY_DESKTOP_NAMES = (
    "Paper Trader.bat",
    "Stop Paper Trader.bat",
    "Paper Trader Fibs Lab.bat",
    "Stop Paper Trader Fibs Lab.bat",
)


def is_fibs_lab(folder: Path | None = None) -> bool:
    """True when this pack is the side-by-side Fibs Lab (never the main desk)."""
    root = Path(folder) if folder is not None else Path(__file__).resolve().parents[1]
    return (root / LAB_MARKER).is_file()


def lab_folder(home: Path) -> Path:
    """Dedicated Documents folder for the Fibs Lab — never Documents\\Paper Trader."""
    return Path(home) / "Documents" / LAB_FOLDER_NAME / "paper-trader"


def opener_name_for(folder: Path | None = None) -> str:
    return LAB_OPENER_NAME if is_fibs_lab(folder) else OPENER_NAME


def stopper_name_for(folder: Path | None = None) -> str:
    return LAB_STOPPER_NAME if is_fibs_lab(folder) else STOPPER_NAME


def desk_port_for(folder: Path | None = None) -> int:
    return LAB_PORT if is_fibs_lab(folder) else 8765


def desktop_opener_present(home: Path) -> bool:
    for folder in desktop_folders(home):
        if (folder / OPENER_NAME).is_file():
            return True
        if (folder / CONTROL_FOLDER / OPENER_NAME).is_file():
            return True
        if (folder / "Paper Trader.bat").is_file():
            return True
    return False


def remove_desktop_opener(home: Path) -> list[Path]:
    """Remove only Start/Stop desktop bats this program wrote. Other files stay."""
    removed: list[Path] = []
    markers = (
        "Start-Paper-Trader.bat",
        "2 Open Paper Trader.bat",
        "Stop-Paper-Trader.bat",
        "Stop-Fibs-Lab.bat",
        "Start-Fibs-Lab.bat",
    )
    names = (
        OPENER_NAME,
        STOPPER_NAME,
        LAB_OPENER_NAME,
        LAB_STOPPER_NAME,
        *LEGACY_DESKTOP_NAMES,
    )
    for folder in desktop_folders(home):
        targets = [folder / name for name in names]
        for control in (folder / CONTROL_FOLDER, folder / LAB_CONTROL_FOLDER):
            if control.is_dir():
                targets.extend(control.glob("*.bat"))
                targets.extend(control.glob("READ ME*.txt"))
                targets.extend(control.glob("!!! BLINKS*.html"))
        targets.extend(
            [
                folder / "!!! BLINKS - PAPER TRADER.html",
                folder / "!!! BLINKS - FIBS LAB.html",
            ]
        )
        for path in targets:
            try:
                if not path.is_file():
                    continue
                if path.suffix.lower() == ".txt" and path.name.upper().startswith("READ ME"):
                    path.unlink()
                    removed.append(path)
                    continue
                if path.suffix.lower() == ".html" and "BLINKS" in path.name.upper():
                    path.unlink()
                    removed.append(path)
                    continue
                text = path.read_text(encoding="utf-8", errors="ignore")
                if any(marker in text for marker in markers):
                    path.unlink()
                    removed.append(path)
            except OSError:
                continue
        for control in (folder / CONTROL_FOLDER, folder / LAB_CONTROL_FOLDER):
            try:
                if control.is_dir() and not any(control.iterdir()):
                    control.rmdir()
            except OSError:
                pass
    return removed


def write_desk_pid(root: Path, pid: int | None = None) -> Path:
    """Record the desk server PID so Stop can end this window cleanly."""
    path = Path(root) / DESK_PID_NAME
    path.write_text(str(int(pid if pid is not None else os.getpid())) + "\n", encoding="utf-8")
    return path


def clear_desk_pid(root: Path) -> None:
    try:
        (Path(root) / DESK_PID_NAME).unlink(missing_ok=True)
    except OSError:
        return


def read_desk_pid(root: Path) -> int | None:
    path = Path(root) / DESK_PID_NAME
    if not path.is_file():
        return None
    try:
        raw = path.read_text(encoding="utf-8", errors="ignore").strip().splitlines()[0].strip()
        pid = int(raw)
    except (OSError, IndexError, ValueError):
        return None
    return pid if pid > 0 else None


def _pids_listening_on_port(port: int) -> list[int]:
    """Best-effort: Windows netstat PIDs bound to 127.0.0.1:port (or *:port)."""
    import subprocess

    pids: list[int] = []
    if os.name != "nt":
        return pids
    flags = int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        completed = subprocess.run(
            ["netstat", "-ano", "-p", "tcp"],
            capture_output=True,
            text=True,
            check=False,
            creationflags=flags,
        )
    except OSError:
        return pids
    needle = f":{int(port)}"
    for line in (completed.stdout or "").splitlines():
        upper = line.upper()
        if "LISTENING" not in upper:
            continue
        if needle not in line:
            continue
        if "127.0.0.1" not in line and "[::1]" not in line and "0.0.0.0" not in line:
            continue
        parts = line.split()
        if not parts:
            continue
        try:
            pid = int(parts[-1])
        except ValueError:
            continue
        if pid > 0 and pid != os.getpid() and pid not in pids:
            pids.append(pid)
    return pids


def stop_desk(root: Path | None = None, *, port: int | None = None) -> dict[str, object]:
    """Stop this folder's desk window + Bot score. Never touches Live / broker."""
    from paper_trader.learn import end_learner_pid, stop_learner

    root = Path(root or Path(__file__).resolve().parents[1]).resolve()
    use_port = int(port if port is not None else desk_port_for(root))
    closed: list[int] = []
    learn_pid = stop_learner(root / "learn_state.json", killer=end_learner_pid)
    if learn_pid:
        closed.append(int(learn_pid))

    desk_pid = read_desk_pid(root)
    targets = list(_pids_listening_on_port(use_port))
    if desk_pid and desk_pid not in targets:
        targets.insert(0, desk_pid)
    for pid in targets:
        if pid == os.getpid():
            continue
        end_learner_pid(pid)
        closed.append(pid)

    clear_desk_pid(root)
    # Unique PIDs, preserve order
    seen: set[int] = set()
    unique: list[int] = []
    for pid in closed:
        if pid in seen:
            continue
        seen.add(pid)
        unique.append(pid)
    return {
        "ok": True,
        "root": str(root),
        "port": use_port,
        "closed": unique,
        "paper_only": True,
    }


KEEP_VERSION = "2.0.3"


def read_install_version(folder: Path) -> str:
    version_file = folder / "VERSION"
    if not version_file.is_file():
        return ""
    try:
        return version_file.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _zip_version_label(path: Path) -> str:
    name = path.name.lower()
    # Paper-Trader-1.10.40-slim.zip or Paper-Trader-1.10.40.zip
    marker = "paper-trader-"
    if marker not in name:
        return ""
    after = name.split(marker, 1)[1]
    after = after.removesuffix(".zip")
    if after.endswith("-slim"):
        after = after[: -len("-slim")]
    return after


def _denver_stamp(epoch: object) -> str:
    """Format a fill timestamp in America/Denver for the ticket report."""
    import datetime as dt

    try:
        seconds = float(epoch)
    except (TypeError, ValueError):
        return "—"
    if seconds <= 0:
        return "—"
    try:
        from zoneinfo import ZoneInfo

        zone = ZoneInfo("America/Denver")
    except Exception:
        zone = dt.timezone(dt.timedelta(hours=-7))
    when = dt.datetime.fromtimestamp(seconds, tz=dt.timezone.utc).astimezone(zone)
    return when.strftime("%b %d, %I:%M:%S %p").lstrip("0").replace(" 0", " ")


def _ticket_like(reason: object) -> bool:
    text = str(reason or "").lower()
    return (
        "ticket" in text
        or "working order" in text
        or "manual" in text
        or text.strip() == ""
    )


def collect_ticket_fills(home: Path, *, out_dir: Path | None = None) -> dict[str, object]:
    """Scan every bot install for paper_book.json and dump ticket + working fills.

    Writes Desktop\\Paper-Trader-ticket-rescue\\ (books + report). Paper only.
    """
    import json
    import time

    home = Path(home)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    desktop = home / "Desktop"
    # Name must NOT start with paper-trader — erase would treat it as a leftover extract.
    rescue = Path(out_dir) if out_dir is not None else desktop / "PT-ticket-rescue"
    rescue.mkdir(parents=True, exist_ok=True)
    books_dir = rescue / f"books-{stamp}"
    books_dir.mkdir(parents=True, exist_ok=True)

    books: list[Path] = []
    seen_books: set[Path] = set()
    for folder in find_installs(home):
        book = folder / "paper_book.json"
        if book.is_file():
            try:
                resolved = book.resolve()
            except OSError:
                continue
            if resolved in seen_books:
                continue
            seen_books.add(resolved)
            books.append(resolved)
    for root in search_roots(home):
        try:
            found = root.rglob("paper_book.json")
        except OSError:
            continue
        for book in found:
            if not book.is_file():
                continue
            try:
                resolved = book.resolve()
            except OSError:
                continue
            if resolved in seen_books:
                continue
            seen_books.add(resolved)
            books.append(resolved)

    rows: list[dict[str, object]] = []
    working_rows: list[dict[str, object]] = []
    open_rows: list[dict[str, object]] = []
    copied: list[str] = []
    for index, book in enumerate(books, start=1):
        try:
            raw = json.loads(book.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeError):
            continue
        try:
            target = books_dir / f"{index:02d}-{book.parent.name}-paper_book.json"
            shutil.copy2(book, target)
            copied.append(str(target))
        except OSError:
            pass
        sessions = raw.get("sessions") if isinstance(raw, dict) else None
        if not isinstance(sessions, dict):
            continue
        bot = str(book.parent)
        for symbol, session in sessions.items():
            if not isinstance(session, dict):
                continue
            market = str(session.get("symbol") or symbol)
            shares = float(session.get("shares") or 0)
            if shares:
                open_rows.append(
                    {
                        "bot": bot,
                        "market": market,
                        "shares": shares,
                        "entry": session.get("entryPrice"),
                        "last": session.get("last"),
                        "opened": session.get("entryDate"),
                        "last_action": session.get("lastAction"),
                    }
                )
            for fill in session.get("fills") or []:
                if not isinstance(fill, dict):
                    continue
                reason = fill.get("reason") or ""
                if not _ticket_like(reason):
                    continue
                rows.append(
                    {
                        "bot": bot,
                        "at": fill.get("at"),
                        "denver": _denver_stamp(fill.get("at")),
                        "market": str(fill.get("symbol") or market),
                        "side": str(fill.get("side") or "").title(),
                        "shares": fill.get("qty"),
                        "price": fill.get("price"),
                        "why": (
                            str(reason)
                            if str(reason).lower().startswith("manual")
                            else f"Manual · {reason}"
                        ),
                        "result": fill.get("pnl"),
                        "kind": "ticket" if "ticket" in str(reason).lower() else "fill",
                    }
                )
            for order in session.get("working") or []:
                if not isinstance(order, dict):
                    continue
                working_rows.append(
                    {
                        "bot": bot,
                        "market": market,
                        "id": order.get("id"),
                        "side": order.get("side"),
                        "type": order.get("type") or order.get("kind"),
                        "stop": order.get("stop"),
                        "limit": order.get("limit"),
                        "tif": order.get("tif"),
                    }
                )

    rows.sort(key=lambda row: float(row.get("at") or 0), reverse=True)
    report_txt = rescue / f"ALL-TICKET-FILLS-{stamp}.txt"
    report_json = rescue / f"ALL-TICKET-FILLS-{stamp}.json"
    lines = [
        "Paper Trader — ticket buys/sells + working orders from EVERY bot on this computer",
        "Paper only. Live locked. Never broker orders.",
        f"Books scanned: {len(books)}",
        f"Ticket-like fills: {len(rows)}",
        f"Working orders: {len(working_rows)}",
        f"Open positions: {len(open_rows)}",
        "",
        "=== Every ticket / working-order fill (Denver) ===",
        "Time (Denver)\tMarket\tSide\tShares\tPrice\tWhy\tResult\tBot",
    ]
    for row in rows:
        pnl = row.get("result")
        pnl_text = "—" if pnl in (None, 0, 0.0) else str(pnl)
        lines.append(
            f"{row.get('denver')}\t{row.get('market')}\t{row.get('side')}\t"
            f"{row.get('shares')}\t{row.get('price')}\t{row.get('why')}\t{pnl_text}\t{row.get('bot')}"
        )
    lines.extend(["", "=== Open positions ===", "Market\tShares\tEntry\tLast\tOpened\tBot"])
    for row in open_rows:
        lines.append(
            f"{row.get('market')}\t{row.get('shares')}\t{row.get('entry')}\t"
            f"{row.get('last')}\t{row.get('opened')}\t{row.get('bot')}"
        )
    lines.extend(["", "=== Working orders ===", "Market\tId\tSide\tType\tStop\tLimit\tTIF\tBot"])
    if not working_rows:
        lines.append("(none)")
    for row in working_rows:
        lines.append(
            f"{row.get('market')}\t{row.get('id')}\t{row.get('side')}\t{row.get('type')}\t"
            f"{row.get('stop')}\t{row.get('limit')}\t{row.get('tif')}\t{row.get('bot')}"
        )
    report_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")
    report_json.write_text(
        json.dumps(
            {
                "books": [str(path) for path in books],
                "fills": rows,
                "working": working_rows,
                "open": open_rows,
                "copied": copied,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"collect:books:{len(books)}")
    print(f"collect:fills:{len(rows)}")
    print(f"collect:working:{len(working_rows)}")
    print(f"collect:open:{len(open_rows)}")
    print(f"collect:report:{report_txt}")
    print(f"collect:json:{report_json}")
    print(f"collect:books_dir:{books_dir}")
    return {
        "books": [str(path) for path in books],
        "fills": rows,
        "working": working_rows,
        "open": open_rows,
        "report": str(report_txt),
        "json": str(report_json),
        "books_dir": str(books_dir),
        "copied": copied,
    }


def erase_other_installs(
    home: Path,
    keep: Path | None = None,
    *,
    keep_version: str = KEEP_VERSION,
    killer=None,
) -> dict[str, object]:
    """Keep the 2 most recent bots. Force-delete older installs + setup staging trees."""
    import subprocess
    import time

    from paper_trader.learn import ask_learners_to_close, end_learner_pid, stop_learner

    end_pid = killer or end_learner_pid
    home = Path(home)
    preferred = (keep or canonical_folder(home)).resolve()
    kept_list = pick_recent_installs(home, keep=preferred, limit=2)
    keep_set = set(kept_list)
    # Primary keep path for desktop opener / report: preferred if kept, else newest.
    keep_path = preferred if preferred in keep_set else (kept_list[0] if kept_list else preferred)
    lab_path = lab_folder(home).resolve()

    # Rescue every paper_book before deleting old bots — ticket history lives only on disk.
    try:
        collect_ticket_fills(home)
    except Exception as err:
        print(f"collect:warn:{err}")

    closed: list[int] = []
    erased: list[str] = []
    zips_removed: list[str] = []  # always empty — erase never deletes zip downloads
    locked: list[str] = []
    failed: list[str] = []

    def _keep_inside(path: Path) -> bool:
        try:
            resolved = path.resolve()
        except OSError:
            resolved = path
        for kept in keep_set:
            if kept == resolved:
                return True
            if str(kept).lower().startswith(str(resolved).lower() + os.sep):
                return True
            if str(resolved).lower().startswith(str(kept).lower() + os.sep):
                return True
        return False

    def _stop_folder_bots(folder: Path) -> None:
        try:
            report = stop_desk(folder)
            for pid in report.get("closed") or []:
                try:
                    closed.append(int(pid))
                except (TypeError, ValueError):
                    continue
        except Exception:
            try:
                pid = stop_learner(folder / "learn_state.json", killer=end_pid, wait=0.0)
            except Exception:
                pid = None
            if pid:
                closed.append(pid)
        # Bot score + monthly ML locks under this tree.
        try:
            for lock in folder.rglob("learn.lock"):
                pid = stop_learner(lock.with_name("learn_state.json"), killer=end_pid, wait=0.0)
                if pid:
                    closed.append(pid)
        except OSError:
            pass
        try:
            for lock in folder.rglob("ml_monthly.lock"):
                pid = stop_monthly_lock(lock, end_pid)
                if pid:
                    closed.append(pid)
        except OSError:
            pass

    # Stop EVERY install's Bot score / desk first — including keep (resume later).
    # "File in use" on erase is almost always a leftover learn process in PaperTrader-setup-*.
    print("stopping:all learners + desks")
    for pid in ask_learners_to_close(home, source=preferred, killer=end_pid):
        closed.append(int(pid))
    for folder in find_installs(home):
        _stop_folder_bots(folder)
    time.sleep(0.75)

    def _windows_rmdir(path: Path) -> bool:
        if os.name != "nt":
            return False
        flags = int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            subprocess.run(
                ["cmd", "/c", "rmdir", "/s", "/q", str(path)],
                capture_output=True,
                text=True,
                check=False,
                creationflags=flags,
            )
        except OSError:
            return False
        return not path.exists()

    def _erase_tree(path: Path) -> bool:
        """Stop bots, retry delete; Windows uses rmdir /s /q when shutil fails."""
        print(f"erasing:{path}")
        _stop_folder_bots(path)
        last_error: OSError | None = None
        for attempt in range(5):
            try:
                if path.is_file():
                    path.unlink()
                else:
                    shutil.rmtree(path)
                print(f"erased:{path}")
                return True
            except OSError as exc:
                last_error = exc
                time.sleep(0.4 * (attempt + 1))
                _stop_folder_bots(path)
                if _windows_rmdir(path):
                    print(f"erased:{path}")
                    return True
        # Rename aside so Explorer is unblocked, then delete the trash name.
        try:
            trash = path.with_name(path.name + ".trash-" + str(int(time.time())))
            path.rename(trash)
            if _windows_rmdir(trash):
                print(f"erased:{trash}")
                return True
            try:
                shutil.rmtree(trash)
                print(f"erased:{trash}")
                return True
            except OSError:
                locked.append(str(trash))
                print(f"locked:{trash}")
                return False
        except OSError:
            locked.append(str(path))
            failed.append(str(path))
            print(f"failed:{path}" + (f" ({last_error})" if last_error else ""))
            return False

    # 1) Delete older install folders.
    for folder in find_installs(home):
        try:
            resolved = folder.resolve()
        except OSError:
            continue
        if resolved in keep_set:
            print(f"keep:{resolved}")
            continue
        if _erase_tree(resolved):
            erased.append(str(resolved))

    # 2) Wipe staging / OLD aside trees even if they no longer look like full installs.
    junk_prefixes = (
        "papertrader-setup",
        "paper trader-old-",
        "papertrader-old-",
        "papertrader-runtime-keep-",
    )
    protect_names = {
        "pt-ticket-rescue",
        "paper-trader-ticket-rescue",  # older collect name, if present
        "!!! paper trader",
        "!!! paper trader fibs lab",
    }
    for root in search_roots(home):
        try:
            children = list(root.iterdir())
        except OSError:
            continue
        for child in children:
            if not child.is_dir():
                continue
            name = child.name.lower()
            if name in protect_names or name.startswith("pt-ticket-rescue"):
                print(f"keep_tree:{child}")
                continue
            is_junk = any(name.startswith(prefix) for prefix in junk_prefixes)
            is_extract = name.startswith("paper-trader") and name != "paper trader"
            if not is_junk and not is_extract:
                # Downloads\Paper-Trader (2) style extracts
                if not (name.startswith("paper-trader") or name.startswith("paper trader")):
                    continue
            try:
                resolved = child.resolve()
            except OSError:
                continue
            if _keep_inside(resolved):
                print(f"keep_tree:{resolved}")
                continue
            if _erase_tree(resolved):
                erased.append(str(resolved))

    # Desktop shortcuts → the kept desks only (never touch zip downloads).
    for path in kept_list:
        if is_install(path):
            write_desktop_opener(path, home)
            _resume_learner(path)

    remaining = [
        str(path)
        for path in find_installs(home)
        if path.resolve() not in keep_set
    ]
    kept = sorted(keep_set, key=lambda path: (0 if path == keep_path else 1, str(path)))
    return {
        "keep": str(keep_path),
        "keep_lab": str(lab_path) if lab_path in keep_set else "",
        "keeps": [str(path) for path in kept],
        "keep_version": read_install_version(keep_path) or keep_version,
        "closed": closed,
        "erased": erased,
        "zips_removed": zips_removed,
        "locked": locked,
        "failed": failed,
        "remaining": remaining,
    }
