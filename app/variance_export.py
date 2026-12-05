"""리뷰 결과 전체 및 증감분석표(재무상태표/손익계산서/자본변동표/현금흐름표) Excel 내보내기."""

STATEMENT_ORDER = ["재무상태표", "손익계산서", "자본변동표", "현금흐름표"]
# 사용자 요청으로 Excel에서 만들지 않는 증감분석 시트 (화면 '증감분석' 탭에는 계속 표시)
EXCLUDED_VARIANCE_SHEETS = {"연결_자본변동표", "연결_현금흐름표", "별도_자본변동표", "별도_현금흐름표"}


def _write_sheet(wb, sheet_name: str, doc_label: str, stmt: str, data: dict, unit: str | None,
                  pm_threshold: float | None):
    from openpyxl.styles import Alignment, Font, PatternFill

    AMOUNT_FILL = PatternFill(start_color="FFF3B0", end_color="FFF3B0", fill_type="solid")
    HEADER_FILL = PatternFill(start_color="EDE7FB", end_color="EDE7FB", fill_type="solid")

    ws = wb.create_sheet(sheet_name[:31])
    ws.append([f"{doc_label} {stmt} 증감분석 (당기 vs 전기)"])
    ws["A1"].font = Font(bold=True, size=12)
    unit_text = f"단위: {unit}" if unit else "단위: 미확인(원본 PDF 확인 필요)"
    pm_text = f"금액차이 기준(PM): {pm_threshold:,.0f}" if pm_threshold else "금액차이 기준(PM): 미입력(음영 미적용)"
    ws.append([f"{unit_text}    |    {pm_text}"])
    ws.append([])

    headers = ["계정과목", "구분", "당기금액", "전기금액", "금액차이", "증감률"]
    ws.append(headers)
    header_row = ws.max_row
    for cell in ws[header_row]:
        cell.fill = HEADER_FILL
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="center")

    note = data.get("note")
    if note:
        ws.append([note])
        ws.cell(row=ws.max_row, column=1).font = Font(italic=True, color="8A83A0")

    rows = data.get("rows", [])
    for r in rows:
        pct_val = r["pct"]
        ws.append([
            r["label"], r.get("segment") or "-", r["current"], r["prior"], r["diff"],
            pct_val if pct_val is not None else "N/A",
        ])
        excel_row = ws.max_row
        if r.get("amount_flag"):
            for col in range(1, 7):
                ws.cell(row=excel_row, column=col).fill = AMOUNT_FILL
        for col in (3, 4, 5):
            ws.cell(row=excel_row, column=col).number_format = "#,##0"
        pct_cell = ws.cell(row=excel_row, column=6)
        if isinstance(pct_cell.value, (int, float)):
            pct_cell.number_format = "0.0%"

    widths = {"A": 30, "B": 16, "C": 16, "D": 16, "E": 16, "F": 10}
    for col, width in widths.items():
        ws.column_dimensions[col].width = width


def _add_variance_sheets(wb, result: dict) -> None:
    sections = result.get("sections", {})
    if "single" in sections:
        docs = [(result.get("fs_type", "단일"), sections["single"])]
    elif "consol" in sections:
        docs = [("연결", sections.get("consol", {})), ("별도", sections.get("separate", {}))]
    else:
        docs = []

    for doc_label, data in docs:
        variance_tables = data.get("variance_tables", {})
        unit = data.get("detected_unit")
        pm = data.get("pm_threshold")
        for stmt in STATEMENT_ORDER:
            stmt_data = variance_tables.get(stmt, {"rows": [], "note": "데이터 없음"})
            sheet_name = f"{doc_label}_{stmt}" if len(docs) > 1 else stmt
            if sheet_name in EXCLUDED_VARIANCE_SHEETS:
                continue
            _write_sheet(wb, sheet_name, doc_label, stmt, stmt_data, unit, pm)


def _add_footing_sheets(wb, result: dict) -> None:
    """감사보고서 정밀 풋팅 결과(풋팅요약/풋팅예외/FS풋팅/FS간대사/주석풋팅/FS-주석대사/본문수치대사/
    특수검증/추출표목록) 시트 추가. 연결 vs 별도면 '연결_'/'별도_' 접두어 + 계정별 금액비교 시트."""
    from .rules import audit_footing as af
    sections = result.get("sections", {})
    docs = [(k, lbl) for k, lbl in (("single", result.get("fs_type", "")), ("consol", "연결"), ("separate", "별도"))
            if k in sections and sections[k].get("footing") is not None]
    for key, lbl in docs:
        prefix = f"{lbl}_" if len(docs) > 1 else ""
        af.add_excel_sheets(wb, lbl, sections[key]["footing"], prefix=prefix)
        from .rules import format_compare as fc
        d = sections[key]
        if d.get("format_compare") is not None:
            fc.add_sheet(wb, f"{prefix}PDF원문대사", d["format_compare"], "원문", "PDF",
                         f"{lbl} 같은 보고서 PDF ↔ DART 원문 대사 (재무제표·주석 모든 숫자 칸, 같은 기간끼리)")
        if d.get("biz_compare") is not None:
            from .rules import biz_report as br
            br.add_sheet(wb, f"{prefix}사업보고서대사", d["biz_compare"],
                         f"{lbl} 감사보고서 ↔ 사업보고서({d.get('biz_file') or ''}) 대사 - 재무제표 행·주석 표 칸, 같은 기간끼리")
        if d.get("biz_other"):
            from .rules import biz_report as br
            br.add_sheet(wb, f"{prefix}사업보고서기타대사", d["biz_other"],
                         f"{lbl} 사업보고서 기타 대사 - 요약재무정보·주요배당지표·V. 회계감사인의 감사의견 등(감사의견·KAM·감사시간·"
                         f"감사위원회 커뮤니케이션·감사인 변경)·내부회계관리제도 감사의견")
        if d.get("biz_review"):
            from .rules import biz_report as br
            br.add_sheet(wb, f"{prefix}사업보고서항목대사", d["biz_review"],
                         f"{lbl} 사업보고서 항목별 대사 - I.회사의 개요~XII.상세표 각 항목 ↔ 감사보고서 대응 주석 "
                         f"(종속회사 수·주식수·액면가·매출 내부거래 기준·환율 민감도 합계·재고실사일·운영실태보고서·최대주주·타법인출자 등)")
        if d.get("note_xbrl") is not None:
            nm = {"pdf": "PDF", "dsd": "원문"}.get(d.get("source_kind"), "보고서")
            fc.add_sheet(wb, f"{prefix}주석XBRL대사", d["note_xbrl"], nm, "XBRL",
                         f"{lbl} 주석 표 ↔ XBRL (XBRL에 태깅된 주석 표만 - 짝 없는 칸은 참고, 차이는 확인필요)")
    # '연결vs별도_금액비교' 시트는 사용자 요청으로 Excel에서 제외 (화면 '연결 vs 별도' 탭에는 계속 표시)


def export_full_excel(result: dict, path: str) -> None:
    """리뷰 결과 전체(체크리스트/증감분석/합계검증 등)를 하나의 Excel로 저장."""
    import openpyxl
    from openpyxl.styles import Font

    from .report_render import render_text_report

    wb = openpyxl.Workbook()
    ws = wb.active
    if result.get("report_type") == "감사" and not result.get("not_supported"):
        # 감사보고서: 요약 시트는 '개요'(감사의견·KAM·강조사항·내부회계 등 전기 대비 당기)만 남긴다
        _add_audit_overview(wb, result)
        wb.remove(ws)
        _add_footing_sheets(wb, result)
        _annotate_table_lists(wb, result)
        _add_variance_sheets(wb, result)
        _add_tail_sheets(wb, result)
        if "개요" in wb.sheetnames:
            wb.move_sheet("개요", offset=-wb.sheetnames.index("개요"))
        _default_filters(wb)
        wb.active = 0
        wb.save(path)
        return
    ws.title = "요약"
    ws.column_dimensions["A"].width = 120

    for line in render_text_report(result).splitlines():
        # '='로 시작하는 구분선이 수식으로 저장되어 #VALUE! 가 나던 문제 수정 - 문자열로 강제
        ws.append([line])
        if line.startswith("="):
            cell = ws.cell(row=ws.max_row, column=1)
            cell.value = line
            cell.data_type = "s"
        stripped = line.strip()
        if stripped.startswith("=") or (stripped.startswith("[") and stripped.endswith("]")):
            ws.cell(row=ws.max_row, column=1).font = Font(bold=True)

    if not result.get("not_supported"):
        _add_footing_sheets(wb, result)
        _add_variance_sheets(wb, result)

    _add_tail_sheets(wb, result)
    _default_filters(wb)
    wb.save(path)


def _annotate_table_lists(wb, result: dict) -> None:
    """추출표목록에 전기보고서 주석대사 건수를 붙인다(전기 보고서를 넣은 경우)."""
    from .rules import prior_note_compare as pnc
    lbls = {"single": "", "consol": "연결_", "separate": "별도_"}
    for key, d in (result.get("sections") or {}).items():
        prior = (d or {}).get("prior") or {}
        if prior.get("note_list") is not None and key in lbls:
            pre = lbls[key] if f"{lbls[key]}추출표목록" in wb.sheetnames else ""
            pnc.annotate_table_list(wb, pre, prior.get("note_compare") or [])


def _default_filters(wb, skip=("개요", "요약")) -> None:
    """개요(요약) 시트를 제외한 모든 결과 시트에 기본 필터를 건다.
    제목줄 = 위에서 10행 안에서 처음으로 모든 열이 채워진 행 (증감분석 시트처럼 제목·설명 행이 위에 있는 경우 대응)."""
    from openpyxl.utils import get_column_letter
    for ws in wb.worksheets:
        if ws.title in skip or ws.auto_filter.ref or ws.max_row < 2 or ws.max_column < 2:
            continue
        hdr = None
        for r in range(1, min(10, ws.max_row) + 1):
            filled = sum(1 for c in range(1, ws.max_column + 1) if ws.cell(r, c).value not in (None, ""))
            if filled == ws.max_column:
                hdr = r
                break
        if hdr is None or hdr >= ws.max_row:
            continue
        ws.auto_filter.ref = f"A{hdr}:{get_column_letter(ws.max_column)}{ws.max_row}"


def _add_audit_overview(wb, result: dict) -> None:
    from .rules import audit_footing as af
    sections = result.get("sections", {})
    docs = []
    for key, lbl in (("single", result.get("fs_type", "")), ("consol", "연결"), ("separate", "별도")):
        d = sections.get(key)
        if not d or not d.get("overview"):
            continue
        prior = d.get("prior") or {}
        kl = {"pdf": "PDF", "dsd": "DART 원문", "xbrl": "XBRL"}
        ck, pk = kl.get(d.get("source_kind") or "pdf", ""), kl.get(prior.get("source_kind") or "pdf", "")
        lbl_src = f"{lbl}] [당기 {ck}" + (f" / 전기 {pk}" if prior.get("file") else "")
        if "DART 원문" in lbl_src or "XBRL" in lbl_src:
            lbl_src += " - 원문·XBRL의 '페이지'는 원문 안 순서로 매긴 가상 쪽"
        docs.append((lbl_src, d["overview"], prior.get("overview"), prior.get("file")))
        tie = d.get("xbrl_tieout")
        if tie:
            from .rules import xbrl_pdf_tieout as xt
            xt.add_tieout_sheet(wb, f"{lbl}_XBRL대사" if key != "single" else "XBRL대사", tie)
        if prior.get("fs_compare"):
            af.add_prior_sheet(wb, f"{lbl}_전기보고서대사" if key != "single" else "전기보고서대사", prior["fs_compare"])
        if prior.get("note_list") is not None:
            from .rules import prior_note_compare as pnc
            pnc.add_sheets(wb, f"{lbl}_" if key != "single" else "", prior["note_list"], prior.get("note_compare") or [])
    af.add_overview_sheet(wb, docs)


def _add_tail_sheets(wb, result: dict) -> None:
    """(예비) 추가 시트 훅 - Excel 정밀검증/AI 심층리뷰 기능 제거로 현재는 추가 시트 없음."""
    return None
