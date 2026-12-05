"""감사보고서 리뷰 엔진.

분·반기 엔진(semiannual_engine.py)과 동일한 인터페이스/결과 포맷을 사용하므로 기존 UI 탭이 그대로
렌더링된다. 감사보고서 전용으로 아래를 교체·추가했다.
  - 체크리스트: 회계감사기준서 700/701/570/706 + 외감법 (rules/audit_checklist.py)
  - 감사의견: 감사보고서 표준문구 기반 의견유형 + KAM/계속기업/내부회계 (rules/audit_opinion.py)
  - 풋팅: 좌표 기반 정밀 풋팅 엔진 (rules/audit_footing.py) 결과를 합계검증/FS간 교차검증/주석대사/
    숫자 스크리닝/증감분석 탭의 'PDF' 출처로 공급. 기존 휴리스틱 결과는 'legacy' 키에 보존.
  - 연결 vs 별도: 기존 키워드 비교 + 재무제표 본문 계정별 금액 비교
"""
import os
import re

from . import pdf_utils
from .rules.audit_checklist import evaluate_audit_checklist
from .rules.audit_opinion import detect_audit_opinion, build_overview
from .rules.comparative_check import check_comparative
from .rules.accounting_change import detect_accounting_changes
from .rules.sum_check import check_table_sums
from .rules.reference_lookup import search_sources, folder_status
from .rules.consol_vs_sep import compare_consol_separate
from .rules.variance_analysis import apply_flags, detect_unit
from .rules import audit_footing as af
from .rules import xbrl_pdf_tieout as xt
from .rules import prior_note_compare as pnc
from . import semiannual_engine as se

FS_TYPE_CHOICES = ["연결", "별도", "개별", "연결 vs 별도"]
ACCOUNTING_STANDARD_CHOICES = ["KIFRS", "일반기업회계기준"]


def _footing(path: str, label: str):
    try:
        return af.Report(path, label).run()
    except Exception as e:  # noqa: BLE001
        rep = af.Report([], label)
        rep.errors = [f"풋팅 엔진 실행 실패: {type(e).__name__}: {e}"]
        rep.sections, rep.special, rep.page_map = {}, [], {}
        rep.sce = {'cols': [], 'names': [], 'rows': []}
        return rep


_COVER_RX = re.compile(r'제\s*(\d+)\s*(?:\(\s*[당전]\s*\))?\s*기\s*(20\d{2})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일\s*부\s*터'
                       r'\s*(20\d{2})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일\s*까\s*지')


def report_period_key(path: str) -> tuple:
    """보고서의 당기 (기수, 회계기간 종료일 yyyymmdd).
    재무제표 표지('(첨부)연결재무제표' 페이지)의 '제 42 기 2025년 01월 01일 부터 2025년 12월 31일 까지 /
    제 41 기 …' 중 기수가 큰 쪽이 그 보고서의 당기. 표지를 못 찾으면 감사보고서 본문의 '제 n (당) 기'."""
    term, end = 0, 0
    try:
        from . import doc_sources as ds
        kind = ds.detect_kind(path)
        if kind == 'xbrl':   # XBRL: 일반정보의 기수 + 당기 종료일
            from .xbrl_render import Renderer
            r = Renderer(path, ds.xbrl_kind_of(path))
            return (r.term or 0), int(r.cur_end.replace('-', '')) if r.cur_end else 0
        if kind == 'dsd':
            texts = ds.page_texts(ds.layout_pages(path) or [])[:15]
        else:
            from pypdf import PdfReader
            r = PdfReader(path)
            texts = [(r.pages[i].extract_text() or '') for i in range(min(15, len(r.pages)))]
        cover = next((t for t in texts if '첨부' in t and _COVER_RX.search(t)), None) or \
            next((t for t in texts if len(_COVER_RX.findall(t)) >= 2), None)
        if cover:
            periods = [(int(m.group(1)), int(f'{m.group(5)}{int(m.group(6)):02d}{int(m.group(7)):02d}'))
                       for m in _COVER_RX.finditer(cover)]
            term, end = max(periods)
        else:
            m = re.search(r'제\s*(\d+)\s*\(\s*당\s*\)\s*기', '\n'.join(texts))
            if m:
                term = int(m.group(1))
    except Exception:  # noqa: BLE001
        pass
    return term, end


def order_current_prior(cur: str | None, prior: str | None) -> tuple:
    """당기·전기 파일이 바뀌어 들어와도 재무제표 표지의 기수(→ 종료일)가 큰 쪽을 당기로. (당기, 전기, 교체여부)"""
    if not cur or not prior:
        return cur, prior, False
    kc, kp = report_period_key(cur), report_period_key(prior)
    for a, b in zip(kc, kp):   # 둘 다 읽힌 첫 기준으로 비교
        if a and b and a != b:
            return (prior, cur, True) if b > a else (cur, prior, False)
    return cur, prior, False


def _prior_review(prior_path: str | None, rep, label: str) -> dict | None:
    """전기 감사보고서 PDF(선택): 개요 비교 + 당기보고서 전기열 ↔ 전기보고서 당기열 대사."""
    if not prior_path:
        return None
    import os
    try:
        pdoc = pdf_utils.load_pdf(prior_path, extract_tables=False)
        prep = _footing(prior_path, f"{label}(전기)")
        fs_cmp = af.compare_prior_fs(rep, prep)
        note_list = pnc.compare_note_lists(rep, prep)
        note_nums = pnc.compare_note_numbers(rep, prep, note_list)
        if 'xbrl' in (_kind(prior_path), _kind(getattr(rep, 'source_path', '') or '')) or \
                (rep.pages and rep.pages[0].get('src') == 'xbrl'):
            # XBRL에는 태깅된 주석 표만 있어 주석 목록(신설·삭제) 비교는 의미가 없고, 표 구성도 감사보고서와 다르다
            note_list = []
            for r in note_nums:
                if r['result'].startswith('불일치'):
                    r['result'] = '확인필요(XBRL 표 재구성 - 감사보고서로 확인)'
        pov = build_overview(pdoc.full_text, prep)
        if _kind(prior_path) == 'xbrl':
            pov = _xbrl_overview(prior_path, pov, [], {})[0]
        return {"file": os.path.basename(prior_path), "overview": pov, "source_kind": _kind(prior_path),
                "fs_compare": fs_cmp, "note_list": note_list, "note_compare": note_nums,
                "summary": pnc.summary(note_list, note_nums, fs_cmp), "footing": prep}
    except Exception as e:  # noqa: BLE001
        return {"file": os.path.basename(prior_path), "overview": None, "fs_compare": [], "error": str(e)}


def _kind(path) -> str:
    from . import doc_sources as ds
    try:
        return ds.detect_kind(path)
    except Exception:  # noqa: BLE001
        return 'pdf'


_XBRL_NA = 'XBRL에 없음(감사보고서 PDF·원문 필요)'
_OPINION_MAP = {'적정의견': '적정(변형 없음)', '적정': '적정(변형 없음)', '한정의견': '한정의견', '부적정의견': '부적정의견',
                '의견거절': '의견거절'}


def _xbrl_overview(path, overview, checklist, opinion):
    """XBRL은 감사보고서 본문(의견 문단·KAM·서명부)이 없다. 일반정보(dart-gcd)에 있는 항목만 채우고
    나머지는 '없음'으로 오인하지 않도록 'XBRL에 없음'으로 표시한다."""
    from . import doc_sources as ds
    from .xbrl_render import Renderer
    try:
        gi = Renderer(path, ds.xbrl_kind_of(path)).general_info()
    except Exception:  # noqa: BLE001
        gi = {}
    rd = gi.get('report_date') or ''
    vals = {'entity': gi.get('entity'), 'auditor': gi.get('auditor'),
            'report_date': rd.replace('-', '.') if rd else None,
            'opinion': _OPINION_MAP.get((gi.get('opinion') or '').replace(' ', ''), gi.get('opinion'))}
    for it in overview:
        k = it['key']
        if k in vals and vals[k]:
            it['value'] = vals[k]
        elif k != 'period':
            it['value'] = _XBRL_NA
    opinion = dict(opinion)
    if vals['opinion']:
        opinion['opinion_type'] = vals['opinion']
    checklist = [{**c, 'found': None, 'matched': [_XBRL_NA]} for c in checklist]
    return overview, checklist, opinion


def _format_compares(rep, path, alt_path, xbrl_source, xbrl_kind, label):
    """같은 보고서의 다른 형식과 대사: PDF ↔ 원문(alt_path), 주석 ↔ XBRL(xbrl_source)."""
    from .rules import format_compare as fc
    from . import doc_sources as ds
    fmt, fmt_err, nx, nx_err = None, None, None, None
    if alt_path:
        try:
            alt = af.Report(alt_path, label).run()
            if _kind(path) == 'dsd':
                fmt = fc.compare_pdf_dsd(rep, alt)
            elif _kind(alt_path) == 'dsd':
                fmt = fc.compare_pdf_dsd(alt, rep)
        except Exception as e:  # noqa: BLE001
            fmt_err = f"{type(e).__name__}: {e}"
    if xbrl_source and xbrl_kind and _kind(path) in ('pdf', 'dsd'):
        try:
            xrep = af.Report(ds.with_kind(xbrl_source, '연결' if xbrl_kind == 'consolidated' else '별도'), label).run()
            nx = fc.compare_notes_xbrl(rep, xrep, {'pdf': 'PDF', 'dsd': '원문'}[_kind(path)])
        except Exception as e:  # noqa: BLE001
            nx_err = f"{type(e).__name__}: {e}"
    return fmt, fmt_err, nx, nx_err


def _biz_reports(biz_path, report=None) -> tuple:
    """사업보고서 → ({'연결': Report, '별도': Report}, 오류문구)."""
    if not biz_path:
        return {}, None
    try:
        from .rules import biz_report as br
        if report:
            report("사업보고서 재무제표·주석 분석 중...", None)
        pages = af.Report(biz_path, os.path.basename(str(biz_path))).pages
        reps = br.build_reports(pages, os.path.basename(str(biz_path)))
        err = None if reps else "사업보고서에서 'III. 재무에 관한 사항'의 재무제표·주석을 찾지 못했습니다."
        reps["_pages"] = pages
        return reps, err
    except Exception as e:  # noqa: BLE001
        return {}, f"{type(e).__name__}: {e}"


def _single_doc_review(path: str, label: str, pm_threshold, xbrl_source, xbrl_kind,
                        report=None, prior_path: str | None = None, alt_path: str | None = None,
                        biz_rep=None, biz_file: str | None = None, biz_err: str | None = None) -> dict:
    doc = pdf_utils.load_pdf(path)
    if report:
        report(f"{label} 정밀 풋팅(재무제표·주석 표 좌표 분석) 중...", None)
    rep = _footing(path, label)

    calc = {"xbrl": None, "pdf": af.to_calc_check(rep), "excel": None}
    cross = {"xbrl": None, "pdf": af.to_cross_check_fs(rep), "excel": None}
    note = {"xbrl": None, "pdf": af.to_note_check(rep)}
    if xbrl_source and xbrl_kind:  # XBRL 정밀검증은 기존 모듈 그대로 병행
        calc["xbrl"] = se._calc_check(doc, xbrl_source, xbrl_kind, None, None).get("xbrl")
        cross["xbrl"] = se._cross_check_fs(doc, xbrl_source, xbrl_kind, None, None).get("xbrl")
        note["xbrl"] = se._note_check(doc, xbrl_source, xbrl_kind).get("xbrl")
    tie = None
    if xbrl_source and xbrl_kind:   # PDF 재무제표 ↔ XBRL 계정별 대사 (+ 전전기말 연속성)
        try:
            tie = xt.tieout(rep, xbrl_source, xbrl_kind)
        except Exception as e:  # noqa: BLE001
            tie = {"rows": [], "continuity": [], "error": f"{type(e).__name__}: {e}"}

    variance = af.to_variance_tables(rep)
    variance_source = "PDF 재무제표 본문(정밀 풋팅 엔진)"
    if xbrl_source and xbrl_kind:
        v2, src = se._variance_tables(doc, pm_threshold, xbrl_source, xbrl_kind)
        if src.startswith("XBRL"):
            variance, variance_source = v2, src

    try:
        legacy_sum = check_table_sums(doc.tables)
    except Exception:  # noqa: BLE001
        legacy_sum = []

    fmt, fmt_err, nx, nx_err = _format_compares(rep, path, alt_path, xbrl_source, xbrl_kind, label)
    from .rules import format_compare as fc
    biz_rows = None
    if biz_rep is not None:
        try:
            from .rules import biz_report as br
            biz_rows = br.compare(rep, biz_rep)
        except Exception as e:  # noqa: BLE001
            biz_err = f"{type(e).__name__}: {e}"
    elif biz_file and not biz_err:
        biz_err = f"사업보고서에 {label} 재무제표가 없습니다."
    extra = ([fc.summary(fmt, 'PDF ↔ 원문 대사')] if fmt is not None else []) + \
            ([fc.summary(nx, '주석 ↔ XBRL 대사')] if nx is not None else []) + \
            ([fc.summary(biz_rows, '감사보고서 ↔ 사업보고서 대사')] if biz_rows is not None else [])
    overview = build_overview(doc.full_text, rep)
    checklist = evaluate_audit_checklist(doc.full_text)
    opinion = detect_audit_opinion(doc.full_text)
    if _kind(path) == 'xbrl':
        overview, checklist, opinion = _xbrl_overview(path, overview, checklist, opinion)
    return {
        "source_kind": _kind(path),
        "overview": overview,
        "prior": _prior_review(prior_path, rep, label),
        "checklist": checklist,
        "opinion": opinion,
        "comparative": check_comparative(doc.full_text),
        "accounting_changes": detect_accounting_changes(doc.pages),
        "sum_check": af.to_sum_check(rep),
        "cross_check": [],
        "variance_tables": apply_flags(variance, pm_threshold),
        "variance_source": variance_source,
        "calc_check": calc,
        "cross_check_fs": cross,
        "note_check": note,
        "detected_unit": detect_unit(doc.full_text),
        "pm_threshold": pm_threshold,
        "page_count": doc.page_count(),
        "footing": rep,
        "footing_summary": af.summary_counts(rep) + ([xt.summary(tie)] if tie and not tie.get("error") else []) + extra,
        "xbrl_tieout": tie,
        "format_compare": fmt,
        "note_xbrl": nx,
        "alt_file": os.path.basename(str(alt_path)) if alt_path else None,
        "biz_compare": biz_rows,
        "biz_file": os.path.basename(str(biz_file)) if biz_file else None,
        "footing_errors": getattr(rep, "errors", []) + ([f"PDF ↔ 원문 대사 실패: {fmt_err}"] if fmt_err else [])
                          + ([f"주석 ↔ XBRL 대사 실패: {nx_err}"] if nx_err else [])
                          + ([f"사업보고서 대사: {biz_err}"] if biz_err else []),
        "legacy": {"sum_check": legacy_sum},
    }


def run_review(fs_type: str, accounting_standard: str, files: dict, settings: dict,
               pm_consol: float | None = None, pm_separate: float | None = None,
               xbrl_source: str | None = None, progress_cb=None) -> dict:
    def report(msg, pct):
        if progress_cb and pct is not None:
            progress_cb(msg, pct)

    ref_sources = se._ref_sources(accounting_standard, settings)
    result = {
        "report_type": "감사",
        "fs_type": fs_type,
        "accounting_standard": accounting_standard,
        "ref_sources": [{"label": l, "status": folder_status(f)} for l, f in ref_sources],
        "not_supported": False,
        "sections": {},
    }

    # 당기·전기 파일을 반대로 올려도 재무제표 표지의 기수(17기>16기)·종료일이 큰 쪽을 당기로 처리
    files = dict(files)
    swapped = []
    for ck, pk, lbl in (("consol", "prior_consol", "연결"), ("separate", "prior_separate", "별도"), ("main", "prior_main", fs_type)):
        c, p, sw = order_current_prior(files.get(ck), files.get(pk))
        if sw:
            files[ck], files[pk] = c, p
            swapped.append(lbl)
    result["order_swapped"] = swapped

    biz_reps, biz_err = _biz_reports(files.get("biz"), report)
    biz_kw = lambda side: dict(biz_rep=biz_reps.get(side), biz_file=files.get("biz"), biz_err=biz_err)
    if fs_type == "연결 vs 별도":
        report("연결 감사보고서 분석/풋팅 중...", 5)
        result["sections"]["consol"] = _single_doc_review(files["consol"], "연결", pm_consol, xbrl_source,
                                                           "consolidated", prior_path=files.get("prior_consol"),
                                                           alt_path=files.get("consol_alt"), **biz_kw("연결"))
        report("별도 감사보고서 분석/풋팅 중...", 40)
        result["sections"]["separate"] = _single_doc_review(files["separate"], "별도", pm_separate,
                                                             xbrl_source, "separate", prior_path=files.get("prior_separate"),
                                                             alt_path=files.get("separate_alt"), **biz_kw("별도"))
        report("연결 vs 별도 비교 중...", 75)
        cdoc = pdf_utils.load_pdf(files["consol"], extract_tables=False)
        sdoc = pdf_utils.load_pdf(files["separate"], extract_tables=False)
        cvs = compare_consol_separate(cdoc.pages, sdoc.pages)
        cvs["amount_comparison"] = af.compare_consol_separate_amounts(result["sections"]["consol"]["footing"],
                                                                      result["sections"]["separate"]["footing"])
        result["sections"]["consol_vs_sep"] = cvs
        docs = [result["sections"]["consol"], result["sections"]["separate"]]
    else:
        report(f"{fs_type} 감사보고서 분석/풋팅 중...", 10)
        pm = se._resolve_pm(fs_type, pm_consol, pm_separate)
        result["sections"]["single"] = _single_doc_review(files["main"], fs_type, pm, xbrl_source,
                                                          se.FS_TYPE_TO_XBRL_KIND.get(fs_type),
                                                          prior_path=files.get("prior_main"),
                                                          alt_path=files.get("main_alt"),
                                                          **biz_kw("연결" if fs_type == "연결" else "별도"))
        docs = [result["sections"]["single"]]
    # 사업보고서 기타 대사(요약재무정보·배당·V. 회계감사인의 감사의견 등·내부회계) - 회사 단위라 연결/별도 행을 각 구역에 나눠 붙임
    if files.get("biz") and biz_reps.get("_pages"):
        try:
            from .rules import biz_other as bo
            secs = result["sections"]
            side_sec = ({"연결": "consol", "별도": "separate"} if fs_type == "연결 vs 별도" else
                        {("연결" if fs_type == "연결" else "별도"): "single"})
            audit = {k: secs[v]["footing"] for k, v in side_sec.items()}
            ov = {k: secs[v]["overview"] for k, v in side_sec.items()}
            rows = bo.check(biz_reps["_pages"], audit, ov)
            for side, key in side_sec.items():
                mine = [r for r in rows if r["stmt"] == side or (r["stmt"] == "공통" and key in ("separate", "single"))]
                secs[key]["biz_other"] = mine
                secs[key]["footing_summary"].append(bo.summary(mine))
        except Exception as e:  # noqa: BLE001
            for d in docs:
                d["footing_errors"].append(f"사업보고서 기타 대사 실패: {type(e).__name__}: {e}")
        # 사업보고서 항목별 대사(I~XII장, 사용자 검토표 기준) - 연결 항목은 연결(없으면 개별) 감사보고서, IX·XII-3은 별도
        try:
            from .rules import biz_review as bv
            rows = bv.check(biz_reps["_pages"], audit)
            for side, key in side_sec.items():
                if len(side_sec) == 1:
                    mine = rows
                else:
                    mine = [r for r in rows if (r["stmt"] == "연결") == (side == "연결")]
                secs[key]["biz_review"] = mine
                secs[key]["footing_summary"].append(bv.summary(mine))
        except Exception as e:  # noqa: BLE001
            for d in docs:
                d["footing_errors"].append(f"사업보고서 항목별 대사 실패: {type(e).__name__}: {e}")
    # 당기·전기를 바꿔 처리한 경우 개요 시트의 '전기:' 파일명 옆에 표시
    for key, lbl in (("consol", "연결"), ("separate", "별도"), ("single", fs_type)):
        pr = (result["sections"].get(key) or {}).get("prior")
        if pr and lbl in swapped:
            pr["file"] = f"{pr['file']} ※ 업로드 순서와 반대 → 기수·기간이 큰 파일을 당기로 처리"

    kw_set = {f["keyword"] for d in docs for f in d["accounting_changes"]}
    if kw_set and any(f for _l, f in ref_sources):
        report("참조자료 검색 중...", 85)
        result["sections"]["reference_matches"] = search_sources(
            ref_sources, sorted(kw_set)[:15], progress_cb=lambda fr: report("참조자료 인덱싱 중...", 85 + fr * 14))
    else:
        result["sections"]["reference_matches"] = {}
    report("완료", 100)
    return result
