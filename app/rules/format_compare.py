"""같은 보고서를 다른 형식으로 받은 경우의 대사.

  1) PDF ↔ DART 원문(.dsd): 공시된 PDF와 제출 원문이 같은지 - 재무제표(재무상태표·손익·현금흐름·자본변동표)와
     주석 표의 모든 숫자 칸을 같은 기간끼리 1:1로 맞춘다. 같은 문서이므로 1원 차이도 불일치.
  2) 주석 ↔ XBRL: XBRL에 태깅된 주석 표만 대상. XBRL 표는 택소노미 구조(축·구성요소)로 다시 짠 것이라
     짝을 못 찾는 칸은 '참고', 짝지은 칸의 차이는 '확인필요'(표 재구성에서 생긴 차이일 수 있음).
     재무제표 본문 ↔ XBRL은 xbrl_pdf_tieout(보고서 ↔ XBRL 대사)이 따로 한다.

결과 행: {'area','stmt','note','table','row','col','period','a','b','diff','unit','result','a_page','b_page'}
a = 분석에 쓴 보고서(원문 또는 PDF), b = 비교 대상(PDF 또는 XBRL).
"""
from __future__ import annotations

import re

from . import prior_note_compare as pnc
from .audit_footing import ROMAN

PERIODS = ('당기', '전기', None)
PLABEL = {'당기': '당기', '전기': '전기', None: '기간 표시 없음'}


def _key(lbl: str) -> str:
    return re.sub(r'\s|\(.*?\)|^[0-9]+\.|^\(\d+\)', '', ROMAN.sub('', lbl or ''))


# ------------------------------------------------------------------ 재무제표 본문
def compare_fs(a, b, a_name: str, b_name: str) -> list:
    out = []
    for code, stmt in (('BS', '재무상태표'), ('IS', '손익계산서'), ('CF', '현금흐름표')):
        ar = [r for r in a.fs_rows.get(code, []) if r['cy'] is not None or r['py'] is not None]
        br = [r for r in b.fs_rows.get(code, []) if r['cy'] is not None or r['py'] is not None]
        pair, used = {}, set()
        # 1) 같은 이름(같은 이름이 여럿이면 순서대로)  2) 이름이 달라도 당기·전기 금액이 모두 같은 행(0 아님)
        for stage in (1, 2):
            for i, r in enumerate(ar):
                if i in pair:
                    continue
                for j, p in enumerate(br):
                    if j in used:
                        continue
                    if (stage == 1 and _key(r['label']) == _key(p['label'])) or \
                            (stage == 2 and (r['cy'], r['py']) == (p['cy'], p['py']) and any((r['cy'], r['py']))):
                        pair[i] = j; used.add(j); break
        for i, r in enumerate(ar):
            p = br[pair[i]] if i in pair else None
            for per, fld in (('당기', 'cy'), ('전기', 'py')):
                av = r[fld]
                bv = p[fld] if p else None
                if av is None and bv is None:
                    continue
                if p is None:
                    res = f'{b_name}에 없음' if av else f'참고(0원 - {b_name}에 행 없음)'
                elif av is None or bv is None:
                    res = f"{b_name if bv is None else a_name}에 금액 없음"
                    res = '일치' if not (av or bv) else res
                else:
                    res = '일치' if av == bv else '불일치'
                out.append({'area': '재무제표', 'stmt': stmt, 'note': None, 'table': stmt, 'row': r['label'],
                            'col': per, 'period': per, 'a': av, 'b': bv,
                            'diff': (av - bv) if av is not None and bv is not None else None, 'unit': '',
                            'result': res, 'a_page': a.pg(r['page']) if r.get('page') else None,
                            'b_page': b.pg(p['page']) if p and p.get('page') else None})
        for j, p in enumerate(br):
            if j not in used and any(p[f] for f in ('cy', 'py')):
                out.append({'area': '재무제표', 'stmt': stmt, 'note': None, 'table': stmt, 'row': p['label'], 'col': '',
                            'period': '', 'a': None, 'b': p['cy'], 'diff': None, 'unit': '',
                            'result': f'{a_name}에 없음', 'a_page': None,
                            'b_page': b.pg(p['page']) if p.get('page') else None})
    # 자본변동표: 행(기초·변동·기말) × 열(자본 구성요소)
    sa, sb = a.sce, b.sce
    bmap, seen = {}, {}
    for r in sb.get('rows', []):
        k = (_key(r['label']), seen.get(_key(r['label']), 0)); seen[_key(r['label'])] = k[1] + 1
        bmap[k] = r
    seen = {}
    for r in sa.get('rows', []):
        k = (_key(r['label']), seen.get(_key(r['label']), 0)); seen[_key(r['label'])] = k[1] + 1
        p = bmap.get(k)
        for j, nm in enumerate(sa.get('names', [])):
            av = r['vals'][j] if j < len(r['vals']) else None
            bj = sb['names'].index(nm) if nm in sb.get('names', []) else (j if len(sb.get('names', [])) == len(sa['names']) else None)
            bv = p['vals'][bj] if p is not None and bj is not None and bj < len(p['vals']) else None
            if av is None and bv is None:
                continue
            if p is None:
                res = f'{b_name}에 없음'
            elif (av or 0) == (bv or 0):
                res = '일치'
            else:
                res = '불일치'
            out.append({'area': '재무제표', 'stmt': '자본변동표', 'note': None, 'table': '자본변동표', 'row': r['label'],
                        'col': nm, 'period': '', 'a': av, 'b': bv,
                        'diff': (av or 0) - (bv or 0) if p is not None else None, 'unit': '', 'result': res,
                        'a_page': None, 'b_page': None})
    return out


# ------------------------------------------------------------------ 주석 표
def _value_pass(ca: dict, cb: dict, pairs: dict) -> None:
    """같은 주석 안에서 금액(0 제외)이 양쪽 모두 한 번씩만 나오는 칸끼리 연결 (XBRL은 행·열 이름이 택소노미 라벨)."""
    used = set(pairs.values())
    cnt_a, cnt_b = {}, {}
    for k, (v, _) in ca.items():
        if k not in pairs and round(v) != 0:
            cnt_a.setdefault((k[0], round(v)), []).append(k)
    for k, (v, _) in cb.items():
        if k not in used and round(v) != 0:
            cnt_b.setdefault((k[0], round(v)), []).append(k)
    for g, ks in cnt_a.items():
        if len(ks) == 1 and len(cnt_b.get(g, [])) == 1:
            pairs[ks[0]] = cnt_b[g][0]


def compare_notes(a, b, a_name: str, b_name: str, xbrl: bool = False) -> list:
    rename = {pnc._clean_title(r['cur_title']): pnc._clean_title(r['prior_title'])
              for r in pnc.compare_note_lists(a, b) if r['cur_no'] and r['prior_no']}
    out = []
    for per in PERIODS:
        ca = pnc._cells(a, per)
        cb = pnc._cells(b, per)
        ca = {(rename.get(k[0], k[0]),) + k[1:]: v for k, v in ca.items()}
        pairs = {k: k for k in ca if k in cb}
        pnc._contain_pass(ca, cb, pairs, lambda k: (k[0], k[1], pnc._sp(k[4])))
        # 표 제목·구분이 달라도 (주석, 행, 열, 순번)이 양쪽 모두 유일하면 연결
        used = set(pairs.values())
        loose_b = {}
        for k in cb:
            if k not in used:
                loose_b.setdefault((k[0], pnc._sp(k[3]), pnc._sp(k[4]), k[5]), []).append(k)
        loose_a = {}
        for k in ca:
            if k not in pairs:
                loose_a.setdefault((k[0], pnc._sp(k[3]), pnc._sp(k[4]), k[5]), []).append(k)
        for g, ks in loose_a.items():
            if len(ks) == 1 and len(loose_b.get(g, [])) == 1:
                pairs[ks[0]] = loose_b[g][0]
        pnc._contain_pass(ca, cb, pairs, lambda k: (k[0],), col_too=True)
        if xbrl:
            _value_pass(ca, cb, pairs)
        used = set(pairs.values())
        for k, (av, ai) in ca.items():
            pk = pairs.get(k)
            bv, bi = cb[pk] if pk else (None, {})
            if pk is None:
                if abs(av) < 0.5:
                    continue   # 0원 칸은 한쪽에만 있어도 대사 의미 없음
                res = f'참고({b_name}에 없음 - 미태깅·표 구성 차이)' if xbrl else f'{b_name}에 없음'
            else:
                tol = 0 if not xbrl else (1000 if '천원' in (ai['unit'], bi.get('unit')) else (1e6 if '백만원' in (ai['unit'], bi.get('unit')) else 0))
                d = abs(av - bv)
                if d < 0.5:
                    res = '일치'
                elif d <= tol:
                    res = '단수차이'
                elif abs(abs(av) - abs(bv)) <= max(tol, 0.5):
                    res = '확인필요(부호 표시만 다름)'
                elif xbrl and any(abs(v2 - av) <= max(tol, 0.5) for k2, (v2, _) in cb.items()
                                  if k2[0] == pk[0] and pnc._sp(k2[3]) == pnc._sp(pk[3])):
                    # XBRL은 순액·총액·할인차금을 열로 나눠 태깅(장기미수금 순액 151,966 / 총장부금액 156,421) → 같은 행 다른 열에 있음
                    res = '일치(XBRL 같은 행의 다른 열 - 총액·순액 구분)'
                else:
                    res = '확인필요(XBRL 표 재구성 - 감사보고서로 확인)' if xbrl else '불일치'
            out.append({'area': '주석', 'stmt': '', 'note': ai['note'], 'table': ai['table'], 'row': ai['row'],
                        'col': ai['col'], 'period': PLABEL[per], 'a': ai['raw'], 'b': bi.get('raw') if pk else None,
                        'diff': (av - bv) / ({'천원': 1000, '백만원': 1e6}.get(ai['unit'], 1)) if pk else None,
                        'unit': ai['unit'], 'result': res, 'a_page': ai['page'], 'b_page': bi.get('page') if pk else None})
        if not xbrl:   # 원문·PDF는 같은 문서 → 비교 대상에만 있는 칸도 표시
            for k, (bv, bi) in cb.items():
                if k not in used and abs(bv) >= 0.5:
                    out.append({'area': '주석', 'stmt': '', 'note': bi['note'], 'table': bi['table'], 'row': bi['row'],
                                'col': bi['col'], 'period': PLABEL[per], 'a': None, 'b': bi['raw'], 'diff': None,
                                'unit': bi['unit'], 'result': f'{a_name}에 없음', 'a_page': None, 'b_page': bi['page']})
    return out


def _fix_mismatch_by_alt(rows: list) -> None:
    """한쪽에만 있는 칸(a에만 / b에만)이 같은 표·같은 금액으로 짝을 이루면 행·열 이름만 다르게 읽힌 것 → 일치(이름 차이)."""
    a_only = [r for r in rows if r['b'] is None and r['a'] is not None and r['area'] == '주석']
    b_only = [r for r in rows if r['a'] is None and r['b'] is not None and r['area'] == '주석']
    pool = {}
    for r in b_only:
        pool.setdefault((r['note'], r['period'], r['b']), []).append(r)
    for r in a_only:
        lst = pool.get((r['note'], r['period'], r['a']))
        if lst:
            m = lst.pop(0)
            r['b'], r['b_page'], r['diff'] = m['b'], m['b_page'], 0
            r['result'] = f"일치(행·열 이름이 다르게 읽힘: '{m['row']}' / '{m['col']}')"
            rows.remove(m)


def _explain_by_presence(rows: list, a_name: str, b_name: str) -> None:
    """같은 문서끼리 비교: 짝이 어긋난 칸이라도 그 숫자가 상대 쪽 같은 주석·같은 기간에 (같은 횟수 이상) 있으면
    행·열 위치를 다르게 읽은 것(PDF 줄바꿈 등)이지 숫자가 다른 게 아니다. 남는 차이만 불일치로 둔다."""
    from collections import Counter
    ca, cb = {}, {}
    for r in rows:
        if r['area'] != '주석':
            continue
        # 한쪽이 표 기간(당기/전기)을 못 읽어 '기간 표시 없음'이 될 수 있으므로 주석 단위로 모은다
        g = r['note']
        if r['a'] not in (None, 0):
            ca.setdefault(g, Counter())[round(r['a'])] += 1
        if r['b'] not in (None, 0):
            cb.setdefault(g, Counter())[round(r['b'])] += 1
    for r in rows:
        if r['area'] != '주석' or r['result'].startswith(('일치', '단수')):
            continue
        g = r['note']
        ok_a = r['a'] in (None, 0) or cb.get(g, Counter())[round(r['a'])] >= ca.get(g, Counter())[round(r['a'])]
        ok_b = r['b'] in (None, 0) or ca.get(g, Counter())[round(r['b'])] >= cb.get(g, Counter())[round(r['b'])]
        one = r['a'] if r['b'] is None else (r['b'] if r['a'] is None else None)
        if ok_a and ok_b:
            r['result'] = '일치(같은 숫자가 양쪽에 있음 - 행·열 위치만 다르게 읽힘)'
        elif one is not None and abs(one) < 100 and float(one).is_integer():
            r['result'] = '참고(수준·일수 등 금액이 아닌 숫자를 한쪽만 읽음)'
        elif r['result'] == '불일치' and r['a'] in (None, 0) and r['b'] is not None and abs(r['b']) < 100:
            r['result'] = '참고(수준·일수 등 금액이 아닌 숫자를 한쪽만 읽음)'
        elif r['result'] == '불일치' and not (r['a'] and r['b'] and not ok_a and not ok_b):
            r['result'] = f'확인필요(한쪽만 읽힌 숫자 - {a_name}·{b_name} 해당 칸 확인)'
        elif r['result'].endswith('에 없음'):
            r['result'] = f"확인필요({r['result']} - 해당 칸 확인)"


def compare_pdf_dsd(dsd_rep, pdf_rep) -> list:
    rows = compare_fs(dsd_rep, pdf_rep, '원문', 'PDF') + compare_notes(dsd_rep, pdf_rep, '원문', 'PDF')
    _fix_mismatch_by_alt(rows)
    _explain_by_presence(rows, '원문', 'PDF')
    return _sort(rows)


def compare_notes_xbrl(rep, xbrl_rep, rep_name: str) -> list:
    return _sort(compare_notes(rep, xbrl_rep, rep_name, 'XBRL', xbrl=True))


def _sort(rows: list) -> list:
    pri = lambda r: (0 if r['result'] == '불일치' else 1 if r['result'].startswith('확인필요') else
                     3 if r['result'].startswith(('일치', '단수')) else 2)
    return sorted(rows, key=lambda r: (pri(r), r['area'] != '재무제표', r['note'] or 0))


def summary(rows: list, area: str) -> dict:
    res = [r['result'] for r in rows]
    return {'area': area, 'total': len(res), 'ok': sum(1 for x in res if x.startswith('일치')),
            'rounding': res.count('단수차이'), 'mismatch': res.count('불일치'),
            'other': sum(1 for x in res if not x.startswith(('일치', '단수')) and x != '불일치')}


def add_sheet(wb, name: str, rows: list, a_name: str, b_name: str, title: str) -> None:
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.formatting.rule import FormulaRule
    ws = wb.create_sheet(name[:31])
    ws.append([title])
    ws['A1'].font = Font(name='Arial', bold=True, size=11)
    hdr = ['구분', '재무제표/주석', '표', '행', '열', '기간', f'{a_name} 금액', f'{b_name} 금액', '차이', '단위', '결과',
           f'{a_name} 페이지', f'{b_name} 페이지']
    ws.append(hdr)
    for c in ws[2]:
        c.font = Font(name='Arial', bold=True, color='FFFFFF'); c.fill = PatternFill('solid', start_color='1F3864')
        c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    for r in rows:
        ws.append([r['area'], r['stmt'] or (f"주석 {r['note']}" if r['note'] is not None else ''), r['table'], r['row'],
                   r['col'], r['period'], r['a'], r['b'], r['diff'], r['unit'], r['result'], r['a_page'], r['b_page']])
    for row in ws.iter_rows(min_row=3, min_col=7, max_col=9):
        for c in row:
            c.number_format = '#,##0;(#,##0);"-"'
    for col, w in zip('ABCDEFGHIJKLM', (8, 14, 30, 30, 18, 10, 16, 16, 12, 6, 34, 8, 8)):
        ws.column_dimensions[col].width = w
    n = ws.max_row
    if n >= 3:
        rng = f'A3:M{n}'
        ws.conditional_formatting.add(rng, FormulaRule(formula=['$K3="불일치"'], fill=PatternFill('solid', start_color='F8CBAD')))
        ws.conditional_formatting.add(rng, FormulaRule(formula=['LEFT($K3,4)="확인필요"'], fill=PatternFill('solid', start_color='FFF2CC')))
    ws.freeze_panes = 'A3'
    ws.auto_filter.ref = f'A2:M{max(n, 2)}'
