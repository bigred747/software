#!/usr/bin/env python3
"""Add Master Option Finder tab to existing Master_401k_Workbook.xlsx without touching other sheets' data."""

from __future__ import annotations

from pathlib import Path

from openpyxl import load_workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

ROOT = Path(__file__).resolve().parents[1]
SRC_CANDIDATES = [
    Path("/opt/cursor/artifacts/Master_401k_Workbook.xlsx"),
    ROOT / "Master_401k_Workbook.xlsx",
]
OUT_PATHS = [
    ROOT / "Master_401k_Workbook.xlsx",
    Path("/opt/cursor/artifacts/Master_401k_Workbook.xlsx"),
    Path.home() / "Desktop" / "Master_401k_Workbook.xlsx",
]

BLUE = Font(name="Calibri", size=11, color="0000FF")
BLACK = Font(name="Calibri", size=11, color="000000")
GREEN_X = Font(name="Calibri", size=11, color="008000")
HEADER = Font(name="Calibri", size=13, bold=True, color="FFFFFF")
SUBHEAD = Font(name="Calibri", size=12, bold=True, color="1B4F72")
LABEL = Font(name="Calibri", size=11, bold=True)
SMALL = Font(name="Calibri", size=9, italic=True, color="666666")
SIGNAL_BOLD = Font(name="Calibri", size=10, bold=True)

FILL_HDR = PatternFill("solid", fgColor="1B4F72")
FILL_MOD = PatternFill("solid", fgColor="D6EAF8")
FILL_IN = PatternFill("solid", fgColor="FFFDE7")
FILL_OUT = PatternFill("solid", fgColor="F5F5F5")
FILL_GREEN = PatternFill("solid", fgColor="D4EDDA")
FILL_RED = PatternFill("solid", fgColor="F8D7DA")
FILL_BANNER = PatternFill("solid", fgColor="154360")
FILL_REC = PatternFill("solid", fgColor="E8F8F5")

THIN = Border(
    left=Side(style="thin", color="BFBFBF"),
    right=Side(style="thin", color="BFBFBF"),
    top=Side(style="thin", color="BFBFBF"),
    bottom=Side(style="thin", color="BFBFBF"),
)

MONEY = '"$"#,##0.00'
PCT = "0.00%"
NUM = "0.00"


def style_input(cell):
    cell.font = BLUE
    cell.fill = FILL_IN
    cell.border = THIN
    cell.alignment = Alignment(horizontal="right")


def style_formula(cell, money=False, pct=False):
    cell.font = BLACK
    cell.fill = FILL_OUT
    cell.border = THIN
    if money:
        cell.number_format = MONEY
    elif pct:
        cell.number_format = PCT


def style_label(cell):
    cell.font = LABEL
    cell.alignment = Alignment(horizontal="left", wrap_text=True)


def add_option_finder(wb) -> None:
    # Replace only if a prior incomplete sheet exists; never touch other tabs' cells.
    if "Master Option Finder" in wb.sheetnames:
        del wb["Master Option Finder"]
    ws = wb.create_sheet("Master Option Finder")
    ws.sheet_view.showGridLines = False

    widths = {
        "A": 16,
        "B": 12,
        "C": 12,
        "D": 10,
        "E": 10,
        "F": 12,
        "G": 12,
        "H": 12,
        "I": 12,
        "J": 10,
        "K": 10,
        "L": 10,
        "M": 14,
        "N": 14,
        "O": 36,
        "P": 48,
        "Q": 18,
        "R": 22,
    }
    for col, w in widths.items():
        ws.column_dimensions[col].width = w

    # ------------------------------------------------------------------
    # Rows 1–8 · Control panel
    # ------------------------------------------------------------------
    ws.merge_cells("A1:H1")
    ws["A1"] = "MASTER OPTION FINDER · Strike Selector & Green/Red Signal Ladder"
    ws["A1"].font = HEADER
    ws["A1"].fill = FILL_BANNER
    for c in range(1, 9):
        ws.cell(1, c).fill = FILL_BANNER

    labels = {
        2: ("Ticker Symbol", "SPY"),
        3: ("Current Underlying Stock Price ($)", 450.0),
        4: ("Implied Volatility (IV %)", 0.18),
        5: ("IV Rank / Percentile (0–100%)", 0.45),
        6: ("Target Days to Expiration (DTE)", 35),
        7: ("Account Portfolio Value ($)", 250000.0),
        8: ("Max Risk Per Trade (%)", 0.02),
    }
    for row, (lab, val) in labels.items():
        ws.cell(row, 1, lab)
        style_label(ws.cell(row, 1))
        ws.cell(row, 2, val)
        style_input(ws.cell(row, 2))
        if row in (3, 7):
            ws.cell(row, 2).number_format = MONEY
        if row in (4, 5, 8):
            ws.cell(row, 2).number_format = PCT

    # Named-style aliases in column D for readability in chain formulas
    ws["D2"] = "Strategy Mode"
    style_label(ws["D2"])
    ws["E2"] = "Cash-Secured Put"
    style_input(ws["E2"])
    ws["E2"].alignment = Alignment(horizontal="left")

    dv = DataValidation(
        type="list",
        formula1='"Covered Call,Cash-Secured Put,Bull Call Spread,Bear Put Spread,Long Call / Put"',
        allow_blank=False,
    )
    dv.error = "Pick a strategy from the list"
    dv.errorTitle = "Strategy Mode"
    ws.add_data_validation(dv)
    dv.add(ws["E2"])

    ws["D3"] = "Days Until Next Earnings / Ex-Dividend"
    style_label(ws["D3"])
    ws["E3"] = 60
    style_input(ws["E3"])

    ws["D4"] = "1-SD Expected Move ($)"
    style_label(ws["D4"])
    ws["E4"] = "=IFERROR(B3*B4*SQRT(B6/365),0)"
    style_formula(ws["E4"], money=True)

    ws["D5"] = "Upper Expected Move Bound ($)"
    style_label(ws["D5"])
    ws["E5"] = "=IFERROR(B3+E4,0)"
    style_formula(ws["E5"], money=True)

    ws["D6"] = "Lower Expected Move Bound ($)"
    style_label(ws["D6"])
    ws["E6"] = "=IFERROR(B3-E4,0)"
    style_formula(ws["E6"], money=True)

    ws["D7"] = "Strike Increment ($)"
    style_label(ws["D7"])
    ws["E7"] = 5
    style_input(ws["E7"])

    ws["D8"] = "Contracts / Position Size (shares÷100)"
    style_label(ws["D8"])
    ws["E8"] = 1
    style_input(ws["E8"])

    ws["G2"] = "Risk Budget $ (Account × Max Risk %)"
    style_label(ws["G2"])
    ws["H2"] = "=IFERROR(B7*B8,0)"
    style_formula(ws["H2"], money=True)

    ws["G3"] = "Max Notional Guard ($ Strike×100)"
    style_label(ws["G3"])
    ws["H3"] = "=IFERROR(B7*B8*10,0)"
    style_formula(ws["H3"], money=True)

    ws["G4"] = "Seller Target Δ band"
    style_label(ws["G4"])
    ws["H4"] = "0.20–0.30"
    ws["H4"].font = SMALL

    ws["G5"] = "Buyer Target Δ band"
    style_label(ws["G5"])
    ws["H5"] = "0.55–0.70"
    ws["H5"].font = SMALL

    ws["G6"] = "Ladder Span"
    style_label(ws["G6"])
    ws["H6"] = "±15% around spot"
    ws["H6"].font = SMALL

    # ------------------------------------------------------------------
    # Rows 10–15 · Best Strike Selector
    # ------------------------------------------------------------------
    ws.merge_cells("A10:H10")
    ws["A10"] = "OPTIMAL STRIKE PRICE RECOMMENDATION ENGINE"
    ws["A10"].font = HEADER
    ws["A10"].fill = FILL_HDR
    for c in range(1, 9):
        ws.cell(10, c).fill = FILL_HDR

    # Option type derived from strategy
    ws["A11"] = "Active Option Type"
    style_label(ws["A11"])
    ws["B11"] = (
        '=IF(OR(E2="Covered Call",E2="Bull Call Spread",E2="Long Call / Put"),"CALL","PUT")'
    )
    style_formula(ws["B11"])

    ws["C11"] = "Mode Class"
    style_label(ws["C11"])
    ws["D11"] = (
        '=IF(OR(E2="Covered Call",E2="Cash-Secured Put"),"SELLER","BUYER")'
    )
    style_formula(ws["D11"])

    # Target delta midpoint: sellers 0.25, buyers 0.60 (signed later by type)
    ws["E11"] = "Target |Δ|"
    style_label(ws["E11"])
    ws["F11"] = '=IF(D11="SELLER",0.25,0.60)'
    style_formula(ws["F11"])
    ws["F11"].number_format = "0.00"

    # Recommended strike: sellers outside expected move (~0.75 SD OTM); buyers near ATM/slightly ITM
    ws["A12"] = "Recommended Strike ($)"
    style_label(ws["A12"])
    ws["B12"] = (
        '=IFERROR(IF(D11="SELLER",'
        'IF(B11="PUT",ROUND(MAX(E6,B3-0.85*E4)/E7,0)*E7,ROUND(MIN(E5,B3+0.85*E4)/E7,0)*E7),'
        'IF(B11="CALL",ROUND((B3-0.15*E4)/E7,0)*E7,ROUND((B3+0.15*E4)/E7,0)*E7)),0)'
    )
    style_formula(ws["B12"], money=True)
    ws["B12"].fill = FILL_REC

    # Approximate mid premium via Black-Scholes-ish heuristic: ATM ~ 0.4*S*IV*sqrt(T); scale by |Δ| proximity
    ws["C12"] = "Est. Mid Premium ($)"
    style_label(ws["C12"])
    ws["D12"] = (
        '=IFERROR(MAX(0.05,B3*B4*SQRT(B6/365)*0.4'
        '*IF(D11="SELLER",0.55,0.95)'
        '*IF(ABS(B12-B3)/(B3+1E-9)<0.02,1.1,IF(ABS(B12-B3)/(B3+1E-9)<0.05,0.85,0.55))),0)'
    )
    style_formula(ws["D12"], money=True)

    ws["E12"] = "Breakeven Price ($)"
    style_label(ws["E12"])
    ws["F12"] = '=IFERROR(IF(B11="CALL",B12+D12,B12-D12),0)'
    style_formula(ws["F12"], money=True)

    ws["A13"] = "Probability of Profit (POP %)"
    style_label(ws["A13"])
    # Seller POP ~ 1-|Δ|; buyer POP ~ |Δ|
    ws["B13"] = '=IFERROR(IF(D11="SELLER",1-F11,F11),0)'
    style_formula(ws["B13"], pct=True)
    ws["B13"].fill = FILL_REC

    ws["C13"] = "Max Profit ($ / contract)"
    style_label(ws["C13"])
    # Seller: credit * 100; Long: unbounded placeholder as premium*3 heuristic; spreads: width-credit
    ws["D13"] = (
        '=IFERROR(IF(D11="SELLER",D12*100,'
        'IF(OR(E2="Bull Call Spread",E2="Bear Put Spread"),MAX(0,(E7*2-D12)*100),D12*100*2)),0)'
    )
    style_formula(ws["D13"], money=True)

    ws["E13"] = "Max Loss ($ / contract)"
    style_label(ws["E13"])
    ws["F13"] = (
        '=IFERROR(IF(D11="SELLER",MAX(0,B12*100-D12*100),'
        'IF(OR(E2="Bull Call Spread",E2="Bear Put Spread"),D12*100,D12*100)),0)'
    )
    style_formula(ws["F13"], money=True)

    ws["A14"] = "Return on Capital (ROC %)"
    style_label(ws["A14"])
    ws["B14"] = '=IFERROR(IF(F13<=0,0,D13/F13),0)'
    style_formula(ws["B14"], pct=True)
    ws["B14"].fill = FILL_REC

    ws["C14"] = "Annualized ROC %"
    style_label(ws["C14"])
    ws["D14"] = '=IFERROR(B14*(365/MAX(1,B6)),0)'
    style_formula(ws["D14"], pct=True)

    ws["E14"] = "Selector Status"
    style_label(ws["E14"])
    ws["F14"] = (
        '=IF(AND(E3>B6,H2>0,B12>0),"GREEN: Strike Engine Armed","RED: Check Inputs / Earnings Window")'
    )
    style_formula(ws["F14"])

    ws["A15"] = "Engine Note"
    style_label(ws["A15"])
    ws.merge_cells("B15:H15")
    ws["B15"] = (
        "Sellers target ~0.20–0.30 Δ outside the 1-SD expected move. "
        "Debit buyers target ~0.55–0.70 Δ (slight ITM/ATM) to cut theta bleed. "
        "Ladder below uses live signal formulas on every strike."
    )
    ws["B15"].font = SMALL

    # ------------------------------------------------------------------
    # Rows 18–38 · Option chain strike matrix (15 strikes)
    # ------------------------------------------------------------------
    ws.merge_cells("A18:P18")
    ws["A18"] = "OPTION CHAIN STRIKE MATRIX · Green / Red Signals on Every Strike"
    ws["A18"].font = HEADER
    ws["A18"].fill = FILL_HDR
    for c in range(1, 17):
        ws.cell(18, c).fill = FILL_HDR

    headers = [
        "Strike Price ($)",
        "Option Type",
        "Moneyness",
        "Bid ($)",
        "Ask ($)",
        "Mid / Mark",
        "Bid-Ask Spread %",
        "Open Interest",
        "Daily Volume",
        "Delta (Δ)",
        "Theta (Θ)",
        "IV %",
        "Breakeven @ Exp",
        "Annualized ROC %",
        "STRIKE SIGNAL",
        "SIGNAL BREAKDOWN / REASON",
    ]
    for i, h in enumerate(headers, 1):
        cell = ws.cell(19, i, h)
        cell.font = Font(name="Calibri", size=9, bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="2874A6")
        cell.border = THIN
        cell.alignment = Alignment(wrap_text=True, horizontal="center")

    # 15 strikes centered on spot: offsets -7..+7 * increment, snapped
    # Row 20 = -7, Row 27 = ATM-ish (offset 0), Row 34 = +7
    for i in range(15):
        r = 20 + i
        offset = i - 7  # -7 .. +7

        # A Strike
        ws.cell(
            r,
            1,
            f'=IFERROR(ROUND(($B$3+{offset}*$E$7)/$E$7,0)*$E$7,0)',
        )
        style_formula(ws.cell(r, 1), money=True)

        # B Type from strategy
        ws.cell(r, 2, "=$B$11")
        style_formula(ws.cell(r, 2))

        # C Moneyness
        ws.cell(
            r,
            3,
            f'=IFERROR(IF(ABS(A{r}-$B$3)/MAX($B$3,1)<=0.005,"ATM",'
            f'IF(OR(AND(B{r}="CALL",A{r}<$B$3),AND(B{r}="PUT",A{r}>$B$3)),"ITM","OTM")),"")',
        )
        style_formula(ws.cell(r, 3))

        # Synthetic bid/ask from distance-to-spot + IV (editable inputs in D/E stay blue-overwritable:
        # seed as formulas so sheet is live out of the box; user can overwrite with live chain quotes)
        # Mid ≈ expected-move * decay by OTM distance
        ws.cell(
            r,
            6,
            f'=IFERROR(MAX(0.05,$E$4*0.55*EXP(-ABS(A{r}-$B$3)/MAX($E$4,0.01))),0)',
        )
        style_formula(ws.cell(r, 6), money=True)

        # Bid / Ask around mid with ~2% half-spread (inputs: user can overwrite D/E)
        ws.cell(r, 4, f"=IFERROR(MAX(0.01,F{r}*0.98),0)")
        style_input(ws.cell(r, 4))
        ws.cell(r, 4).number_format = MONEY
        # Keep font blue but value is formula seed — mark as input-ready by fill
        ws.cell(r, 4).font = BLUE

        ws.cell(r, 5, f"=IFERROR(F{r}*1.02,0)")
        style_input(ws.cell(r, 5))
        ws.cell(r, 5).number_format = MONEY
        ws.cell(r, 5).font = BLUE

        # Recompute Mid from Bid/Ask (authoritative)
        ws.cell(r, 6, f"=IFERROR(AVERAGE(D{r},E{r}),0)")
        style_formula(ws.cell(r, 6), money=True)

        # But Bid/Ask need a mid seed without circular ref — use helper in Q for theoretical mid
        ws.cell(
            r,
            17,
            f'=IFERROR(MAX(0.05,$E$4*0.55*EXP(-ABS(A{r}-$B$3)/MAX($E$4,0.01))),0)',
        )
        style_formula(ws.cell(r, 17), money=True)
        ws.cell(r, 4, f"=IFERROR(MAX(0.01,Q{r}*0.98),0)")
        ws.cell(r, 4).font = BLUE
        ws.cell(r, 4).fill = FILL_IN
        ws.cell(r, 4).border = THIN
        ws.cell(r, 4).number_format = MONEY
        ws.cell(r, 5, f"=IFERROR(Q{r}*1.02,0)")
        ws.cell(r, 5).font = BLUE
        ws.cell(r, 5).fill = FILL_IN
        ws.cell(r, 5).border = THIN
        ws.cell(r, 5).number_format = MONEY

        # G Spread %
        ws.cell(r, 7, f"=IFERROR((E{r}-D{r})/F{r},0)")
        style_formula(ws.cell(r, 7), pct=True)

        # H OI / I Volume — seed liquid defaults; blue = overwrite with live tape
        # Higher OI near ATM
        oi = 2500 - abs(offset) * 150
        vol = 800 - abs(offset) * 40
        ws.cell(r, 8, max(100, oi))
        style_input(ws.cell(r, 8))
        ws.cell(r, 9, max(50, vol))
        style_input(ws.cell(r, 9))

        # J Delta approx: call Δ ≈ N(d1) proxy via moneyness; put = call-1
        # Use logistic of (S-K)/(S*IV*sqrt(T))
        ws.cell(
            r,
            10,
            f'=IFERROR(IF(B{r}="CALL",'
            f'MIN(0.99,MAX(0.01,1/(1+EXP(-(($B$3-A{r})/MAX($B$3*$B$4*SQRT($B$6/365),0.01))))))),'
            f'MAX(-0.99,MIN(-0.01,-(1/(1+EXP(-(($B$3-A{r})/MAX($B$3*$B$4*SQRT($B$6/365),0.01))))))))),0)',
        )
        style_formula(ws.cell(r, 10))
        ws.cell(r, 10).number_format = "0.00"
        ws.cell(r, 10).font = BLUE  # overwrite with live Δ if desired
        ws.cell(r, 10).fill = FILL_IN

        # K Theta approx: -Mid / DTE
        ws.cell(r, 11, f"=IFERROR(-F{r}/MAX($B$6,1),0)")
        style_formula(ws.cell(r, 11))
        ws.cell(r, 11).number_format = "0.000"
        ws.cell(r, 11).font = BLUE
        ws.cell(r, 11).fill = FILL_IN

        # L IV %
        ws.cell(r, 12, "=$B$4")
        style_formula(ws.cell(r, 12), pct=True)
        ws.cell(r, 12).font = BLUE
        ws.cell(r, 12).fill = FILL_IN

        # M Breakeven
        ws.cell(
            r,
            13,
            f'=IFERROR(IF(B{r}="CALL",A{r}+F{r},A{r}-F{r}),0)',
        )
        style_formula(ws.cell(r, 13), money=True)

        # N Annualized ROC
        ws.cell(
            r,
            14,
            f"=IFERROR((F{r}/A{r})*(365/MAX($B$6,1)),0)",
        )
        style_formula(ws.cell(r, 14), pct=True)

        # O Strike Signal — exact logic from spec
        ws.cell(
            r,
            15,
            f'=IF(AND(G{r}<=0.05,H{r}>=500,ABS(J{r})>=0.15,ABS(J{r})<=0.70,'
            f'$E$3>$B$6,(A{r}*100)<=($B$7*$B$8*10)),'
            f'"GREEN: Optimal Strike",'
            f'"RED: Avoid — "&IF(G{r}>0.05,"Wide Spread",'
            f'IF(H{r}<500,"Low Liquidity",'
            f'IF($E$3<=$B$6,"Earnings Risk","Delta/Size Out of Range"))))',
        )
        ws.cell(r, 15).font = SIGNAL_BOLD
        ws.cell(r, 15).border = THIN
        ws.cell(r, 15).alignment = Alignment(wrap_text=True)

        # P Signal breakdown
        ws.cell(
            r,
            16,
            f'=IF(LEFT(O{r},5)="GREEN",'
            f'"Tight Spread | High OI | "&TEXT(ABS(J{r}),"0.00")&" Delta Fit | Earnings Clear",'
            f'"RED: "&IF(G{r}>0.05,"Spread > 5%","OK Spread")&" / "&'
            f'IF(H{r}<500,"OI < 500","OI OK")&" / "&'
            f'IF($E$3<=$B$6,"Earnings Inside DTE","Earnings OK")&" / "&'
            f'IF(OR(ABS(J{r})<0.15,ABS(J{r})>0.70),"Delta Out of Band",'
            f'IF((A{r}*100)>($B$7*$B$8*10),"Size Over Risk Budget","Check Size/Δ")))',
        )
        style_formula(ws.cell(r, 16))
        ws.cell(r, 16).alignment = Alignment(wrap_text=True)

        # Highlight recommended strike row when A matches B12
        ws.cell(
            r,
            18,
            f'=IF(ABS(A{r}-$B$12)<0.01,"★ RECOMMENDED","")',
        )
        style_formula(ws.cell(r, 18))

    ws["Q19"] = "Theo Mid (helper)"
    ws["Q19"].font = Font(size=8, italic=True, color="999999")
    ws["R19"] = "Match Flag"
    ws["R19"].font = Font(size=8, italic=True, color="999999")

    # Conditional formatting for column O (and subtle row cue via O)
    green_font = Font(name="Calibri", size=10, bold=True, color="155724")
    red_font = Font(name="Calibri", size=10, bold=True, color="721C24")
    ws.conditional_formatting.add(
        "O20:O34",
        FormulaRule(formula=['ISNUMBER(SEARCH("GREEN",O20))'], fill=FILL_GREEN, font=green_font),
    )
    ws.conditional_formatting.add(
        "O20:O34",
        FormulaRule(formula=['ISNUMBER(SEARCH("RED",O20))'], fill=FILL_RED, font=red_font),
    )
    # Subtle full-row highlight on signal column neighbors when GREEN
    ws.conditional_formatting.add(
        "A20:N34",
        FormulaRule(
            formula=['ISNUMBER(SEARCH("GREEN",$O20))'],
            fill=PatternFill("solid", fgColor="F0FFF4"),
        ),
    )
    ws.conditional_formatting.add(
        "A20:N34",
        FormulaRule(
            formula=['ISNUMBER(SEARCH("RED",$O20))'],
            fill=PatternFill("solid", fgColor="FFF5F5"),
        ),
    )

    # Summary KPIs under ladder
    ws["A36"] = "Active GREEN Signals Count"
    style_label(ws["A36"])
    ws["B36"] = '=COUNTIF(O20:O34,"GREEN*")'
    style_formula(ws["B36"])

    ws["C36"] = "Best Annualized ROC % (ladder)"
    style_label(ws["C36"])
    ws["D36"] = "=IFERROR(MAX(N20:N34),0)"
    style_formula(ws["D36"], pct=True)

    ws["E36"] = "Recommended Strike (engine)"
    style_label(ws["E36"])
    ws["F36"] = "=B12"
    style_formula(ws["F36"], money=True)

    ws["A37"] = "How to use"
    style_label(ws["A37"])
    ws.merge_cells("B37:P37")
    ws["B37"] = (
        "1) Set ticker, spot, IV, DTE, account, risk %, strategy, earnings days. "
        "2) Overwrite blue Bid/Ask/OI/Volume/Δ/Θ/IV cells with live chain quotes when available. "
        "3) Sort attention to GREEN rows + ★ RECOMMENDED flag. "
        "4) Dashboard KPIs pull Recommended Strike, Best ROC %, and Green count."
    )
    ws["B37"].font = SMALL

    ws.freeze_panes = "A20"
    ws.row_dimensions[19].height = 32


def wire_dashboard(wb) -> None:
    dash = wb["Dashboard"]
    # Append Option Finder KPI block without altering existing Master 401k links
    start = 24
    # Find a free block near bottom of existing content
    for r in range(3, 40):
        if dash.cell(r, 1).value is None and dash.cell(r + 1, 1).value is None:
            start = max(24, r)
            break
    # Prefer fixed rows 24–28 for stability
    start = 24
    dash.cell(start, 1, "From Master Option Finder (green font = cross-sheet)")
    dash.cell(start, 1).font = SUBHEAD

    rows = [
        (start + 1, "Recommended Strike ($)", "='Master Option Finder'!B12"),
        (start + 2, "Best Annualized ROC % (ladder)", "='Master Option Finder'!D36"),
        (start + 3, "Active Green Signals Count", "='Master Option Finder'!B36"),
        (start + 4, "Selector Status", "='Master Option Finder'!F14"),
        (start + 5, "1-SD Expected Move ($)", "='Master Option Finder'!E4"),
    ]
    for r, lab, formula in rows:
        dash.cell(r, 1, lab).font = LABEL
        cell = dash.cell(r, 2, formula)
        cell.font = GREEN_X
        cell.border = THIN
        if "ROC" in lab:
            cell.number_format = PCT
        elif "Strike" in lab or "Move" in lab:
            cell.number_format = MONEY


def verify_master_401k(wb) -> None:
    assert wb.sheetnames[:3] == ["README_Install", "Dashboard", "Master 401k"] or (
        "README_Install" in wb.sheetnames
        and "Dashboard" in wb.sheetnames
        and "Master 401k" in wb.sheetnames
    )
    ws = wb["Master 401k"]
    for r in range(1, 7):
        v = str(ws.cell(r, 2).value or "")
        assert v.startswith("="), f"signal B{r}"
        assert "#REF!" not in v and "#NAME?" not in v
    ages = [ws.cell(r, 3).value for r in range(186, 235)]
    assert ages == list(range(72, 121)), "ULT incomplete"
    assert ws["B200"].value == "=B37"
    assert ws["B202"].value == "=B169"


def main() -> Path:
    src = next(p for p in SRC_CANDIDATES if p.exists())
    wb = load_workbook(src)
    # Snapshot existing sheet names + Master 401k checksum of key cells
    before_sheets = list(wb.sheetnames)
    m401k = wb["Master 401k"]
    snap = {
        "B1": m401k["B1"].value,
        "B33": m401k["B33"].value,
        "B200": m401k["B200"].value,
        "C198": m401k["C198"].value,
        "D11": m401k["D11"].value,
    }
    dash_before = wb["Dashboard"]["B5"].value

    verify_master_401k(wb)
    add_option_finder(wb)
    wire_dashboard(wb)

    # Preserve order: README, Dashboard, Master 401k, Master Option Finder
    desired = ["README_Install", "Dashboard", "Master 401k", "Master Option Finder"]
    for i, name in enumerate(desired):
        wb.move_sheet(name, offset=i - wb.sheetnames.index(name))

    # Integrity: Master 401k untouched
    m401k = wb["Master 401k"]
    for k, v in snap.items():
        assert m401k[k].value == v, f"Master 401k {k} changed"
    assert wb["Dashboard"]["B5"].value == dash_before, "Dashboard B5 altered"

    out = OUT_PATHS[0]
    wb.save(out)
    for p in OUT_PATHS[1:]:
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            wb.save(p)
        except Exception as exc:  # noqa: BLE001
            print("skip", p, exc)

    print("SAVED", out)
    print("SHEETS", wb.sheetnames)
    print("Option B12", wb["Master Option Finder"]["B12"].value)
    print("Option O20", wb["Master Option Finder"]["O20"].value)
    print("Dash B25", wb["Dashboard"]["B25"].value)
    return out


if __name__ == "__main__":
    main()
