"""업로드한 파일을 한 번에 받아 자동 분류한다.

파일 유형(PDF / DART 원문 .dsd·XML / XBRL ZIP)·연결/별도·당기/전기를 파일명이 아니라 내용으로 판단해
리뷰 엔진의 입력 칸(consol / separate / prior_consol / prior_separate / main / prior_main)에 배정한다.

  - 연결/별도: PDF·원문은 표지('연결재무제표에 대한 감사보고서'), 원문은 문서명(DOCUMENT-NAME) 우선.
    XBRL ZIP 하나에는 연결·별도가 함께 들어 있으므로 두 칸 모두의 후보가 된다.
  - 당기/전기: 재무제표 표지의 기수(제 17 기)·회계기간 종료일이 큰 쪽이 당기.
  - 같은 칸에 여러 형식이 있으면 원문(.dsd) > PDF > XBRL 순으로 분석 원본을 고르고,
    당기 XBRL은 'PDF·원문 ↔ XBRL 계정 대사 / 증감분석' 보조자료로도 쓴다.
"""
from __future__ import annotations

import os
import re
import zipfile

from . import doc_sources as ds

PRIORITY = {'dsd': 0, 'pdf': 1, 'xbrl': 2}
SLOT_LABEL = {'consol': '당기 연결', 'separate': '당기 별도', 'prior_consol': '전기 연결',
              'prior_separate': '전기 별도', 'main': '당기', 'prior_main': '전기',
              'consol_alt': '당기 연결(PDF↔원문 대사용)', 'separate_alt': '당기 별도(PDF↔원문 대사용)',
              'main_alt': '당기(PDF↔원문 대사용)', 'biz': '사업보고서(감사보고서와 대사)'}


def _first_texts(path: str, kind: str, n: int = 15) -> list:
    if kind == 'pdf':
        try:
            from pypdf import PdfReader
            r = PdfReader(path)
            return [(r.pages[i].extract_text() or '') for i in range(min(n, len(r.pages)))]
        except Exception:  # noqa: BLE001
            return []
    try:
        return ds.page_texts(ds.layout_pages(path) or [])[:n]
    except Exception:  # noqa: BLE001
        return []


def _dsd_docname(path: str) -> str:
    try:
        txt = ds._read_dart_xml(path)[:5000]
    except Exception:  # noqa: BLE001
        return ''
    m = re.search(r'<DOCUMENT-NAME[^>]*>([^<]+)</DOCUMENT-NAME>', txt)
    return (m.group(1) if m else '').replace(' ', '')


def _is_consolidated(texts: list) -> bool | None:
    head = re.sub(r'\s+', '', '\n'.join(texts[:3]))
    if re.search(r'연결재무제표에대한|연결감사보고서|연결재무상태표', head):
        return True
    if re.search(r'재무제표에대한감사보고서|감사보고서', head):
        return False
    return None


def _xbrl_info(path: str) -> dict:
    """XBRL ZIP: 당기 기수·종료일, 연결/별도 포함 여부."""
    from .xbrl_render import Renderer
    out = {'term': 0, 'end': 0, 'has': []}
    for k in ('consolidated', 'separate'):
        try:
            r = Renderer(path, k)
        except Exception:  # noqa: BLE001
            continue
        if any(code[1] == '2' for code, _d, _u in r.roles()):
            out['has'].append(k)
            out['term'] = r.term or out['term']
            out['end'] = int(r.cur_end.replace('-', '')) if r.cur_end else out['end']
    return out


def _is_business_report(path: str, kind: str) -> bool:
    """사업보고서(반기·분기보고서 포함): 표지·목차에 '사업보고서'와 'I. 회사의 개요'·'III. 재무에 관한 사항'."""
    if kind == 'dsd':
        dn = _dsd_docname(path)
        if dn:
            return bool(re.search(r'사업보고서|반기보고서|분기보고서', dn))
    head = re.sub(r'\s+', '', '\n'.join(_first_texts(path, kind, 3)))
    return bool(re.search(r'사업보고서|반기보고서|분기보고서', head)) and \
        bool(re.search(r'회사의개요|재무에관한사항', head))


def describe(path: str) -> dict:
    """{'path','name','kind','kind_label','consol'(True/False/None),'term','end','xbrl_has','biz'}"""
    kind = ds.detect_kind(path)
    info = {'path': path, 'name': os.path.basename(path), 'kind': kind,
            'kind_label': ds.KIND_LABEL.get(kind, '알 수 없음'), 'consol': None, 'term': 0, 'end': 0, 'xbrl_has': [],
            'biz': False}
    if kind in ('pdf', 'dsd') and _is_business_report(path, kind):
        info['biz'] = True
        info['kind_label'] = '사업보고서 ' + info['kind_label']
        return info
    if kind == 'xbrl':
        x = _xbrl_info(path)
        info.update(term=x['term'], end=x['end'], xbrl_has=x['has'])
        return info
    if kind not in ('pdf', 'dsd'):
        return info
    from .audit_engine import report_period_key
    info['term'], info['end'] = report_period_key(path)
    if kind == 'dsd':
        dn = _dsd_docname(path)
        if dn:
            info['consol'] = dn.startswith('연결')
    if info['consol'] is None:
        info['consol'] = _is_consolidated(_first_texts(path, kind, 3))
    return info


def classify(paths: list) -> dict:
    """여러 파일 → {'fs_type', 'files': {칸: 경로}, 'xbrl_source', 'items': [describe…], 'assign': [(칸, 이름, 형식)], 'warnings'}"""
    items = [describe(p) for p in paths]
    warnings = [f"'{it['name']}': 감사보고서 PDF·DART 원문(.dsd)·XBRL ZIP이 아니어서 제외" for it in items if it['kind'] == 'unknown']
    biz = [it for it in items if it.get('biz')]
    items_ok = [it for it in items if it['kind'] != 'unknown' and not it.get('biz')]
    keyf = lambda it: (it['term'], it['end'])
    cur_key = max((keyf(it) for it in items_ok), default=(0, 0))
    # 기수를 못 읽은 파일(0)은 당기로 본다
    cand = {}   # (연결?, 당기?) -> [items]
    for it in items_ok:
        is_cur = keyf(it) == cur_key or it['term'] == 0
        kinds = []
        if it['kind'] == 'xbrl':
            kinds = [k == 'consolidated' for k in it['xbrl_has']]
        elif it['consol'] is not None:
            kinds = [it['consol']]
        else:
            warnings.append(f"'{it['name']}': 연결/별도를 판단하지 못해 별도로 처리")
            kinds = [False]
        for c in kinds:
            cand.setdefault((c, is_cur), []).append(it)
    has_c = (True, True) in cand
    has_s = (False, True) in cand
    if has_c and has_s:
        fs_type = '연결 vs 별도'
        slots = {(True, True): 'consol', (False, True): 'separate', (True, False): 'prior_consol', (False, False): 'prior_separate'}
    elif has_c:
        fs_type = '연결'
        slots = {(True, True): 'main', (True, False): 'prior_main'}
    else:
        fs_type = '별도'
        slots = {(False, True): 'main', (False, False): 'prior_main'}
    files, assign, xbrl_source = {}, [], None
    for key, slot in slots.items():
        lst = sorted(cand.get(key, []), key=lambda it: PRIORITY[it['kind']])
        if not lst:
            continue
        best = lst[0]
        files[slot] = ds.with_kind(best['path'], '연결' if key[0] else '별도') if best['kind'] == 'xbrl' else best['path']
        assign.append((slot, best['name'], best['kind_label']))
        for extra in lst[1:]:
            if extra['kind'] == 'xbrl' and key[1]:
                xbrl_source = extra['path']   # 당기 XBRL = 계정 대사·증감분석·주석 대사 보조자료
            elif key[1] and {best['kind'], extra['kind']} == {'dsd', 'pdf'} and f'{slot}_alt' not in files:
                files[f'{slot}_alt'] = extra['path']   # 같은 보고서의 PDF ↔ 원문 대사용
                assign.append((f'{slot}_alt', extra['name'], extra['kind_label']))
            elif extra['path'] != best['path']:
                warnings.append(f"'{extra['name']}': {SLOT_LABEL[slot]}에 '{best['name']}'({best['kind_label']})를 사용해 보조로만 둠")
    if biz:
        # 사업보고서: 감사보고서(당기)와 대사 - 여러 개면 원문 > PDF, 같은 형식이면 첫 파일
        b = sorted(biz, key=lambda it: PRIORITY.get(it['kind'], 9))[0]
        files['biz'] = b['path']
        assign.append(('biz', b['name'], b['kind_label']))
        for extra in biz:
            if extra is not b:
                warnings.append(f"'{extra['name']}': 사업보고서는 하나만 대사 - '{b['name']}' 사용")
    used = {str(v) for v in files.values()} | ({xbrl_source} if xbrl_source else set())
    for it in items_ok:
        if it['path'] not in used and not any(it['name'] in w for w in warnings):
            warnings.append(f"'{it['name']}': 배정할 칸이 없어 제외(연결/별도 구분 확인)")
    if 'consol' not in files and 'separate' not in files and 'main' not in files:
        warnings.append('당기 보고서가 없습니다.')
    return {'fs_type': fs_type, 'files': files, 'xbrl_source': xbrl_source, 'items': items, 'assign': assign,
            'warnings': warnings}
