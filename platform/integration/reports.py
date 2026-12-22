"""Spreadsheet and JSON exports; preserve full values in JSON when Excel has cell limits."""
from __future__ import annotations
import csv
from pathlib import Path
from phase2.common import require, read_project_json
from phase2.output import export_matrix, review_template
from phase2.common import write_new
from phase2.store import verify_export


def export_xlsx(csv_path: Path, output: Path):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    require(not output.exists(),'Excel export already exists')
    wb=Workbook(write_only=False);ws=wb.active;ws.title='Test Cases'
    ws.freeze_panes='A2'; truncated=0
    with csv_path.open(encoding='utf-8-sig',newline='') as f:
        for i, row in enumerate(csv.reader(f),1):
            require(i<=1048576,'too many rows for Excel; use CSV and JSON')
            for j,value in enumerate(row,1):
                if len(value)>32700:
                    value=value[:32650]+' [TRUNCATED FOR EXCEL; SEE RUN.JSON]';truncated+=1
                # Disallow Excel-illegal control characters; exact originals remain in run.json.
                value=''.join(c if ord(c)>=32 or c in '\t\n\r' else '\ufffd' for c in value)
                cell=ws.cell(i,j,value);cell.data_type='s'
                if i==1:
                    cell.font=Font(color='FFFFFF',bold=True);cell.fill=PatternFill('solid',fgColor='17365D');cell.alignment=Alignment(wrap_text=True)
    for j in range(1,ws.max_column+1):ws.column_dimensions[get_column_letter(j)].width=28 if j<10 else 42
    ws.auto_filter.ref=ws.dimensions
    note=wb.create_sheet('Read me');note.append(['Phase 2 candidate output — not execution or release approval']);note.append(['Long cells shortened for Excel',truncated]);note.append(['Authoritative complete records','run.json']);note.append(['Coverage and execution','Phase 3 only'])
    with output.open('xb') as f:wb.save(f)


def ensure_exports(d: Path):
    """Recreate missing derived artifacts after interruption; authoritative run.json is immutable."""
    result=read_project_json(d/'run.json');verify_export(result)
    if not (d/'test_cases.csv').exists():export_matrix(result,d/'test_cases.csv')
    if not (d/'test_cases.xlsx').exists():export_xlsx(d/'test_cases.csv',d/'test_cases.xlsx')
    if not (d/'review_template.json').exists():write_new(d/'review_template.json',review_template(result))
