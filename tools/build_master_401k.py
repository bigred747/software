#!/usr/bin/env python3
"""Build standalone Master 401k workbook (self-contained tab + Dashboard KPI links)."""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

OUT_DIR = Path(__file__).resolve().parents[1]
DESKTOP = Path.home() / "Desktop"
ARTIFACTS = Path("/opt/cursor/artifacts")

BLUE = Font(name="Calibri", size=11, color="0000FF")  # inputs
BLACK = Font(name="Calibri", size=11, color="000000")
GREEN_X = Font(name="Calibri", size=11, color="008000")  # cross-sheet
HEADER = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
SUBHEAD = Font(name="Calibri", size=12, bold=True, color="1B4F72")
LABEL = Font(name="Calibri", size=11, bold=True)
SMALL = Font(name="Calibri", size=9, italic=True, color="666666")
SIGNAL = Font(name="Calibri", size=11, bold=True)

FILL_HDR = PatternFill("solid", fgColor="1B4F72")
FILL_MOD = PatternFill("solid", fgColor="D6EAF8")
FILL_IN = PatternFill("solid", fgColor="FFFDE7")
FILL_OUT = PatternFill("solid", fgColor="F5F5F5")
FILL_GREEN = PatternFill("solid", fgColor="D4EDDA")
FILL_RED = PatternFill("solid", fgColor="F8D7DA")
FILL_AMBER = PatternFill("solid", fgColor="FFF3CD")
FILL_BANNER = PatternFill("solid", fgColor="154360")

THIN = Border(
    left=Side(style="thin", color="BFBFBF"),
    right=Side(style="thin", color="BFBFBF"),
    top=Side(style="thin", color="BFBFBF"),
    bottom=Side(style="thin", color="BFBFBF"),
)

MONEY = '"$"#,##0.00'
PCT = "0.00%"
NUM = "#,##0.00"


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


def section(ws, row, title, cols=8):
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=cols)
    c = ws.cell(row, 1, title)
    c.font = HEADER
    c.fill = FILL_HDR
    c.alignment = Alignment(horizontal="left", vertical="center")
    for col in range(1, cols + 1):
        ws.cell(row, col).fill = FILL_HDR
    ws.row_dimensions[row].height = 22


def build() -> Path:
    wb = Workbook()

    # ------------------------------------------------------------------
    # Sheet: Master 401k
    # ------------------------------------------------------------------
    ws = wb.active
    ws.title = "Master 401k"
    ws.sheet_view.showGridLines = False

    for col, width in {
        "A": 42,
        "B": 18,
        "C": 18,
        "D": 18,
        "E": 18,
        "F": 16,
        "G": 16,
        "H": 16,
        "I": 14,
        "J": 14,
        "K": 14,
        "L": 14,
        "M": 14,
    }.items():
        ws.column_dimensions[col].width = width

    # ========== PART 1: GREEN SIGNAL BANNER (Rows 1–6) ==========
    ws["A1"] = "1. IRS Elective Deferral Signal"
    ws["B1"] = '=IF(B61<=B33,"GREEN: Within IRS Deferral Limit","ALERT: Exceeds IRS Limit")'
    ws["A2"] = "2. Section 415(c) Total Cap Signal"
    ws["B2"] = '=IF(B62<=B34,"GREEN: Within Total Annual Additions Cap","ALERT: Exceeds 415(c) Cap")'
    ws["A3"] = "3. Employer Match Capture Signal"
    ws["B3"] = '=IF((B48+B49)>=B52,"GREEN: Full Employer Match Captured","WARNING: Leaving Match on Table")'
    ws["A4"] = "4. Paycheck Pacing (True-Up Protection) Signal"
    ws["B4"] = '=IF(B63*B17<=B64,"GREEN: Paced to Max Out on Final Paycheck","WARNING: Risk of Early Cap-Out")'
    ws["A5"] = "5. SECURE 2.0 Roth Catch-Up Signal"
    ws["B5"] = '=IF(AND(B10>=50,B15>B35,B65<1),"ALERT: Catch-Up Must Be 100% Roth","GREEN: Catch-Up Tax Bucket Compliant")'
    ws["A6"] = "6. Portfolio Allocation Signal"
    ws["B6"] = '=IF(ROUND(SUM(G88:G97),4)=1,"GREEN: Target Weights Equal 100%","ALERT: Target Weights Must Equal 100%")'

    ws.merge_cells("C1:H1")
    ws["C1"] = "Master 401k · All-Green when every B1:B6 starts with GREEN · Blue=inputs · Black=formulas · Green font=Dashboard links"
    ws["C1"].font = Font(name="Calibri", size=9, color="FFFFFF", italic=True)
    for col in range(3, 9):
        ws.cell(1, col).fill = FILL_BANNER

    for r in range(1, 7):
        style_label(ws.cell(r, 1))
        ws.cell(r, 2).font = SIGNAL
        ws.cell(r, 2).border = THIN
        ws.cell(r, 2).alignment = Alignment(wrap_text=True)
        ws.row_dimensions[r].height = 20
        # Conditional formatting
        ws.conditional_formatting.add(
            f"B{r}",
            FormulaRule(formula=[f'ISNUMBER(SEARCH("GREEN",B{r}))'], fill=FILL_GREEN, font=Font(color="155724", bold=True)),
        )
        ws.conditional_formatting.add(
            f"B{r}",
            FormulaRule(formula=[f'ISNUMBER(SEARCH("WARNING",B{r}))'], fill=FILL_AMBER, font=Font(color="856404", bold=True)),
        )
        ws.conditional_formatting.add(
            f"B{r}",
            FormulaRule(formula=[f'ISNUMBER(SEARCH("ALERT",B{r}))'], fill=FILL_RED, font=Font(color="721C24", bold=True)),
        )

    # ========== MODULE A: Profile & IRS Parameters (Row 8) ==========
    section(ws, 8, "MODULE A · Profile & IRS Statutory Parameters (Inputs & Reference)")

    ws["A9"] = "PROFILE INPUTS (blue)"
    ws["A9"].font = SUBHEAD
    ws["C9"] = "IRS REFERENCE TABLES"
    ws["C9"].font = SUBHEAD

    profile = [
        (10, "Current Age", 45, None),
        (11, "Birth Year", 1981, None),
        (12, "Target Retirement Age", 65, None),
        (13, "Active Tax Year (2026 or 2027)", 2026, None),
        (14, "Annual Gross Salary", 180000, MONEY),
        (15, "Prior-Year FICA Wages", 175000, MONEY),
        (16, "Pay Frequency (# / year)", 26, None),
        (17, "Remaining Paychecks in Year", 12, None),
        (18, "Current Traditional 401(k) Balance", 250000, MONEY),
        (19, "Current Roth 401(k) Balance", 75000, MONEY),
        (20, "Current After-Tax / Employer Match Balance", 40000, MONEY),
        (21, "Assumed Annual Return % (Base)", 0.07, PCT),
        (22, "Conservative Return %", 0.05, PCT),
        (23, "Aggressive Return %", 0.09, PCT),
        (24, "Inflation Rate %", 0.025, PCT),
        (25, "Scenario (1=Cons, 2=Base, 3=Agg)", 2, None),
        (26, "Safe Withdrawal Rate (SWR %)", 0.04, PCT),
        (27, "Eff. Fed+State Tax on Trad Withdrawals", 0.22, PCT),
        (28, "State of Residence Tax % (info)", 0.0, PCT),
    ]
    for row, label, val, fmt in profile:
        style_label(ws.cell(row, 1, label))
        ws.cell(row, 2, val)
        style_input(ws.cell(row, 2))
        if fmt:
            ws.cell(row, 2).number_format = fmt

    # Pay frequency validation
    dv_freq = DataValidation(type="list", formula1='"52,26,24,12"', allow_blank=False)
    ws.add_data_validation(dv_freq)
    dv_freq.add(ws["B16"])
    dv_year = DataValidation(type="list", formula1='"2026,2027"', allow_blank=False)
    ws.add_data_validation(dv_year)
    dv_year.add(ws["B13"])
    dv_scen = DataValidation(type="list", formula1='"1,2,3"', allow_blank=False)
    ws.add_data_validation(dv_scen)
    dv_scen.add(ws["B25"])

    # IRS limits table 2026 / 2027
    headers = ["Parameter", 2026, 2027]
    for i, h in enumerate(headers, 3):
        c = ws.cell(10, i, h)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="2874A6")
        c.border = THIN

    irs_rows = [
        (11, "Standard employee deferral", 24500, 25500),
        (12, "Age 50+ catch-up", 8000, 8500),
        (13, "Combined deferral age 50+", 32500, 34000),
        (14, "Ages 60–63 super catch-up", 11250, 11750),
        (15, "Combined deferral ages 60–63", 35750, 37250),
        (16, "Section 415(c) base cap", 72000, 75000),
        (17, "415(c) with age 50+ catch-up", 80000, 83500),
        (18, "415(c) with ages 60–63 super", 83250, 86750),
        (19, "Compensation cap", 360000, 375000),  # 2027 comp cap illustrative
        (20, "Roth catch-up FICA wage threshold", 150000, 150000),
    ]
    for row, label, y26, y27 in irs_rows:
        style_label(ws.cell(row, 3, label))
        ws.cell(row, 4, y26)
        ws.cell(row, 5, y27)
        style_formula(ws.cell(row, 4), money=True)
        style_formula(ws.cell(row, 5), money=True)
        # reference cells are hardcoded constants (not inputs) — use black
        ws.cell(row, 4).font = BLACK
        ws.cell(row, 5).font = BLACK
        ws.cell(row, 4).fill = FILL_OUT
        ws.cell(row, 5).fill = FILL_OUT

    ws["A30"] = "DYNAMIC IRS SELECTION (auto from Age + Active Tax Year)"
    ws["A30"].font = SUBHEAD

    ws["A31"] = "Catch-up tier (None / 50+ / 60-63)"
    # Super catch-up ages 60-63 inclusive
    ws["B31"] = '=IF(AND(B10>=60,B10<=63),"60-63",IF(B10>=50,"50+","None"))'
    style_formula(ws["B31"])

    ws["A32"] = "Limit column (2026→D / 2027→E)"
    ws["B32"] = '=IF(B13=2027,5,4)'
    style_formula(ws["B32"])

    ws["A33"] = "Applicable IRS Employee Deferral Limit"
    # INDEX of rows 11/13/15 based on tier, column B32
    ws["B33"] = (
        '=IFERROR(IF(B31="None",IF(B13=2027,E11,D11),'
        'IF(B31="50+",IF(B13=2027,E13,D13),IF(B13=2027,E15,D15))),0)'
    )
    style_formula(ws["B33"], money=True)

    ws["A34"] = "Applicable Section 415(c) Cap"
    ws["B34"] = (
        '=IFERROR(IF(B31="None",IF(B13=2027,E16,D16),'
        'IF(B31="50+",IF(B13=2027,E17,D17),IF(B13=2027,E18,D18))),0)'
    )
    style_formula(ws["B34"], money=True)

    ws["A35"] = "Applicable Roth Catch-Up Wage Threshold"
    ws["B35"] = "=IFERROR(IF(B13=2027,E20,D20),150000)"
    style_formula(ws["B35"], money=True)

    ws["A36"] = "Compensation Cap (for plan testing)"
    ws["B36"] = "=IFERROR(IF(B13=2027,E19,D19),0)"
    style_formula(ws["B36"], money=True)

    ws["A37"] = "Total Current Balance (all buckets)"
    ws["B37"] = "=IFERROR(B18+B19+B20,0)"
    style_formula(ws["B37"], money=True)

    ws["A38"] = "Selected Assumed Return %"
    ws["B38"] = "=IFERROR(IF(B25=1,B22,IF(B25=3,B23,B21)),B21)"
    style_formula(ws["B38"], pct=True)

    ws["A39"] = "RMD Start Age (SECURE 2.0)"
    ws["B39"] = '=IF(B11<=1950,72,IF(AND(B11>=1951,B11<=1959),73,75))'
    style_formula(ws["B39"])

    ws["C30"] = "Notes: Blue cells are inputs. Changing Age 49→50→61 updates B33 across $24,500 / $32,500 / $35,750 (2026)."
    ws["C30"].font = SMALL
    ws.merge_cells("C30:H30")

    # ========== MODULE B: Contribution Optimizer (Row 41) ==========
    section(ws, 41, "MODULE B · Contribution, Match & Paycheck Optimizer")

    ws["A42"] = "CONTRIBUTION INPUTS"
    ws["A42"].font = SUBHEAD
    ws["D42"] = "CALCULATED OUTPUTS"
    ws["D42"].font = SUBHEAD

    contrib_in = [
        (43, "Pre-Tax Contribution %", 0.06, PCT),
        (44, "Roth Contribution %", 0.04, PCT),
        (45, "After-Tax (Mega Backdoor) %", 0.0, PCT),
        (46, "Employer Match Formula % (flat on deferral)", 0.5, PCT),  # 50% match
        (47, "Employer Match Cap % of pay", 0.06, PCT),  # match on first 6%
        (48, "Employee Pre-Tax % (for match test)", None, None),  # formula mirror
        (49, "Employee Roth % (for match test)", None, None),
        (50, "Minimum % for Full Match", 0.06, PCT),
        (51, "Employer Non-Elective / Profit-Sharing %", 0.0, PCT),
        (52, "Minimum Contribution % Required for Full Match", 0.06, PCT),
        (53, "Vesting Schedule % (earned)", 1.0, PCT),
        (54, "YTD Employee Pre-Tax Contributions", 8000, MONEY),
        (55, "YTD Employee Roth Contributions", 4000, MONEY),
        (56, "YTD Employee After-Tax Contributions", 0, MONEY),
        (57, "YTD Employer Contributions", 3000, MONEY),
        (58, "Catch-Up Roth Share (1 = 100% Roth)", 1.0, PCT),
    ]
    for row, label, val, fmt in contrib_in:
        style_label(ws.cell(row, 1, label))
        if row == 48:
            ws.cell(row, 2, "=B43")
            style_formula(ws.cell(row, 2), pct=True)
        elif row == 49:
            ws.cell(row, 2, "=B44")
            style_formula(ws.cell(row, 2), pct=True)
        else:
            ws.cell(row, 2, val)
            style_input(ws.cell(row, 2))
            if fmt:
                ws.cell(row, 2).number_format = fmt

    # Calculated outputs column D/E
    outs = [
        (43, "Paycheck Gross Pay", "=IFERROR(B14/B16,0)", MONEY),
        (44, "Per-Paycheck Pre-Tax $", "=IFERROR(E43*B43,0)", MONEY),
        (45, "Per-Paycheck Roth $", "=IFERROR(E43*B44,0)", MONEY),
        (46, "Per-Paycheck After-Tax $", "=IFERROR(E43*B45,0)", MONEY),
        (47, "Employee Deferral % (Pre-Tax+Roth)", "=IFERROR(B43+B44,0)", PCT),
        (48, "Matchable Deferral % (capped)", "=IFERROR(MIN(E47,B47),0)", PCT),
        (49, "Per-Paycheck Employer Match $", "=IFERROR(E43*E48*B46,0)", MONEY),
        (50, "Per-Paycheck Profit-Sharing $", "=IFERROR(E43*B51,0)", MONEY),
        (51, "Per-Paycheck Total Employer $", "=IFERROR(E49+E50,0)", MONEY),
        (52, "Annualized Employee Deferral $", "=IFERROR((E44+E45)*B16,0)", MONEY),
        (53, "Annualized After-Tax $", "=IFERROR(E46*B16,0)", MONEY),
        (54, "Annualized Employer $", "=IFERROR(E51*B16,0)", MONEY),
        (55, "YTD Total Employee Deferral", "=IFERROR(B54+B55,0)", MONEY),
        (56, "YTD Total All Sources", "=IFERROR(B54+B55+B56+B57,0)", MONEY),
        (57, "Projected Year Employee Deferral", "=IFERROR(E55+(E44+E45)*B17,0)", MONEY),
        (58, "Projected Year All Sources", "=IFERROR(E56+(E44+E45+E46+E51)*B17,0)", MONEY),
    ]
    for row, label, formula, fmt in outs:
        style_label(ws.cell(row, 4, label))
        ws.cell(row, 5, formula)
        style_formula(ws.cell(row, 5), money=(fmt == MONEY), pct=(fmt == PCT))

    # Signal helper calcs (referenced by banner)
    ws["A60"] = "SIGNAL HELPERS (used by Rows 1–6 — do not delete)"
    ws["A60"].font = SUBHEAD

    ws["A61"] = "Total_Employee_Deferral (projected year)"
    ws["B61"] = "=E57"
    style_formula(ws["B61"], money=True)

    ws["A62"] = "Total_All_Sources (projected year)"
    ws["B62"] = "=E58"
    style_formula(ws["B62"], money=True)

    ws["A63"] = "Per_Paycheck_Deferral (Pre-Tax+Roth)"
    ws["B63"] = "=E44+E45"
    style_formula(ws["B63"], money=True)

    ws["A64"] = "Remaining_IRS_Headroom"
    ws["B64"] = "=IFERROR(MAX(0,B33-E55),0)"
    style_formula(ws["B64"], money=True)

    ws["A65"] = "CatchUp_Roth_Pct (1=compliant)"
    ws["B65"] = "=B58"
    style_formula(ws["B65"], pct=True)

    ws["A66"] = "Required $ / remaining paycheck to max IRS"
    ws["B66"] = "=IFERROR(IF(B17<=0,0,B64/B17),0)"
    style_formula(ws["B66"], money=True)

    ws["A67"] = "Required % / remaining paycheck to max IRS"
    ws["B67"] = "=IFERROR(IF(E43<=0,0,B66/E43),0)"
    style_formula(ws["B67"], pct=True)

    ws["A68"] = "SECURE 2.0 Roth Catch-Up Flag"
    ws["B68"] = '=IF(AND(B10>=50,B15>B35),"Roth catch-up required if contributing catch-up","Standard rules")'
    style_formula(ws["B68"])

    ws["A69"] = "True-Up note"
    ws["B69"] = "Raise B43/B44 so B63 tracks B66 to finish on last paycheck without early cap-out."
    ws["B69"].font = SMALL

    # ========== MODULE C: Allocation & Fees (Row 71) ==========
    section(ws, 71, "MODULE C · Investment Allocation & Fee Drag Analyzer")

    ws["A72"] = "Return scenario used in Module D →"
    ws["B72"] = "=B38"
    style_formula(ws["B72"], pct=True)

    headers_c = [
        "Ticker / Fund",
        "Asset Class",
        "Tax Bucket",
        "Current Balance $",
        "Current Weight %",
        "Target Weight %",
        "Drift $",
        "Drift %",
        "Expense Ratio %",
    ]
    for i, h in enumerate(headers_c, 1):
        c = ws.cell(73, i, h)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1A5276")
        c.border = THIN

    # Sample funds rows 74-83 (10 slots); targets in G (col 7) — wait headers:
    # A Ticker, B Asset Class, C Tax Bucket, D Balance, E Current Wt, F Target Wt, G Drift $, H Drift %, I ER
    # Signal B6 uses SUM(G88:G97) — I need to align! Spec said Target_Weights — I'll put targets in column F
    # and change signal to SUM(F74:F83)

    # Fix signal 6 to match layout
    ws["B6"] = '=IF(ROUND(SUM(F74:F83),4)=1,"GREEN: Target Weights Equal 100%","ALERT: Target Weights Must Equal 100%")'

    sample = [
        ("FXAIX", "US Equity", "Pre-Tax", 120000, 0.40, 0.004),
        ("FZROX", "US Equity", "Roth", 40000, 0.15, 0.0),
        ("FTIHX", "International Equity", "Pre-Tax", 50000, 0.15, 0.0006),
        ("FXNAX", "Bonds", "Pre-Tax", 60000, 0.15, 0.00025),
        ("VDIPX", "International Equity", "Roth", 20000, 0.05, 0.0004),
        ("SPAXX", "Cash", "After-Tax", 10000, 0.02, 0.0),
        ("FXAIX", "US Equity", "After-Tax", 30000, 0.08, 0.004),
        ("", "", "", 0, 0.0, 0.0),
        ("", "", "", 0, 0.0, 0.0),
        ("", "", "", 0, 0.0, 0.0),
    ]
    # Adjust sample targets to sum to 1.0 for first 7: 0.40+0.15+0.15+0.15+0.05+0.02+0.08=1.00
    for i, (ticker, asset, bucket, bal, tgt, er) in enumerate(sample):
        row = 74 + i
        ws.cell(row, 1, ticker)
        style_input(ws.cell(row, 1))
        ws.cell(row, 1).alignment = Alignment(horizontal="left")
        ws.cell(row, 2, asset)
        style_input(ws.cell(row, 2))
        ws.cell(row, 2).alignment = Alignment(horizontal="left")
        ws.cell(row, 3, bucket)
        style_input(ws.cell(row, 3))
        ws.cell(row, 3).alignment = Alignment(horizontal="left")
        ws.cell(row, 4, bal)
        style_input(ws.cell(row, 4))
        ws.cell(row, 4).number_format = MONEY
        # Current weight
        ws.cell(row, 5, f'=IFERROR(IF($B$84<=0,0,D{row}/$B$84),0)')
        style_formula(ws.cell(row, 5), pct=True)
        ws.cell(row, 6, tgt)
        style_input(ws.cell(row, 6))
        ws.cell(row, 6).number_format = PCT
        # Drift $
        ws.cell(row, 7, f'=IFERROR(D{row}-F{row}*$B$84,0)')
        style_formula(ws.cell(row, 7), money=True)
        # Drift %
        ws.cell(row, 8, f'=IFERROR(E{row}-F{row},0)')
        style_formula(ws.cell(row, 8), pct=True)
        ws.cell(row, 9, er)
        style_input(ws.cell(row, 9))
        ws.cell(row, 9).number_format = PCT

    ws["A84"] = "Total Portfolio Value $"
    ws["B84"] = "=IFERROR(SUM(D74:D83),0)"
    style_formula(ws["B84"], money=True)

    ws["A85"] = "Sum of Target Weights (must = 100%)"
    ws["B85"] = "=IFERROR(SUM(F74:F83),0)"
    style_formula(ws["B85"], pct=True)

    ws["A86"] = "Weighted Average Expense Ratio %"
    ws["B86"] = "=IFERROR(IF(B84<=0,0,SUMPRODUCT(D74:D83,I74:I83)/B84),0)"
    style_formula(ws["B86"], pct=True)

    ws["A87"] = "Estimated Annual Fee Drag $"
    ws["B87"] = "=IFERROR(B84*B86,0)"
    style_formula(ws["B87"], money=True)

    ws["A88"] = "Reconcile tip"
    ws["B88"] = "Set D74:D83 from custodian; B84 should match B37 (or explain employer sub-accounts)."
    ws["B88"].font = SMALL
    ws.merge_cells("B88:F88")

    # ========== MODULE D: Projection (Row 90) ==========
    section(ws, 90, "MODULE D · Multi-Year Compound Growth & Tax-Bucket Projection (Current Age → 90)")

    ws["A91"] = "Projection uses B38 return, B24 inflation, annual employee=E52+E53, employer=E54 (held flat)."
    ws["A91"].font = SMALL
    ws.merge_cells("A91:L91")

    d_headers = [
        "Year",
        "Age",
        "Begin Balance",
        "Employee Contrib",
        "Employer Contrib",
        "Return %",
        "Growth $",
        "End Total",
        "End Pre-Tax",
        "End Roth",
        "Inflation-Adj (Today $)",
    ]
    for i, h in enumerate(d_headers, 1):
        c = ws.cell(92, i, h)
        c.font = Font(bold=True, color="FFFFFF", size=9)
        c.fill = PatternFill("solid", fgColor="0E6655")
        c.border = THIN

    # Years from age to 90: up to 75 rows. Start row 93.
    # Year 0 = current
    # Pre-tax share of contributions: approximate Pre-Tax%/(Pre+Roth+After) of employee + all employer to pre-tax
    # Roth share: Roth% of employee
    # For simplicity:
    #   emp_trad = annual employee * B43/(B43+B44+B45) when sum>0 else 0 — actually Pre-Tax only from B43
    #   Annual employee already split: Pre-Tax annual ≈ B43*B14, Roth ≈ B44*B14, After ≈ B45*B14
    # Use E52 for total employee deferral annualized, E53 after-tax, E54 employer

    first = 93
    # Max rows: age 18 to 90 → 73 lines; use 75 rows
    for i in range(0, 75):
        row = first + i
        # Age
        ws.cell(row, 2, f"=$B$10+{i}")
        style_formula(ws.cell(row, 2))
        # Year
        ws.cell(row, 1, f'=IF(B{row}>90,"",YEAR(TODAY())+{i})')
        style_formula(ws.cell(row, 1))
        # Stop formulas after age 90 via IF
        if i == 0:
            ws.cell(row, 3, f'=IF(B{row}>90,"",$B$37)')
        else:
            ws.cell(row, 3, f'=IF(B{row}>90,"",H{row-1})')
        style_formula(ws.cell(row, 3), money=True)

        # Employee contrib only while working (age < target retirement)
        ws.cell(
            row,
            4,
            f'=IF(OR(B{row}>90,B{row}>=$B$12),0,IFERROR($E$52+$E$53,0))',
        )
        style_formula(ws.cell(row, 4), money=True)
        ws.cell(
            row,
            5,
            f'=IF(OR(B{row}>90,B{row}>=$B$12),0,IFERROR($E$54,0))',
        )
        style_formula(ws.cell(row, 5), money=True)
        ws.cell(row, 6, f'=IF(B{row}>90,"",$B$38)')
        style_formula(ws.cell(row, 6), pct=True)
        # Growth on begin + half contrib (mid-year convention)
        ws.cell(
            row,
            7,
            f'=IF(B{row}>90,"",IFERROR((C{row}+0.5*(D{row}+E{row}))*F{row},0))',
        )
        style_formula(ws.cell(row, 7), money=True)
        ws.cell(
            row,
            8,
            f'=IF(B{row}>90,"",IFERROR(C{row}+D{row}+E{row}+G{row},0))',
        )
        style_formula(ws.cell(row, 8), money=True)
        # End Pre-Tax: start from B18/B37 share, add pre-tax employee + employer, grow proportionally — simplified:
        # Track pre-tax as: prior pre-tax * (1+r) + B43*salary + employer
        if i == 0:
            ws.cell(
                row,
                9,
                f'=IF(B{row}>90,"",IFERROR($B$18*(1+$B$38)+IF(B{row}>=$B$12,0,$B$43*$B$14+$E$54),0))',
            )
            ws.cell(
                row,
                10,
                f'=IF(B{row}>90,"",IFERROR(($B$19+$B$20)*(1+$B$38)+IF(B{row}>=$B$12,0,($B$44+$B$45)*$B$14),0))',
            )
        else:
            ws.cell(
                row,
                9,
                f'=IF(B{row}>90,"",IFERROR(I{row-1}*(1+$B$38)+IF(B{row}>=$B$12,0,$B$43*$B$14+$E$54),0))',
            )
            ws.cell(
                row,
                10,
                f'=IF(B{row}>90,"",IFERROR(J{row-1}*(1+$B$38)+IF(B{row}>=$B$12,0,($B$44+$B$45)*$B$14),0))',
            )
        style_formula(ws.cell(row, 9), money=True)
        style_formula(ws.cell(row, 10), money=True)
        # Inflation adjusted
        ws.cell(
            row,
            11,
            f'=IF(B{row}>90,"",IFERROR(H{row}/((1+$B$24)^{i}),0))',
        )
        style_formula(ws.cell(row, 11), money=True)

    last_proj = first + 74
    ws["A169"] = "Projected Balance at Target Retirement (lookup)"
    # MATCH retirement age in column B
    ws["B169"] = f'=IFERROR(INDEX(H{first}:H{last_proj},MATCH($B$12,B{first}:B{last_proj},0)),0)'
    style_formula(ws["B169"], money=True)

    ws["A170"] = "Projected Balance at Age 90"
    ws["B170"] = f'=IFERROR(LOOKUP(2,1/(B{first}:B{last_proj}=90),H{first}:H{last_proj}),0)'
    style_formula(ws["B170"], money=True)

    # ========== MODULE E: Withdrawal / RMD (Row 172) ==========
    section(ws, 172, "MODULE E · Withdrawal, RMD & Tax-Drag Simulator")

    ws["A173"] = "Retirement Start Age"
    ws["B173"] = "=B12"
    style_formula(ws["B173"])

    ws["A174"] = "Balance at Retirement (from Module D)"
    ws["B174"] = "=B169"
    style_formula(ws["B174"], money=True)

    ws["A175"] = "Pre-Tax Share at Retirement (approx)"
    ws["B175"] = f'=IFERROR(INDEX(I{first}:I{last_proj},MATCH($B$12,B{first}:B{last_proj},0)),0)'
    style_formula(ws["B175"], money=True)

    ws["A176"] = "Roth+After-Tax Share at Retirement (approx)"
    ws["B176"] = f'=IFERROR(INDEX(J{first}:J{last_proj},MATCH($B$12,B{first}:B{last_proj},0)),0)'
    style_formula(ws["B176"], money=True)

    ws["A177"] = "Annual SWR Withdrawal $"
    ws["B177"] = "=IFERROR(B174*B26,0)"
    style_formula(ws["B177"], money=True)

    ws["A178"] = "Taxable Portion (from Pre-Tax bucket, pro-rata)"
    ws["B178"] = "=IFERROR(B177*IF(B174<=0,0,B175/B174),0)"
    style_formula(ws["B178"], money=True)

    ws["A179"] = "Tax-Free Roth/After-Tax Portion"
    ws["B179"] = "=IFERROR(B177-B178,0)"
    style_formula(ws["B179"], money=True)

    ws["A180"] = "Est. Annual Tax Drag on Withdrawals $"
    ws["B180"] = "=IFERROR(B178*B27,0)"
    style_formula(ws["B180"], money=True)

    ws["A181"] = "Net Spendable (after tax on Trad)"
    ws["B181"] = "=IFERROR(B177-B180,0)"
    style_formula(ws["B181"], money=True)

    ws["A182"] = "RMD Start Age"
    ws["B182"] = "=B39"
    style_formula(ws["B182"])

    ws["A183"] = "Years Until RMD"
    ws["B183"] = "=IFERROR(MAX(0,B182-B10),0)"
    style_formula(ws["B183"])

    # Complete IRS Uniform Lifetime Table (Pub 590-B) — Ages 72–120+
    ws["A185"] = "IRS Uniform Lifetime Table (complete · Ages 72–120+)"
    ws["A185"].font = SUBHEAD
    ws["C185"] = "Age"
    ws["D185"] = "Divisor"
    for col in (3, 4):
        ws.cell(185, col).font = Font(bold=True, color="FFFFFF")
        ws.cell(185, col).fill = PatternFill("solid", fgColor="1A5276")

    # Official IRS Uniform Lifetime Table divisors (SECURE Act update)
    ult = [
        (72, 27.4), (73, 26.5), (74, 25.5), (75, 24.6), (76, 23.7), (77, 22.9),
        (78, 22.0), (79, 21.1), (80, 20.2), (81, 19.4), (82, 18.5), (83, 17.7),
        (84, 16.8), (85, 16.0), (86, 15.2), (87, 14.4), (88, 13.7), (89, 12.9),
        (90, 12.2), (91, 11.5), (92, 10.8), (93, 10.1), (94, 9.5), (95, 8.9),
        (96, 8.4), (97, 7.8), (98, 7.3), (99, 6.8), (100, 6.4), (101, 6.0),
        (102, 5.6), (103, 5.2), (104, 4.9), (105, 4.6), (106, 4.3), (107, 4.1),
        (108, 3.9), (109, 3.7), (110, 3.5), (111, 3.4), (112, 3.3), (113, 3.1),
        (114, 3.0), (115, 2.9), (116, 2.8), (117, 2.7), (118, 2.5), (119, 2.3),
        (120, 2.0),
    ]
    ult_start = 186
    for i, (age, div) in enumerate(ult):
        r = ult_start + i
        ws.cell(r, 3, age)
        style_formula(ws.cell(r, 3))
        ws.cell(r, 4, div)
        style_formula(ws.cell(r, 4))
    ult_end = ult_start + len(ult) - 1  # 234

    ws["A184"] = "RMD Divisor at RMD Start Age (exact VLOOKUP on full table)"
    ws["B184"] = f"=IFERROR(VLOOKUP(B182,C{ult_start}:D{ult_end},2,FALSE),IFERROR(VLOOKUP(B182,C{ult_start}:D{ult_end},2,TRUE),26.5))"
    style_formula(ws["B184"])

    ws["A195"] = "RMD Divisor (alias → B184)"
    ws["B195"] = "=B184"
    style_formula(ws["B195"])

    ws["A196"] = "First-Year RMD $ (Pre-Tax only / divisor)"
    ws["B196"] = "=IFERROR(B175/B195,0)"
    style_formula(ws["B196"], money=True)

    ws["A197"] = "RMD vs SWR (higher drives required cash-out)"
    ws["B197"] = '=IF(B196>B177,"RMD exceeds SWR — plan tax bracket","SWR governs spending plan")'
    style_formula(ws["B197"])

    # Year-by-year retirement withdrawal simulator (from target retire age for 50 years)
    ws["F185"] = "Retirement Year"
    ws["G185"] = "Age"
    ws["H185"] = "Begin Bal"
    ws["I185"] = "SWR Draw"
    ws["J185"] = "RMD Floor"
    ws["K185"] = "Actual Draw"
    ws["L185"] = "Tax Drag"
    ws["M185"] = "End Bal"
    for col in range(6, 14):
        c = ws.cell(185, col)
        c.font = Font(bold=True, color="FFFFFF", size=9)
        c.fill = PatternFill("solid", fgColor="6C3483")
        c.border = THIN

    for i in range(0, 50):
        r = 186 + i
        ws.cell(r, 6, i + 1)
        style_formula(ws.cell(r, 6))
        ws.cell(r, 7, f'=$B$12+{i}')
        style_formula(ws.cell(r, 7))
        if i == 0:
            ws.cell(r, 8, f'=IF(G{r}>120,"",$B$174)')
        else:
            ws.cell(r, 8, f'=IF(G{r}>120,"",M{r-1})')
        style_formula(ws.cell(r, 8), money=True)
        ws.cell(r, 9, f'=IF(G{r}>120,"",IFERROR(H{r}*$B$26,0))')
        style_formula(ws.cell(r, 9), money=True)
        # RMD floor only once age >= RMD start; divisor from full ULT
        ws.cell(
            r,
            10,
            f'=IF(G{r}>120,"",IF(G{r}<$B$182,0,IFERROR(H{r}*($B$175/MAX(1,$B$174))/IFERROR(VLOOKUP(G{r},$C${ult_start}:$D${ult_end},2,TRUE),12.2),0)))',
        )
        style_formula(ws.cell(r, 10), money=True)
        ws.cell(r, 11, f'=IF(G{r}>120,"",MAX(I{r},J{r}))')
        style_formula(ws.cell(r, 11), money=True)
        # Tax drag on taxable share of draw
        ws.cell(
            r,
            12,
            f'=IF(G{r}>120,"",IFERROR(K{r}*IF($B$174<=0,0,$B$175/$B$174)*$B$27,0))',
        )
        style_formula(ws.cell(r, 12), money=True)
        # End balance after draw + growth
        ws.cell(
            r,
            13,
            f'=IF(G{r}>120,"",IFERROR(MAX(0,(H{r}-K{r})*(1+$B$38)),0))',
        )
        style_formula(ws.cell(r, 13), money=True)

    # Note / KPI aliases stay in columns A–B only — never merge across C–D (ULT lives there).
    ws["A236"] = "Retire-sim note"
    ws["B236"] = (
        "F186:M235 = 50 retirement years. Actual Draw = MAX(SWR, RMD). "
        "Tax drag applies effective rate B27 to pre-tax share. ULT = C186:D234."
    )
    ws["B236"].font = SMALL

    # KPI block below ULT / retire-sim (A237+)
    kpi_row = 237
    ws.cell(kpi_row, 1, "POST-BUILD KPI SNAPSHOT (wire these to Dashboard)").font = SUBHEAD
    ws.cell(kpi_row + 1, 1, "KPI · Total Balance")
    ws.cell(kpi_row + 1, 2, "=B37")
    style_formula(ws.cell(kpi_row + 1, 2), money=True)
    ws.cell(kpi_row + 2, 1, "KPI · Annual Contribution (Employee+Employer)")
    ws.cell(kpi_row + 2, 2, "=IFERROR(E52+E53+E54,0)")
    style_formula(ws.cell(kpi_row + 2, 2), money=True)
    ws.cell(kpi_row + 3, 1, "KPI · Projected Retirement Balance")
    ws.cell(kpi_row + 3, 2, "=B169")
    style_formula(ws.cell(kpi_row + 3, 2), money=True)

    # Keep classic B200:B202 aliases for Dashboard wiring (spec / prior docs).
    # Labels only in A/B so Uniform Lifetime Table ages in C200:D202 stay intact.
    ws["A200"] = "KPI · Total Balance"
    ws["B200"] = "=B37"
    style_formula(ws["B200"], money=True)
    ws["A201"] = "KPI · Annual Contribution (Employee+Employer)"
    ws["B201"] = "=IFERROR(E52+E53+E54,0)"
    style_formula(ws["B201"], money=True)
    ws["A202"] = "KPI · Projected Retirement Balance"
    ws["B202"] = "=B169"
    style_formula(ws["B202"], money=True)

    # Checklist area
    section(ws, 240, "5-STEP POST-BUILD GREEN SIGNAL VERIFICATION CHECKLIST")
    checks = [
        (241, "Check 1 — Tab Naming & Link Integrity", "Tab name is exactly Master 401k. Dashboard links use ='Master 401k'!B200 etc. Confirm zero #REF!/#NAME?/#VALUE!."),
        (242, "Check 2 — IRS Limit Auto-Selection", "Set B13=2026. Set B10=49 → B33=$24,500; B10=50 → $32,500; B10=61 → $35,750. For 2027: 49→$25,500; 50→$34,000; 61→$37,250."),
        (243, "Check 3 — Balance Reconciliation", "Enter custodian Pre-Tax/Roth/Match into B18:B20 (and Module C D74:D83). B37 and B84 should match statement to the penny."),
        (244, "Check 4 — Contribution & Match Math", "Compare E44:E49 to latest pay stub; within $1 after fee/rounding. Adjust B43:B47 if needed."),
        (245, "Check 5 — Dashboard Roll-Up Sync", "Change B14 or B21; Dashboard KPIs that link to B200:B202 must update immediately."),
    ]
    for row, title, detail in checks:
        ws.cell(row, 1, title).font = LABEL
        ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=8)
        ws.cell(row, 2, detail).font = SMALL

    # Freeze below signals
    ws.freeze_panes = "A8"

    # ------------------------------------------------------------------
    # Sheet: Dashboard (KPI roll-up — green font cross-sheet links)
    # ------------------------------------------------------------------
    dash = wb.create_sheet("Dashboard", 0)
    dash["A1"] = "FINANCIAL DASHBOARD · KPI ROLL-UP"
    dash["A1"].font = HEADER
    dash["A1"].fill = FILL_BANNER
    dash.merge_cells("A1:D1")
    dash.column_dimensions["A"].width = 40
    dash.column_dimensions["B"].width = 20
    dash.column_dimensions["C"].width = 55

    dash["A3"] = "From Master 401k (green font = cross-sheet)"
    dash["A3"].font = SUBHEAD

    kpis = [
        (5, "Total 401(k) Balance", "='Master 401k'!B200", "Summary / Net Worth asset line"),
        (6, "Annual Contribution (Emp+Er)", "='Master 401k'!B201", "Savings rate / cash-flow tab"),
        (7, "Projected Retirement Balance", "='Master 401k'!B202", "Retirement readiness gauge"),
        (8, "IRS Deferral Limit (active)", "='Master 401k'!B33", "Compliance dashboard"),
        (9, "415(c) Cap (active)", "='Master 401k'!B34", "Compliance dashboard"),
        (10, "All-Green Signal 1", "='Master 401k'!B1", "Health panel"),
        (11, "Fee Drag $ / year", "='Master 401k'!B87", "Cost panel"),
        (12, "SWR Net Spendable", "='Master 401k'!B181", "Retirement income panel"),
    ]
    dash["A4"] = "KPI"
    dash["B4"] = "Value"
    dash["C4"] = "Wire to…"
    for col in range(1, 4):
        dash.cell(4, col).font = Font(bold=True, color="FFFFFF")
        dash.cell(4, col).fill = PatternFill("solid", fgColor="1B4F72")

    for row, label, formula, wire in kpis:
        dash.cell(row, 1, label).font = LABEL
        dash.cell(row, 2, formula)
        dash.cell(row, 2).font = GREEN_X
        dash.cell(row, 2).border = THIN
        if "Balance" in label or "Contribution" in label or "Drag" in label or "Spendable" in label or "Cap" in label or "Limit" in label:
            dash.cell(row, 2).number_format = MONEY
        dash.cell(row, 3, wire).font = SMALL

    dash["A14"] = "HOW TO WIRE INTO YOUR EXISTING WORKBOOK"
    dash["A14"].font = SUBHEAD
    steps = [
        "1. Copy the entire 'Master 401k' sheet into your existing .xlsx (right-click tab → Move or Copy → create a copy).",
        "2. Keep the tab name exactly: Master 401k (spelling/spacing matter for formulas).",
        "3. On your Net Worth / Summary sheet, set asset cell e.g. ='Master 401k'!B200 for total balance.",
        "4. Annual savings KPI: ='Master 401k'!B201 · Retirement projection: ='Master 401k'!B202.",
        "5. Optional: copy Dashboard!B5:B12 formulas onto your existing summary; font green for cross-sheet links.",
        "6. Do not rename B10:B28 or B43:B58 input blocks without updating the Green Signal formulas in B1:B6.",
    ]
    for i, line in enumerate(steps):
        dash.cell(15 + i, 1, line)
        dash.merge_cells(start_row=15 + i, start_column=1, end_row=15 + i, end_column=4)
        dash.cell(15 + i, 1).font = Font(name="Calibri", size=11)

    dash["A22"] = "This Dashboard sheet is a clean link target — safe to delete after you paste links into your real summary tab."
    dash["A22"].font = SMALL

    # ------------------------------------------------------------------
    # Sheet: README
    # ------------------------------------------------------------------
    readme = wb.create_sheet("README_Install", 0)
    readme.column_dimensions["A"].width = 100
    readme["A1"] = "MASTER 401k — INSTALL & VERIFICATION"
    readme["A1"].font = HEADER
    readme["A1"].fill = FILL_BANNER
    lines = [
        "",
        "COLOR CODE: Blue font = inputs | Black = same-sheet formulas | Green font = cross-sheet links | Green/Amber/Red fills = signals",
        "",
        "GRID MAP (Master 401k):",
        "  B1:B6     Green Signal panel (Part 1)",
        "  B10:B28   Module A profile & assumption inputs",
        "  D11:E20   IRS 2026/2027 statutory reference table",
        "  B31:B39   Dynamic IRS selection + RMD age",
        "  B43:B58   Module B contribution inputs",
        "  E43:E58   Module B calculated paycheck / annual outputs",
        "  B61:B69   Signal helper fields (keep intact)",
        "  D74:I83   Module C holdings (10 fund slots)",
        "  B84:B87   Portfolio totals / fee drag",
        "  Row 93+   Module D age→90 projection",
        "  B169:B170 Retirement & age-90 lookups",
        "  B173:B197 Module E withdrawal / RMD summary",
        "  C186:D234 Complete IRS Uniform Lifetime Table ages 72–120",
        "  F186:M235 50-year retirement draw simulator (SWR vs RMD + tax drag)",
        "  B200:B202 Dashboard KPI outputs",
        "  Rows 240–245 Verification checklist",
        "",
        "5-STEP POST-BUILD GREEN SIGNAL VERIFICATION:",
        "  1) Tab name Master 401k · no #REF!/#NAME?/#VALUE! on Dashboard links",
        "  2) Age 49/50/61 @ 2026 → 24500 / 32500 / 35750; @ 2027 → 25500 / 34000 / 37250",
        "  3) B18:B20 (+ Module C) reconcile to custodian statement",
        "  4) E44:E49 within $1 of pay stub",
        "  5) Change B14 or B21 · Dashboard KPIs move with Master 401k",
    ]
    for i, line in enumerate(lines, 2):
        readme.cell(i, 1, line)

    # Save
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    DESKTOP.mkdir(parents=True, exist_ok=True)
    name = "Master_401k_Workbook.xlsx"
    paths = [
        OUT_DIR / name,
        DESKTOP / name,
        ARTIFACTS / name,
    ]
    primary = paths[0]
    wb.save(primary)
    for p in paths[1:]:
        try:
            wb.save(p)
        except OSError:
            pass
    return primary


if __name__ == "__main__":
    path = build()
    from openpyxl import load_workbook

    wb2 = load_workbook(path)
    print("SAVED", path)
    print("SHEETS", wb2.sheetnames)
    ws2 = wb2["Master 401k"]
    print("B1", ws2["B1"].value)
    print("B6", ws2["B6"].value)
    print("B33", ws2["B33"].value)
    print("B200", ws2["B200"].value)
