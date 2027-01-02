"""Keep one Paper Trader folder: the newest copy in Documents."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from paper_trader import __version__
from paper_trader.guard import assert_safe_install, path_looks_foreign

LAUNCHER = "Start-Paper-Trader.bat"
PACKAGE = Path("paper_trader") / "__init__.py"
SKIP_DIRS = {"__pycache__", ".pytest_cache", ".venv", "venv", ".git", "desk_state", "ai_models", "logs", "backups"}
SKIP_FILES = {
    ".env",
    "schwab_tokens.json",
    "paper_state.json",
    "learn_state.json",
    "learn_watch.json",
    "breaker.json",
    "paper_book.json",
}
SCHWAB_SECRET_FILES = (".env", "schwab_tokens.json")


def _env_has_real_schwab_keys(path: Path) -> bool:
    """True when .env has real App Key + Secret (not placeholders)."""
    if not path.is_file():
        return False
    try:
        from paper_trader.schwab_env import canonicalize_credentials, parse_env_text, read_env_text

        values = canonicalize_credentials(parse_env_text(read_env_text(path)))
        key = (values.get("SCHWAB_APP_KEY") or "").strip()
        secret = (values.get("SCHWAB_APP_SECRET") or "").strip()
        from paper_trader.schwab_env import _is_real_secret

        return _is_real_secret(key) and _is_real_secret(secret)
    except Exception:
        return False


def _tokens_look_present(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        return path.stat().st_size > 8
    except OSError:
        return False


def preserve_schwab_secrets(donor: Path, dest: Path) -> list[str]:
    """Copy Schwab .env + tokens from donor → dest when dest is missing them.

    Never overwrite real dest secrets with placeholders or empty files.
    Used when promoting PaperTrader-setup-* into Documents\\Paper Trader and
    before erase_other_installs deletes a working setup desk.
    """
    moved: list[str] = []
    try:
        donor = donor.resolve()
        dest = dest.resolve()
    except OSError:
        return moved
    if donor == dest or not donor.is_dir():
        return moved
    try:
        dest.mkdir(parents=True, exist_ok=True)
    except OSError:
        return moved

    donor_env = donor / ".env"
    dest_env = dest / ".env"
    if _env_has_real_schwab_keys(donor_env) and not _env_has_real_schwab_keys(dest_env):
        try:
            shutil.copy2(donor_env, dest_env)
            moved.append(".env")
        except OSError:
            pass

    donor_tok = donor / "schwab_tokens.json"
    dest_tok = dest / "schwab_tokens.json"
    if _tokens_look_present(donor_tok) and not _tokens_look_present(dest_tok):
        try:
            shutil.copy2(donor_tok, dest_tok)
            moved.append("schwab_tokens.json")
        except OSError:
            pass
    return moved


def harvest_schwab_from_tree(root: Path, dest: Path) -> list[str]:
    """Find .env / schwab_tokens.json under a PaperTrader-setup tree and preserve into dest."""
    moved: list[str] = []
    if not root.is_dir():
        return moved
    moved.extend(preserve_schwab_secrets(root, dest))
    try:
        for child in root.rglob("VERSION"):
            folder = child.parent
            if (folder / LAUNCHER).is_file() or (folder / ".env").is_file() or (folder / "schwab_tokens.json").is_file():
                for name in preserve_schwab_secrets(folder, dest):
                    if name not in moved:
                        moved.append(name)
    except OSError:
        pass
    return moved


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
    for root in search_roots(home):
        for folder in _nearby_dirs(root):
            if not is_install(folder):
                continue
            try:
                resolved = folder.resolve()
            except OSError:
                continue
            if resolved in seen:
                continue
            seen.add(resolved)
            found.append(resolved)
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
    # Never lose Schwab session across upgrade — vault lives outside Dest.
    try:
        from paper_trader.schwab_vault import preflight_protect

        preflight_protect(reason="pre-install")
    except Exception:
        pass
    from paper_trader.learn import ask_learners_to_close

    ask_learners_to_close(home, source)
    dest_version = _installed_version(dest)
    source_version = version_key(__version__)
    source_seal = read_install_version(source) or __version__
    dest_seal = read_install_version(dest) if is_install(dest) else ""
    # Keep seal (2.0.6) must replace mid seals like 2.0.7 / 2.0.8 / 2.0.9 / 2.0.10.
    # Otherwise Start from a 2.0.6 extract always bounced back to Documents 2.0.8.
    if (
        not force
        and source != dest
        and source_seal == KEEP_VERSION
        and dest_seal
        and dest_seal != KEEP_VERSION
    ):
        force = True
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


def _promote_pack(source: Path, dest: Path) -> str:
    """Install extracted pack into dest.

    Prefer a same-drive rename/move so Extract All + FORCE-UPGRADE does not
    unpack/copy the whole tree a second time. Fall back to copytree.
    Returns 'moved' or 'copied'.
    """
    if dest.exists():
        raise OSError(f"destination already exists: {dest}")
    try:
        source.rename(dest)
        return "moved"
    except OSError:
        try:
            # Cross-volume (e.g. Downloads → OneDrive Documents): move = copy+delete.
            shutil.move(str(source), str(dest))
            return "moved"
        except OSError:
            shutil.copytree(
                source,
                dest,
                ignore=shutil.ignore_patterns(*SKIP_DIRS, "*.pyc", *SKIP_FILES),
            )
            return "copied"


def _is_disposable_extract(source: Path) -> bool:
    """True for TEMP / PaperTrader-setup / Downloads Paper-Trader* extract trees."""
    try:
        text = str(source.resolve()).lower().replace("/", "\\")
    except OSError:
        text = str(source).lower().replace("/", "\\")
    compact = text.replace(" ", "")
    if "papertrader-setup" in compact or "papertrader-install" in compact:
        return True
    if "\\temp\\" in text or "\\tmp\\" in text or "\\appdata\\local\\temp\\" in text:
        return True
    parent = source.parent.name.lower() if source.parent else ""
    if parent.startswith("paper-trader") and ("\\downloads\\" in text or "\\desktop\\" in text):
        return True
    return False


def _cleanup_disposable_source(source: Path, dest: Path) -> None:
    """Remove leftover extract folders so Documents only keeps Paper Trader."""
    try:
        src = source.resolve()
        dst = dest.resolve()
    except OSError:
        return
    if src == dst or not source.exists():
        return
    if not _is_disposable_extract(source):
        return
    try:
        shutil.rmtree(source)
        print(f"cleaned-extract: {source}")
    except OSError:
        return
    parent = source.parent
    try:
        if parent.is_dir() and not any(parent.iterdir()):
            parent.rmdir()
            print(f"cleaned-parent: {parent}")
    except OSError:
        pass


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


def free_desk_locks(dest: Path, port: int = 8765) -> None:
    """Kill the desk server / runtime python holding Documents\\Paper Trader files."""
    import subprocess
    import time

    try:
        from paper_trader.server import _kill_listeners_on_port

        _kill_listeners_on_port(port)
    except Exception:
        pass
    if os.name != "nt":
        return
    dest_text = str(dest).replace("/", "\\").lower()
    # Broad kill: Paper Trader path, launch.py, and our bundled runtime python.
    ps = (
        "Get-CimInstance Win32_Process | Where-Object { "
        "($_.ExecutablePath -and ("
        "$_.ExecutablePath -like '*Paper Trader*' -or "
        "$_.ExecutablePath -like '*PaperTrader*' -or "
        "$_.ExecutablePath -like '*\\runtime\\python.exe'"
        ")) -or "
        "($_.CommandLine -and ("
        "$_.CommandLine -like '*Paper Trader*' -or "
        "$_.CommandLine -like '*Paper*Trader*launch.py*' -or "
        "$_.CommandLine -like '*Documents*Paper*Trader*' -or "
        "$_.CommandLine -like '*paper_trader*' -or "
        "$_.CommandLine -like '*8765*'"
        ")) "
        "} | Select-Object -ExpandProperty ProcessId"
    )
    try:
        raw = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps],
            text=True,
            errors="ignore",
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.CalledProcessError):
        raw = ""
    for line in raw.splitlines():
        pid = line.strip()
        if not pid.isdigit() or int(pid) in {0, os.getpid()}:
            continue
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", pid],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            continue
    # Also free anything still listening on the desk port via netstat.
    try:
        net = subprocess.check_output(
            ["netstat", "-ano"],
            text=True,
            errors="ignore",
            stderr=subprocess.DEVNULL,
        )
        for line in net.splitlines():
            if f":{port}" not in line or "LISTENING" not in line.upper():
                continue
            pid = line.split()[-1].strip()
            if pid.isdigit() and int(pid) not in {0, os.getpid()}:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", pid],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
    except (OSError, subprocess.CalledProcessError):
        pass
    _ = dest_text
    time.sleep(2.5)


def _overlay_install(source: Path, dest: Path) -> list[str]:
    """Copy pack onto dest in place. Never creates Paper Trader-OLD-* folders.

    Skips locked runtime binaries when possible so a busy libcrypto.dll cannot
    block upgrading web/ + seal files. Returns skipped relative paths.
    """
    dest.mkdir(parents=True, exist_ok=True)
    skipped: list[str] = []
    required = {
        Path("VERSION"),
        Path("web") / "app.js",
        Path("web") / "index.html",
        Path("paper_trader") / "__init__.py",
    }
    if (source / "launch.py").is_file():
        required.add(Path("launch.py"))
    for path in source.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts) or path.suffix == ".pyc":
            continue
        rel = path.relative_to(source)
        if path.name in SKIP_FILES or rel.as_posix() in SKIP_FILES:
            continue
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(path, target)
        except OSError as exc:
            # WinError 1224 / 32: mapped or locked file — write beside then replace.
            win = getattr(exc, "winerror", None)
            if win in {5, 32, 1224} or isinstance(exc, PermissionError):
                try:
                    staging = target.with_name(target.name + ".ptnew")
                    shutil.copy2(path, staging)
                    try:
                        if target.is_file():
                            target.unlink()
                    except OSError:
                        pass
                    staging.replace(target)
                    continue
                except OSError:
                    pass
            # Keep an already-installed Windows runtime if a DLL is locked.
            if rel.parts and rel.parts[0] == "runtime" and rel not in required:
                skipped.append(rel.as_posix())
                continue
            raise
    for req in required:
        if not (dest / req).is_file():
            raise OSError(f"overlay missing required file: {req.as_posix()}")
    return skipped


def _swap_locked_install(source: Path, dest: Path, saved: dict[str, bytes]) -> Path:
    """When overlay cannot unlock files, move dest aside and install a fresh copy."""
    import time

    stamp = time.strftime("%Y%m%d-%H%M%S")
    aside = dest.parent / f"Paper Trader.lockbak-{stamp}"
    n = 1
    while aside.exists():
        aside = dest.parent / f"Paper Trader.lockbak-{stamp}-{n}"
        n += 1
    free_desk_locks(dest)
    time.sleep(1.0)
    dest.rename(aside)
    how = _promote_pack(source, dest)
    print(f"install-mode: swap-aside ({how})")
    print(f"locked-desk-moved-aside: {aside}")
    for name, payload in saved.items():
        try:
            (dest / name).write_bytes(payload)
        except OSError:
            continue
    # Prefer secrets from the locked aside folder if source had none.
    preserve_schwab_secrets(aside, dest)
    return aside


def force_upgrade(source: Path, home: Path) -> Path:
    """Upgrade Documents\\Paper Trader in place — one desk folder, no OLD-* copies."""
    import time

    source = source.resolve()
    dest = canonical_folder(home).resolve()
    if not is_install(source):
        raise ValueError("This folder is not a Paper Trader install")
    # Encrypted vault backup BEFORE any rename/copy — tokens never live only in Dest.
    try:
        from paper_trader.schwab_vault import preflight_protect

        preflight_protect(reason="force-upgrade")
    except Exception:
        pass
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

    ask_learners_to_close(home, source, killer=end_learner_pid)
    if dest.exists():
        try:
            stop_learner(dest / "learn_state.json", killer=end_learner_pid)
        except OSError:
            pass

    # Kill Edge/python locks BEFORE touching Documents (libcrypto-3.dll WinError 5/32).
    free_desk_locks(dest)
    time.sleep(0.5)
    free_desk_locks(dest)

    saved: dict[str, bytes] = {}
    if dest.exists():
        for name in SKIP_FILES:
            path = dest / name
            if path.is_file():
                try:
                    saved[name] = path.read_bytes()
                except OSError:
                    continue

    last_exc: OSError | None = None
    skipped: list[str] = []
    if not dest.exists():
        how = _promote_pack(source, dest)
        print(f"install-mode: {how}")
        _restore_runtime(dest, source if source.exists() else None)
        if how == "copied":
            _cleanup_disposable_source(source, dest)
    else:
        # In-place overlay — if Windows keeps a mapped lock (WinError 1224), swap aside.
        for _attempt in range(6):
            try:
                free_desk_locks(dest)
                time.sleep(0.8 + _attempt * 0.4)
                skipped = _overlay_install(source, dest)
                print("install-mode: overlay")
                if skipped:
                    print(f"runtime-locked-skipped: {len(skipped)}")
                last_exc = None
                break
            except OSError as exc:
                last_exc = exc
                time.sleep(1.2)
        if last_exc is not None:
            win = getattr(last_exc, "winerror", None)
            if win in {5, 32, 1224} or isinstance(last_exc, PermissionError):
                try:
                    free_desk_locks(dest)
                    time.sleep(2.0)
                    _swap_locked_install(source, dest, saved)
                    last_exc = None
                    skipped = []
                except OSError as swap_exc:
                    last_exc = swap_exc
            if last_exc is not None:
                raise ValueError(
                    "Could not update Documents\\Paper Trader (a file is still locked). "
                    "Close EVERY Paper Trader window, Edge tab on 127.0.0.1, and black cmd window. "
                    "In Task Manager End task on python.exe / Paper Trader, then run "
                    "0 FIX Desk Now.bat from the Extract All folder (not the zip Temp). "
                    f"({last_exc})"
                ) from last_exc
        if source.exists():
            _cleanup_disposable_source(source, dest)

    dest.mkdir(parents=True, exist_ok=True)
    for name, payload in saved.items():
        try:
            (dest / name).write_bytes(payload)
        except OSError:
            continue
    if source.exists():
        preserve_schwab_secrets(source, dest)
    (dest / "VERSION").write_text(__version__ + "\n", encoding="utf-8")
    # Do not write SEAL.txt / OLD-* folders — those look like "another file" on install.
    seal_path = dest / "SEAL.txt"
    if seal_path.is_file():
        try:
            seal_path.unlink()
        except OSError:
            pass
    from paper_trader.schwab_env import ensure_env_file

    ensure_env_file(dest)
    app_js = (dest / "web" / "app.js").read_text(encoding="utf-8", errors="ignore")
    if f'const VERSION = "{__version__}"' not in app_js:
        raise ValueError(f"Upgrade wrote VERSION {__version__} but web/app.js did not update. Close Paper Trader and retry.")
    html = (dest / "web" / "index.html").read_text(encoding="utf-8", errors="ignore")
    if f'content="{__version__}"' not in html:
        raise ValueError(f"Upgrade wrote VERSION {__version__} but web/index.html did not update. Close Paper Trader and retry.")
    if 'data-dock="f401k">Master 401k</button>' not in html or 'data-dock="optionsdesk">Options</button>' not in html:
        raise ValueError(
            "Upgrade finished but Tools is missing Master 401k / Options tabs. "
            "Delete EVERY old Paper-Trader*.zip in Downloads, download Paper-Trader-2.1.63.zip from the chat, "
            "Extract All, then run 0 FIX Desk Now.bat from that new folder."
        )
    init = (dest / "paper_trader" / "__init__.py").read_text(encoding="utf-8", errors="ignore")
    if f'__version__ = "{__version__}"' not in init:
        raise ValueError(f"Upgrade wrote VERSION {__version__} but paper_trader/__init__.py did not update. Retry FORCE-UPGRADE.")
    erase_other_installs(home, keep=dest, keep_version=__version__)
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
    names = [home / "Desktop", home / "OneDrive" / "Desktop"]
    one_drive = os.environ.get("OneDrive")
    if one_drive:
        names.append(Path(one_drive) / "Desktop")
    found: list[Path] = []
    seen: set[Path] = set()
    for folder in names:
        if not folder.is_dir():
            continue
        resolved = folder.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        found.append(folder)
    return found


def write_desktop_opener(install: Path, home: Path) -> list[Path]:
    """A visible desktop file that opens this copy. No script host and no PowerShell."""
    opener = install / "2 Open Paper Trader.bat"
    if not opener.is_file():
        return []
    script = (
        "@echo off\r\n"
        f'cd /d "{install}"\r\n'
        "title Paper Trader\r\n"
        'call "2 Open Paper Trader.bat"\r\n'
    )
    written: list[Path] = []
    for folder in desktop_folders(home):
        path = folder / OPENER_NAME
        try:
            path.write_text(script, encoding="utf-8")
        except OSError:
            continue
        written.append(path)
    return written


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


def single_copy_status(home: Path) -> dict[str, str | bool]:
    """Accurate install count. Guides keep Documents\\Paper Trader 2.1.63 only."""
    copies = sorted(find_installs(home), key=_installed_version, reverse=True)
    if not copies:
        return {"name": "Install", "ok": True, "detail": "No extra copies"}
    if len(copies) == 1:
        detail = "One copy · " + _copy_label(copies[0])
        if KEEP_VERSION not in detail:
            detail += " · this desk " + KEEP_VERSION
        return {"name": "Install", "ok": True, "detail": detail}
    newest = copies[0]
    extras = copies[1:]
    shown = ", ".join(_copy_label(path) for path in extras[:4])
    more = f" +{len(extras) - 4} more" if len(extras) > 4 else ""
    detail = (
        f"{len(copies)} copies · keep Documents\\Paper Trader (2.1.63) · newest {_copy_label(newest)} · also {shown}{more}. "
        "Double-click Erase-Other-Paper-Traders.bat in Documents\\Paper Trader to erase the extras."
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
            if child.name in SKIP_FILES or child.name in {"desk_state", "ai_models", "logs", "backups", ".venv", "venv"}:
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
    # Dest placeholders must not hide real keys that lived only on the source setup desk.
    preserve_schwab_secrets(source, dest)


OPENER_NAME = "Paper Trader.bat"


def desktop_opener_present(home: Path) -> bool:
    return any((folder / OPENER_NAME).is_file() for folder in desktop_folders(home))


def remove_desktop_opener(home: Path) -> list[Path]:
    """Remove only the opener this program wrote. Any other file with that name stays."""
    removed: list[Path] = []
    for folder in desktop_folders(home):
        path = folder / OPENER_NAME
        try:
            if path.is_file() and "2 Open Paper Trader.bat" in path.read_text(encoding="utf-8", errors="ignore"):
                path.unlink()
                removed.append(path)
        except OSError:
            continue
    return removed


KEEP_VERSION = "2.1.63"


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


def erase_other_installs(
    home: Path,
    keep: Path | None = None,
    *,
    keep_version: str = KEEP_VERSION,
    killer=None,
) -> dict[str, object]:
    """Keep only Paper Trader keep_version (default 2.1.63). Erase other installs, zips, and extra Bots."""
    from paper_trader.learn import end_learner_pid, stop_learner

    end_pid = killer or end_learner_pid
    home = Path(home)
    keep_path = (keep or canonical_folder(home)).resolve()
    kept_version = read_install_version(keep_path)
    if kept_version and kept_version != keep_version:
        # Prefer any install that still has the requested seal.
        matches = [
            folder
            for folder in find_installs(home)
            if read_install_version(folder) == keep_version
        ]
        if matches:
            # Prefer Documents\\Paper Trader when it is already the seal.
            preferred = canonical_folder(home).resolve()
            keep_path = preferred if preferred in matches else matches[0]

    closed: list[int] = []
    erased: list[str] = []
    zips_removed: list[str] = []

    for folder in find_installs(home):
        try:
            resolved = folder.resolve()
        except OSError:
            continue
        if resolved == keep_path:
            continue
        # Pull Schwab keys/tokens into Documents before the setup desk is erased.
        preserve_schwab_secrets(resolved, keep_path)
        pid = stop_learner(resolved / "learn_state.json", killer=end_pid)
        if pid:
            closed.append(pid)
        try:
            shutil.rmtree(resolved)
            erased.append(str(resolved))
        except OSError:
            continue

    # Drop staging leftovers and non-keep zips under the usual user folders.
    for root in search_roots(home):
        try:
            children = list(root.iterdir())
        except OSError:
            continue
        for child in children:
            name = child.name.lower()
            if child.is_dir() and name.startswith("papertrader-setup"):
                try:
                    # Harvest Schwab from PaperTrader-setup-* (e.g. …-1482922650) before delete.
                    harvest_schwab_from_tree(child, keep_path)
                    # Stop a bot left in staging, then erase the staging tree.
                    for nested in child.rglob("learn_state.json"):
                        pid = stop_learner(nested, killer=end_pid)
                        if pid:
                            closed.append(pid)
                    shutil.rmtree(child)
                    erased.append(str(child.resolve()))
                except OSError:
                    continue
            if not child.is_file():
                continue
            # Never delete Paper-Trader*.zip from Downloads/Desktop — Rick loses the pack
            # when erase runs after Start / FORCE-UPGRADE.
            if name.startswith("paper-trader") and name.endswith(".zip"):
                continue

    # One desktop shortcut → the kept copy.
    if is_install(keep_path):
        write_desktop_opener(keep_path, home)
        # Resume the single Bot for the kept desk.
        _resume_learner(keep_path)
        # Close a stray Bot still attached to the keep folder's old lock if needed — leave healthy alone.

    return {
        "keep": str(keep_path),
        "keep_version": read_install_version(keep_path) or keep_version,
        "closed": closed,
        "erased": erased,
        "zips_removed": zips_removed,
    }
