"""Command line entry for the paper desk."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from paper_trader.backtest import run_backtest, signal_name
from paper_trader.guard import assert_safe_launch
from paper_trader.install import erase_other_installs, install_newest
from paper_trader.model import Params
from paper_trader import quotes
from paper_trader.learn import run_learner
from paper_trader.server import serve

STATE_PATH = Path(__file__).resolve().parents[1] / "paper_state.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="paper_trader",
        description="Local paper trading desk. Market quotes. No broker orders.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    server = commands.add_parser("serve", help="Open the desk in a browser on this computer")
    server.add_argument("--port", type=int, default=8765)
    server.add_argument("--no-browser", action="store_true")
    server.add_argument(
        "--here",
        action="store_true",
        help="Serve from this folder only — do not install into Documents or replace another desk",
    )
    install = commands.add_parser("install", help="Keep only the newest copy in Documents")
    install.add_argument("--home", type=Path, default=None)
    force = commands.add_parser(
        "force-upgrade",
        help="Wipe-replace Documents\\Paper Trader from this extracted pack (FORCE-UPGRADE.bat)",
    )
    force.add_argument("--home", type=Path, default=None)
    commands.add_parser(
        "check-seal",
        help="Print what Documents\\Paper Trader VERSION / web files actually are",
    )
    erase = commands.add_parser(
        "erase-others",
        help="Keep the current Paper Trader seal only; erase other installs, zips, and extra Bots",
    )
    erase.add_argument("--home", type=Path, default=None)
    commands.add_parser("learn", help="Score closed bars all day on this computer")
    commands.add_parser(
        "desktop-link",
        help="Write Desktop\\Paper Trader opener for this install folder",
    )
    commands.add_parser(
        "rescue",
        help="Install this pack into Documents\\Paper Trader and print the desk path",
    )
    commands.add_parser(
        "schwab-status",
        help="Show whether Schwab App Key/Secret are in .env (no API call; Live stays locked)",
    )
    doctor = commands.add_parser(
        "doctor",
        help="Phase A diagnostics: seal, vault, refresh token, Live lock, Bitdefender guide",
    )
    doctor.add_argument(
        "--migrate-vault",
        action="store_true",
        help="Copy real App Key/Secret from .env into Windows Credential Manager",
    )
    doctor.add_argument(
        "--json",
        action="store_true",
        help="Print machine-readable JSON instead of the CMD report",
    )
    connect = commands.add_parser(
        "schwab-connect",
        help="Connect Schwab from CMD: open sign-in, then paste the https://127.0.0.1/?code=... URL",
    )
    connect.add_argument(
        "--redirect",
        default="",
        help="Optional full redirect URL (skip the paste prompt)",
    )
    connect.add_argument(
        "--no-browser",
        action="store_true",
        help="Print the authorize URL only; do not open a browser",
    )
    check = commands.add_parser("backtest", help="Replay one market's quotes and print the paper result")
    check.add_argument("--symbol", default="BTC-USD")
    check.add_argument("--fast", type=int, default=10)
    check.add_argument("--slow", type=int, default=30)
    check.add_argument("--cash", type=float, default=10_000.0)
    check.add_argument("--fee-bps", type=float, default=5.0)
    check.add_argument("--stop-pct", type=float, default=8.0)
    check.add_argument("--rsi", type=int, default=14)
    commands.add_parser(
        "tools",
        help="List Master 401k / Option Finder / scanners (Tools menu registry)",
    )
    m401k = commands.add_parser(
        "master-401k",
        help="Run Master 401k Planner (IRS limits, SECURE 2.0, 6 GREEN/RED signals)",
    )
    m401k.add_argument("--age", type=int, default=45)
    m401k.add_argument("--birth-year", type=int, default=1981)
    m401k.add_argument("--tax-year", type=int, default=2026)
    m401k.add_argument("--salary", type=float, default=120_000.0)
    m401k.add_argument("--json", action="store_true")
    optf = commands.add_parser(
        "option-finder",
        help="Run Master Option Finder (product-class strike + GREEN/RED ladder)",
    )
    optf.add_argument("--ticker", default="SPY")
    optf.add_argument("--price", type=float, default=450.0)
    optf.add_argument("--iv", type=float, default=0.18)
    optf.add_argument("--dte", type=int, default=35)
    optf.add_argument("--mode", default="Cash-Secured Put")
    optf.add_argument("--account", type=float, default=250_000.0)
    optf.add_argument("--risk", type=float, default=0.02)
    optf.add_argument("--earnings-days", type=int, default=60)
    optf.add_argument("--ex-div-days", type=int, default=90)
    optf.add_argument("--json", action="store_true")
    oscan = commands.add_parser(
        "options-scanner",
        help="Run Options Scanner (multi-ticker GREEN/RED ranking)",
    )
    oscan.add_argument("--watchlist", default="SPY,QQQ,IWM,NVDA,AAPL,TSLA,TQQQ,GLD")
    oscan.add_argument("--dte", type=int, default=35)
    oscan.add_argument("--mode", default="Cash-Secured Put")
    oscan.add_argument("--account", type=float, default=250_000.0)
    oscan.add_argument("--risk", type=float, default=0.02)
    oscan.add_argument("--green-only", action="store_true")
    oscan.add_argument("--json", action="store_true")
    kscan = commands.add_parser(
        "k401-scanner",
        help="Run 401k fund/fee/match scanner (GREEN/RED)",
    )
    kscan.add_argument("--age", type=int, default=45)
    kscan.add_argument("--tax-year", type=int, default=2026)
    kscan.add_argument("--salary", type=float, default=120_000.0)
    kscan.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "install":
            home = args.home or Path.home()
            folder = Path(__file__).resolve().parents[1]
            dest, action = install_newest(folder, home)
            print(dest)
            print(action)
            return 0
        if args.command == "force-upgrade":
            from paper_trader.install import force_upgrade

            home = args.home or Path.home()
            folder = Path(__file__).resolve().parents[1]
            dest = force_upgrade(folder, home)
            print(dest)
            print("force-upgrade")
            return 0
        if args.command == "check-seal":
            from paper_trader.install import desk_seal_report

            print(desk_seal_report(Path.home()))
            return 0
        if args.command == "erase-others":
            home = args.home or Path.home()
            folder = Path(__file__).resolve().parents[1]
            report = erase_other_installs(home, keep=folder)
            print(report["keep"])
            print(report["keep_version"])
            print(f"erased:{len(report['erased'])}")
            print(f"bots_closed:{len(report['closed'])}")
            print(f"zips_removed:{len(report['zips_removed'])}")
            return 0
        if args.command == "serve":
            if not 1024 <= args.port <= 65535:
                raise ValueError("Port must be from 1024 to 65535")
            install_root = Path(__file__).resolve().parents[1]
            from paper_trader import __version__
            from paper_trader.install import (
                canonical_folder,
                erase_other_installs,
                install_newest,
                write_desktop_opener,
            )
            from paper_trader.schwab_env import ensure_env_file, heal_env_from_documents

            home = Path.home()
            desk = canonical_folder(home)
            stay_here = bool(getattr(args, "here", False))
            staging = "papertrader-setup" in str(install_root).lower().replace(" ", "")
            # Default: install into Documents\Paper Trader, then re-launch from there.
            # --here keeps this extract running beside another desk (side-by-side compare).
            if not stay_here and (staging or install_root.resolve() != desk.resolve()):
                try:
                    desk, _action = install_newest(install_root, home)
                except ValueError:
                    desk = canonical_folder(home)
                launch = desk / "launch.py"
                if launch.is_file() and desk.resolve() != install_root.resolve():
                    write_desktop_opener(desk, home)
                    # Windows: bare exec relaunch splits paths with spaces (Documents\Paper Trader).
                    # Use subprocess list argv so "Paper Trader" stays one argument.
                    import subprocess

                    cmd = [sys.executable, str(launch), "serve", "--port", str(args.port)]
                    if args.no_browser:
                        cmd.append("--no-browser")
                    os.chdir(desk)
                    raise SystemExit(subprocess.call(cmd))
            if not stay_here:
                install_root = desk if (desk / "launch.py").is_file() else install_root
            os.chdir(install_root)
            assert_safe_launch([install_root])
            global STATE_PATH
            STATE_PATH = install_root / "paper_state.json"
            try:
                (install_root / "VERSION").write_text(__version__ + "\n", encoding="utf-8")
            except OSError:
                pass
            if not stay_here:
                try:
                    write_desktop_opener(install_root, home)
                except OSError:
                    pass
                # Erase setup leftovers only when we are already running from Documents\Paper Trader.
                if "papertrader-setup" not in str(install_root).lower().replace(" ", ""):
                    try:
                        erase_other_installs(home, keep=install_root)
                    except OSError:
                        pass
            ensure_env_file(install_root)
            if not stay_here:
                heal_env_from_documents(install_root)
            else:
                try:
                    heal_env_from_documents(install_root)
                except OSError:
                    pass
            # Zero-breakage: backup durable Schwab vault before desk binds (never inside zip tree).
            try:
                from paper_trader.schwab_vault import preflight_protect

                protected = preflight_protect(reason="pre-start")
                print(protected.get("detail") or "Schwab vault protected · Live locked")
            except Exception as exc:  # noqa: BLE001
                print(f"Vault preflight note: {exc}")
            try:
                from paper_trader.keep_awake import enable as keep_awake_enable

                awake = keep_awake_enable()
                if awake.get("active"):
                    print(awake.get("detail"))
            except Exception:
                pass
            if stay_here:
                print(f"Side-by-side mode: serving THIS folder only on port {args.port}")
                print(f"Folder: {install_root}")
                print("Your Documents\\Paper Trader desk is left alone.")
                try:
                    from paper_trader.schwab_env import credentials_ready, status_report

                    creds = status_report()
                    print(f"Schwab keys: {creds.get('detail')}")
                    if not credentials_ready():
                        print("Schwab Connect needs SCHWAB_APP_KEY + SCHWAB_APP_SECRET.")
                        print("Copy them from Documents\\Paper Trader\\.env into this folder's .env,")
                        print("or paste App Key in the Finish Schwab window and keep Secret in Documents.")
                except Exception:
                    pass
            serve(STATE_PATH, args.port, open_browser=not args.no_browser)
            return 0
        if args.command == "learn":
            install_root = Path(__file__).resolve().parents[1]
            os.chdir(install_root)
            assert_safe_launch([install_root])
            return run_learner(STATE_PATH.with_name("learn_state.json"))
        if args.command == "desktop-link":
            from paper_trader.install import write_desktop_opener

            install_root = Path(__file__).resolve().parents[1]
            written = write_desktop_opener(install_root, Path.home())
            for path in written:
                print(path)
            if not written:
                print("desktop opener already present or Desktop not writable")
            return 0
        if args.command == "rescue":
            from paper_trader.install import canonical_folder, install_newest, write_desktop_opener

            home = Path.home()
            folder = Path(__file__).resolve().parents[1]
            dest, action = install_newest(folder, home)
            write_desktop_opener(dest, home)
            print(dest)
            print(action)
            print(canonical_folder(home))
            return 0
        if args.command == "schwab-status":
            from paper_trader.schwab_auth import connection_status, refresh_token_health
            from paper_trader.schwab_env import status_report
            from paper_trader import wincred

            creds = status_report()
            link = connection_status()
            refresh = link.get("refresh") or refresh_token_health()
            vault = link.get("vault") or wincred.status()
            print(f"Schwab credentials: {creds['detail']}")
            print(f"Schwab connection: {link['detail']}")
            print(f".env path: {creds['env_path']}")
            print(f"tokens path: {link['token_path']}")
            print(f"callback: {creds.get('callback')}")
            print(
                f"key_len: {creds.get('key_len')}  secret_len: {creds.get('secret_len')}  "
                f"key_placeholder: {creds.get('key_placeholder')}  "
                f"secret_placeholder: {creds.get('secret_placeholder')}"
            )
            found = creds.get("env_keys_found") or []
            print(f".env keys found: {', '.join(found) if found else '(none)'}")
            print(
                "Credential Manager: "
                + (
                    f"key={vault.get('has_app_key')} secret={vault.get('has_app_secret')} "
                    f"tokens={vault.get('has_token_blob')}"
                    if vault.get("available")
                    else "unavailable (use .env)"
                )
            )
            print(f"Refresh token: {refresh.get('level')} · {refresh.get('detail')}")
            if not creds.get("ready"):
                print("Fix: notepad .env — replace paste-app-key-here / paste-app-secret-here")
                print("with Client ID + Client Secret from developer.schwab.com (Ready for use).")
                print("No quotes. No spaces around =. Save as UTF-8, then run schwab-status again.")
                print("Optional: launch.py doctor --migrate-vault  (copies keys into Credential Manager)")
            print("Paper stays the default. No broker orders are sent. Live locked.")
            return 0
        if args.command == "doctor":
            from paper_trader.doctor import print_doctor, run_doctor
            import json as _json

            report = run_doctor(migrate_vault=bool(args.migrate_vault))
            if args.json:
                print(_json.dumps(report, indent=2, sort_keys=True))
                return 0 if report.get("ok") else 2
            return print_doctor(report)
        if args.command == "schwab-connect":
            return _schwab_connect_cmd(redirect=args.redirect, open_browser=not args.no_browser)
        if args.command == "tools":
            root = Path(__file__).resolve().parents[1]
            if str(root) not in sys.path:
                sys.path.insert(0, str(root))
            from tools.BOT_TOOLS_REGISTRY import list_tools

            for row in list_tools():
                print(f"{row['cli']:16}  {row['label']}  ·  {row['summary']}")
            return 0
        if args.command == "master-401k":
            root = Path(__file__).resolve().parents[1]
            if str(root) not in sys.path:
                sys.path.insert(0, str(root))
            from tools.master_401k_planner import evaluate_master_401k, main as m401k_main
            import json as _json

            if args.json:
                print(
                    _json.dumps(
                        evaluate_master_401k(
                            age=args.age,
                            birth_year=args.birth_year,
                            tax_year=args.tax_year,
                            salary=args.salary,
                        ),
                        indent=2,
                    )
                )
                return 0
            return m401k_main(
                [
                    "--age",
                    str(args.age),
                    "--birth-year",
                    str(args.birth_year),
                    "--tax-year",
                    str(args.tax_year),
                    "--salary",
                    str(args.salary),
                ]
            )
        if args.command == "option-finder":
            root = Path(__file__).resolve().parents[1]
            if str(root) not in sys.path:
                sys.path.insert(0, str(root))
            from tools.master_option_finder import find_optimal_option_strike, main as opt_main
            import json as _json

            if args.json:
                print(
                    _json.dumps(
                        find_optimal_option_strike(
                            ticker=args.ticker,
                            underlying_price=args.price,
                            iv=args.iv,
                            dte=args.dte,
                            strategy_mode=args.mode,
                            account_value=args.account,
                            max_risk_pct=args.risk,
                            earnings_days=args.earnings_days,
                            ex_div_days=args.ex_div_days,
                        ),
                        indent=2,
                    )
                )
                return 0
            return opt_main(
                [
                    "--ticker",
                    args.ticker,
                    "--price",
                    str(args.price),
                    "--iv",
                    str(args.iv),
                    "--dte",
                    str(args.dte),
                    "--mode",
                    args.mode,
                    "--account",
                    str(args.account),
                    "--risk",
                    str(args.risk),
                    "--earnings-days",
                    str(args.earnings_days),
                    "--ex-div-days",
                    str(args.ex_div_days),
                ]
            )
        if args.command == "options-scanner":
            root = Path(__file__).resolve().parents[1]
            if str(root) not in sys.path:
                sys.path.insert(0, str(root))
            from tools.options_scanner import scan_options, main as scan_main
            import json as _json

            wl = [x.strip() for x in str(args.watchlist).split(",") if x.strip()]
            if args.json:
                print(
                    _json.dumps(
                        scan_options(
                            watchlist=wl,
                            dte=args.dte,
                            strategy_mode=args.mode,
                            account_value=args.account,
                            max_risk_pct=args.risk,
                            green_only=args.green_only,
                        ),
                        indent=2,
                    )
                )
                return 0
            argv = [
                "--watchlist",
                args.watchlist,
                "--dte",
                str(args.dte),
                "--mode",
                args.mode,
                "--account",
                str(args.account),
                "--risk",
                str(args.risk),
            ]
            if args.green_only:
                argv.append("--green-only")
            return scan_main(argv)
        if args.command == "k401-scanner":
            root = Path(__file__).resolve().parents[1]
            if str(root) not in sys.path:
                sys.path.insert(0, str(root))
            from tools.k401_scanner import scan_k401, main as kscan_main
            import json as _json

            if args.json:
                print(
                    _json.dumps(
                        scan_k401(age=args.age, tax_year=args.tax_year, salary=args.salary),
                        indent=2,
                    )
                )
                return 0
            return kscan_main(
                ["--age", str(args.age), "--tax-year", str(args.tax_year), "--salary", str(args.salary)]
            )
        params = Params(
            fast=args.fast,
            slow=args.slow,
            rsi_period=args.rsi,
            cash=args.cash,
            fee_bps=args.fee_bps,
            stop_pct=args.stop_pct,
        )
        bars = quotes.load_bars(args.symbol)
        result = run_backtest(bars, params)
        ending = result.equity_curve[-1][1]
        print(f"Paper Trader market replay: {args.symbol}")
        print(f"Bars: {len(bars)}   {bars[0].date} -> {bars[-1].date}")
        print(f"Closed trades: {len(result.trades)}")
        print(f"Ending equity: {ending:.2f}")
        print(f"Return: {(ending / params.cash - 1) * 100:.2f}%")
        print(f"Last signal: {signal_name(result)}")
        return 0
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2


def _open_schwab_authorize(url: str) -> str:
    """Open Schwab sign-in. Prefer Edge on Windows; always print the URL for copy/paste."""
    import subprocess
    import webbrowser

    if os.name == "nt":
        try:
            os.startfile(url)  # type: ignore[attr-defined]
            return "Opened Schwab sign-in (Windows startfile)."
        except OSError:
            pass
        for command in (
            ["cmd", "/c", "start", "", url],
            ["cmd", "/c", "start", "msedge", url],
            ["cmd", "/c", "start", "microsoft-edge:" + url],
        ):
            try:
                completed = subprocess.run(command, check=False, shell=False)
                if completed.returncode == 0:
                    return "Opened Schwab sign-in in your browser."
            except OSError:
                continue
        try:
            # shell=True helps when start.exe needs the empty title argument.
            completed = subprocess.run(f'start "" "{url}"', shell=True, check=False)
            if completed.returncode == 0:
                return "Opened Schwab sign-in via CMD start."
        except OSError:
            pass
    try:
        if webbrowser.open(url, new=1, autoraise=True):
            return "Opened Schwab sign-in in your browser."
    except OSError:
        pass
    return "Could not open a browser. Copy the authorize URL above into Edge yourself."


def _schwab_connect_cmd(*, redirect: str = "", open_browser: bool = True) -> int:
    """CMD Connect flow: authorize URL → paste redirect → save tokens locally."""
    from paper_trader.schwab_auth import authorize_url, connection_status, finish_oauth
    from paper_trader.schwab_env import (
        _configured_value,
        credentials_ready,
        install_schwab_env,
        load_dotenv,
        status_report,
    )

    install_root = Path(__file__).resolve().parents[1]
    os.chdir(install_root)
    env_path = install_schwab_env(install_root)
    load_dotenv(env_path)
    creds = status_report()
    key = _configured_value("SCHWAB_APP_KEY")
    secret = _configured_value("SCHWAB_APP_SECRET")
    print(f".env path: {env_path}")
    print(f"Schwab credentials: {creds['detail']}")
    print(f"App Key length: {len(key)} · App Secret length: {len(secret)}")
    if not credentials_ready():
        print("Schwab keys are missing or still placeholders.")
        print(f"Edit {env_path}")
        print("Lines must look like:")
        print("  SCHWAB_APP_KEY=your-client-id")
        print("  SCHWAB_APP_SECRET=your-client-secret")
        print("  SCHWAB_CALLBACK_URL=https://127.0.0.1")
        print("No spaces around =. No quotes. Then run Connect-Schwab.bat again.")
        return 2
    start = authorize_url()
    print("Schwab authorize URL:")
    print(start["authorize_url"])
    print("Callback must stay https://127.0.0.1")
    if open_browser:
        print(_open_schwab_authorize(start["authorize_url"]))
    raw = (redirect or "").strip()
    if not raw:
        print("After sign-in, the browser lands on a broken https://127.0.0.1/?code=... page.")
        print("That is normal. Copy that WHOLE address bar URL (includes code= and usually %40).")
        print("Paste it here within about 30 seconds, then press Enter:")
        try:
            raw = input().strip()
        except EOFError:
            raw = ""
    if not raw:
        print("No redirect URL pasted. Connection not finished.")
        print("If Edge did not open, copy the authorize URL above into Edge yourself.")
        return 2
    try:
        finish_oauth(raw)
    except ValueError as exc:
        print(str(exc))
        print("Tip: run Connect-Schwab.bat again for a fresh code; paste the new URL immediately.")
        return 2
    link = connection_status()
    print(f"Schwab connection: {link['detail']}")
    print(f"tokens path: {link['token_path']}")
    print("Paper stays the default. Live stays locked. No broker orders.")
    return 0 if link.get("connected") else 2


if __name__ == "__main__":
    raise SystemExit(main())
