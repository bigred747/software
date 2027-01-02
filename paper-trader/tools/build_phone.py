"""Build the single-file mobile page. It runs in Microsoft Edge with no server and no broker."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def phone_schwab_off(html: str) -> str:
    """Phone copies stay off Schwab. The computer desk keeps its own Connect path."""
    html = html.replace(
        "Same as 2.0.6: keys stay in <code>.env</code>. Connect opens Schwab. After sign-in, paste the full <code>https://127.0.0.1/?code=...</code> address here, then Save. Signal turns green when linked.",
        "This phone app does not save a pasted Schwab login. Paper trading and public quotes stay on. Live stays locked.",
    )
    html = html.replace(
        "Schwab window opened. After sign-in, paste the https://127.0.0.1/?code=... URL here.",
        "This phone app does not save a pasted Schwab login. Paper trading and public quotes stay on.",
    )
    html = html.replace(
        "Browser opened to Schwab. After sign-in, paste the https://127.0.0.1 redirect URL below and Save.",
        "This phone app does not save a pasted Schwab login. Paper trading and public quotes stay on.",
    )
    html = html.replace(
        "Paste the full https://127.0.0.1/?code=... URL after Schwab sign-in.",
        "This phone app does not save a pasted Schwab login. Paper trading and public quotes stay on.",
    )
    needle = "async function startSchwabConnect() {"
    if needle in html and "does not save a pasted Schwab login" not in html.split(needle, 1)[1][:240]:
        html = html.replace(
            needle,
            needle
            + '\n  throw new Error("This phone app does not save a pasted Schwab login. Paper trading and public quotes stay on.");',
            1,
        )
    save = 'const redirect = $("schwab-redirect").value.trim();'
    if save in html:
        html = html.replace(
            save,
            'const phoneOff = "This phone app does not save a pasted Schwab login. Paper trading and public quotes stay on.";\n'
            '    if ($("schwab-modal-note")) $("schwab-modal-note").textContent = phoneOff;\n'
            '    $("status").textContent = phoneOff;\n'
            "    return;\n"
            "    const redirect = $(\"schwab-redirect\").value.trim();",
            1,
        )
    return html


def build() -> Path:
    web = ROOT / "web"
    html = (web / "index.html").read_text(encoding="utf-8")
    css = (web / "app.css").read_text(encoding="utf-8")
    style = "<style>\n" + css + "\n</style>"
    html = html.replace('<link rel="stylesheet" href="/app.css">', style)
    html = html.replace('<link rel="stylesheet" href="app.css">', style)
    raw = (ROOT / "paper_trader" / "catalog.txt").read_text(encoding="utf-8")
    lines = [line for line in raw.splitlines() if line.endswith(("\tcrypto", "\tstock", "\tetf", "\tfuture"))]
    if sum(line.endswith("\tcrypto") for line in lines) < 5:
        raise RuntimeError("crypto catalog is empty")
    if not any(line.endswith("\tstock") for line in lines):
        raise RuntimeError("stock catalog is empty")
    if not any(line.endswith("\tetf") for line in lines):
        raise RuntimeError("etf catalog is empty")
    if not any(line.endswith("\tfuture") for line in lines):
        raise RuntimeError("futures catalog is empty")
    catalog = "\n".join(lines) + "\n"
    live = (web / "live.js").read_text(encoding="utf-8")
    engine = (web / "engine.js").read_text(encoding="utf-8")
    study = (web / "study.js").read_text(encoding="utf-8")
    frames = (web / "frames.js").read_text(encoding="utf-8")
    booster = (web / "booster.js").read_text(encoding="utf-8")
    desk_engine = (web / "desk_tools_engine.js").read_text(encoding="utf-8")
    first_principles = (web / "first_principles_engine.js").read_text(encoding="utf-8")
    quant_guard = (web / "future_proof_quant_guard.js").read_text(encoding="utf-8")
    master_elite = (
        (web / "master_elite_engine.js").read_text(encoding="utf-8")
        if (web / "master_elite_engine.js").exists()
        else ""
    )
    aegis9 = (
        (web / "aegis9_green_signals.js").read_text(encoding="utf-8")
        if (web / "aegis9_green_signals.js").exists()
        else ""
    )
    quant_bridge = (web / "quant_bridge.js").read_text(encoding="utf-8")
    daily_ledger = (
        (web / "daily_trade_ledger.js").read_text(encoding="utf-8")
        if (web / "daily_trade_ledger.js").exists()
        else ""
    )
    about_fire = (
        (web / "about_to_fire_radar.js").read_text(encoding="utf-8")
        if (web / "about_to_fire_radar.js").exists()
        else ""
    )
    desk_panel = (web / "desk_tools_panel.js").read_text(encoding="utf-8")
    app = (web / "app.js").read_text(encoding="utf-8")

    import re as _re

    def inline(page: str, name: str, body: str) -> str:
        block = "<script>\n" + body + "\n</script>"
        # Accept cache-bust query strings: app.js?v=11041. Use a callable so JS backslashes are literal.
        pattern = _re.compile(rf'<script\s+src="(?:/?{_re.escape(name)})(?:\?[^"]*)?"\s*></script>')
        return pattern.sub(lambda _m: block, page, count=1)

    html = inline(html, "live.js", live)
    catalog_script = "<script>globalThis.PAPER_CATALOG = " + json.dumps(catalog) + ";</script>\n"
    engine_block = catalog_script + "<script>\n" + engine + "\n</script>"
    engine_pattern = _re.compile(r'<script\s+src="(?:/?engine\.js)(?:\?[^"]*)?"\s*></script>')
    html = engine_pattern.sub(lambda _m: engine_block, html, count=1)
    html = inline(html, "study.js", study)
    html = inline(html, "frames.js", frames)
    fibs = (web / "fibs.js").read_text(encoding="utf-8") if (web / "fibs.js").exists() else ""
    if fibs:
        html = inline(html, "fibs.js", fibs)
    spike_engine = (web / "volume_spike_engine.js").read_text(encoding="utf-8")
    spike_ui = (web / "volume_spike_ui.js").read_text(encoding="utf-8")
    html = inline(html, "volume_spike_engine.js", spike_engine)
    html = inline(html, "volume_spike_ui.js", spike_ui)
    range_engine = (web / "range_print_engine.js").read_text(encoding="utf-8")
    range_ui = (web / "range_print_ui.js").read_text(encoding="utf-8")
    html = inline(html, "range_print_engine.js", range_engine)
    html = inline(html, "range_print_ui.js", range_ui)
    f401k = (web / "f401k.js").read_text(encoding="utf-8")
    options_desk = (web / "options_desk.js").read_text(encoding="utf-8")
    master_finance = (web / "master_finance_ui.js").read_text(encoding="utf-8")
    html = inline(html, "f401k.js", f401k)
    html = inline(html, "options_desk.js", options_desk)
    html = inline(html, "master_finance_ui.js", master_finance)
    html = inline(html, "booster.js", booster)
    html = inline(html, "desk_tools_engine.js", desk_engine)
    html = inline(html, "first_principles_engine.js", first_principles)
    html = inline(html, "future_proof_quant_guard.js", quant_guard)
    if master_elite:
        html = inline(html, "master_elite_engine.js", master_elite)
    if aegis9:
        html = inline(html, "aegis9_green_signals.js", aegis9)
    html = inline(html, "quant_bridge.js", quant_bridge)
    if daily_ledger:
        html = inline(html, "daily_trade_ledger.js", daily_ledger)
    if about_fire:
        html = inline(html, "about_to_fire_radar.js", about_fire)
    html = inline(html, "desk_tools_panel.js", desk_panel)
    options_tools = (web / "options_tools.js").read_text(encoding="utf-8")
    html = inline(html, "options_tools.js", options_tools)
    alerts_ui = (web / "alerts_ui.js").read_text(encoding="utf-8")
    html = inline(html, "alerts_ui.js", alerts_ui)
    html = inline(html, "app.js", app)
    ext_js = "\n".join(
        "try {\n" + item.read_text(encoding="utf-8") + "\n} catch (error) { console.error(error); }"
        for item in sorted(web.glob("ext_*.js"))
    )
    ext_css = "\n".join(item.read_text(encoding="utf-8") for item in sorted(web.glob("ext_*.css")))
    html = inline(html, "ext_bundle.js", ext_js)
    html = html.replace('<link rel="stylesheet" href="ext_bundle.css">', "<style>\n" + ext_css + "\n</style>")
    html = phone_schwab_off(html)
    for name in (
        "live.js",
        "engine.js",
        "study.js",
        "frames.js",
        "volume_spike_engine.js",
        "volume_spike_ui.js",
        "range_print_engine.js",
        "range_print_ui.js",
        "f401k.js",
        "options_desk.js",
        "master_finance_ui.js",
        "booster.js",
        "desk_tools_engine.js",
        "first_principles_engine.js",
        "future_proof_quant_guard.js",
        "master_elite_engine.js",
        "aegis9_green_signals.js",
        "quant_bridge.js",
        "daily_trade_ledger.js",
        "about_to_fire_radar.js",
        "desk_tools_panel.js",
        "options_tools.js",
        "alerts_ui.js",
        "app.js",
        "app.css",
    ):
        if name in (
            "master_elite_engine.js",
            "aegis9_green_signals.js",
            "daily_trade_ledger.js",
            "about_to_fire_radar.js",
        ) and not (web / name).exists():
            continue
        if _re.search(rf'(?:src|href)="/?{_re.escape(name)}(?:\?[^"]*)?"', html):
            raise RuntimeError(f"{name} was not inlined")
    folder = ROOT / "iphone"
    folder.mkdir(exist_ok=True)
    out = folder / "PaperTrader.html"
    out.write_text(html, encoding="utf-8")
    (folder / "index.html").write_text(html, encoding="utf-8")
    (folder / "icon.png").write_bytes((web / "icon.png").read_bytes())
    (folder / "manifest.webmanifest").write_text((web / "manifest.webmanifest").read_text(encoding="utf-8"), encoding="utf-8")
    note = folder / "README.txt"
    note.write_text(
        "\n".join(
            [
                "Paper Trader on a phone or tablet",
                "",
                "1. On iPhone, open the Paper Trader web address in Safari. Tap Share, then Add to Home Screen so the desk opens like an app and you stay signed in. A github.com link shows the file as code and does not run it.",
                "2. To keep a copy on the phone, save PaperTrader.html. If it arrives as a text file, rename it to PaperTrader.html.",
                "3. Open the Files app, tap the Share button on PaperTrader.html, then tap Edge.",
                "4. On Android or another phone or tablet, open Files or Downloads, tap PaperTrader.html, choose Open with, then tap Edge.",
                "5. The desk runs in Edge or Safari. The chart, the fear and greed clock, and the Daily scan use live quotes. Crypto uses the exchanges. Stocks, ETFs, and futures use the public quote feed. The Type choice stays on Stocks, ETFs, Futures, or Crypto. If a quote does not answer, that error is written on the chart and the page does not invent a price.",
                "6. Nothing is sent to a broker. This desk is not an app-store app. The page cannot switch to Edge by itself.",
                "",
                "The computer copy is started with Start-Paper-Trader.bat and opens in Microsoft Edge on 127.0.0.1.",
                "That computer keeps scoring after the Paper Trader window closes. It runs while the computer is on and you are signed in. Starting it at sign-in is optional, under Windows extras in the computer's Safe check.",
                "",
            ]
        ),
        encoding="utf-8",
    )
    return out


if __name__ == "__main__":
    path = build()
    print(path, path.stat().st_size)
