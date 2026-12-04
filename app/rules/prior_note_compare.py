"""당기 감사보고서 ↔ 전기 감사보고서 주석 비교.

1) 주석 목록 비교: 제목으로 짝을 지어 유지 / 번호변경 / 제목변경 / 당기 신설 / 당기 삭제 판정
2) 주석 숫자 대사: 당기 보고서 주석 표의 '전기' 금액 = 전기 보고서 같은 표의 '당기' 금액

표의 각 숫자 칸에 기간(당기/전기)을 붙이는 순서
  - 열 이름에 '당기'/'전기'가 있으면 그 열의 기간 (예: 당기말 | 전기말)
  - 아니면 표 안의 기간 머리행 (예: '당기말' 행 아래 ~ '전기말' 행 전까지)
  - 아니면 표 제목 '1) 당기' / '(2) 전기'
기간을 정할 수 없는 표(특정 시점 현황 등)는 대사 대상에서 제외한다.
짝짓기 키 = (주석, 표 제목[번호·기간어 제거], 구분 머리행, 행 라벨, 열 이름[기간어 제거], 같은 키 내 순번)
"""
import re
from difflib import SequenceMatcher

from .audit_footing import norm

PERIOD_WORDS = re.compile(r'(당기말|전기말|당기초|전기초|당기|전기|기말|기초)')
PERIOD_ROW = {'당기', '당기말', '전기', '전기말'}
# 계정명 안의 '당기/전기'(당기손익-공정가치, 당기법인세 등) - 열 기간 판단에서 제외
ACCT_PERIOD = re.compile(r'(당기|전기)(손익|순이익|순손실|순손익|법인세)')


def _clean_title(t: str) -> str:
    t = re.sub(r'^\(?\d+\)\s*', '', t or '')
    t = re.sub(r'[\s()\[\]<>:·ㆍ,\-]', '', t)
    return t


def _sim(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


def compare_note_lists(cur, prior) -> list:
    """returns [{'cur_no','cur_title','prior_no','prior_title','status'}]"""
    cl, pl = getattr(cur, 'note_index', []), getattr(prior, 'note_index', [])
    used, out = set(), []
    for c in cl:
        ck = _clean_title(c['title'])
        best, score = None, 0.0
        for i, p in enumerate(pl):
            if i in used:
                continue
            sc = 1.0 if _clean_title(p['title']) == ck else _sim(ck, _clean_title(p['title']))
            if sc > score:
                best, score = i, sc
        if best is not None and score >= 0.72:
            used.add(best)
            p = pl[best]
            if score < 1.0:
                st = '제목변경'
            elif p['no'] != c['no']:
                st = '번호변경'
            else:
                st = '유지'
            out.append({'cur_no': c['no'], 'cur_title': c['title'], 'prior_no': p['no'], 'prior_title': p['title'],
                        'status': st, 'cur_page': cur.pg(c['page']), 'prior_page': prior.pg(p['page'])})
        else:
            out.append({'cur_no': c['no'], 'cur_title': c['title'], 'prior_no': None, 'prior_title': '',
                        'status': '당기 신설', 'cur_page': cur.pg(c['page']), 'prior_page': None})
    for i, p in enumerate(pl):
        if i not in used:
            out.append({'cur_no': None, 'cur_title': '', 'prior_no': p['no'], 'prior_title': p['title'],
                        'status': '당기 삭제', 'cur_page': None, 'prior_page': prior.pg(p['page'])})
    out.sort(key=lambda r: (r['cur_no'] if r['cur_no'] is not None else 999, r['prior_no'] or 0))
    return out


def _cells(rep, want: str) -> dict:
    """{(note_title_key, table_key, section, row, col, occ): (value_in_won, info)} - 기간이 want 인 칸만."""
    out = {}
    for t in rep.note_tables:
        if not t['cols']:
            continue
        scale = {'천원': 1000, '백만원': 1e6, '원': 1}.get(t['unit'], 1)
        ttag = rep.period_tag(t)
        tkey = _clean_title(PERIOD_WORDS.sub('', t.get('sub', ''))) + '/' + _clean_title(PERIOD_WORDS.sub('', t.get('subsub', '')))
        nkey = _clean_title(t['note_title'])
        colp, colk = [], []
        for nm in t['colnames']:
            n = (nm or '').replace(' ', '')
            # '당기손익-공정가치', '당기법인세' 같은 계정명 속 '당기/전기'는 기간이 아님
            np_ = ACCT_PERIOD.sub('', n)
            p_ = '전기' if '전기' in np_ else ('당기' if '당기' in np_ else None)
            # 2단 머리글(당기말 → 유동|비유동): 앞 열이 '기간+하위항목'이면 기간어 없는 다음 열도 같은 기간
            if p_ is None and colp and colp[-1] and colk and colk[-1] != '금액':
                p_ = colp[-1]
            colp.append(p_)
            n2 = re.sub(r'^(구분|과목|항목|내역|계정)', '', PERIOD_WORDS.sub('', n))
            colk.append(n2 or '금액')
        # 2단 머리글(판매비와관리비|제조원가|합계 → 각각 당기|전기)에서 묶음 이름을 못 읽어 열 이름이 기간어뿐인 열은
        # 같은 기간 안의 순번을 붙여 구분 (다른 묶음의 '당기' 열과 잘못 짝지어지는 것 방지)
        bare = [(nm or '').replace(' ', '') in ('당기', '전기') for nm in t['colnames']]
        if any(bare) and any(k != '금액' for k in colk):
            for p_ in ('당기', '전기'):
                idx = [j for j, x in enumerate(colp) if x == p_]
                if len(idx) >= 2:
                    for o, j in enumerate(idx):
                        if colk[j] == '금액' and bare[j]:
                            colk[j] = f'금액#{o + 1}'
        row_period, section, seen = None, '', {}
        prev = None
        for r in t['rows']:
            if not r['nums']:
                lab = re.sub(r'[<>()\[\]]', '', r['n'])
                if lab in PERIOD_ROW:
                    row_period = '전기' if '전기' in lab else '당기'
                    section, seen = '', {}
                elif r['label'] and len(r['n']) <= 30 and not PERIOD_WORDS.search(r['n']) and \
                        not (prev is not None and prev['nums'] and not rep.is_total(prev['n'])):
                    # 기간어가 든 행(열 머리글)은 구분으로 보지 않음.
                    # 금액 행 바로 뒤의 빈 행(예: 금액 없이 이름만 있는 '단기금융상품')은 구분 머리글이 아니라 빈 항목
                    section = r['n']
                prev = r
                continue
            prev = r
            vec = rep._rowvec(t, r)
            # 이자율·지분율처럼 소수점이 있는 숫자(8.00, 5.16)는 금액이 아니므로 대사하지 않음
            for v_, x_, txt_ in r['nums']:
                if '.' in txt_ and t['unit'] in ('천원', '원', '백만원'):
                    j_ = rep._col_of(t, x_)
                    if j_ is not None:
                        vec.pop(j_, None)
            for j, v in vec.items():
                per = colp[j] if j < len(colp) and colp[j] else (row_period or ttag)
                if per != want:
                    continue
                base = (nkey, tkey, section, r['n'], colk[j] if j < len(colk) else f'열{j + 1}')
                occ = seen.get(base, 0); seen[base] = occ + 1
                out[base + (occ,)] = (v * scale, {'note': t['note'], 'note_title': t['note_title'], 'table': t['title'],
                                                  'row': r['label'], 'col': t['colnames'][j] if j < len(t['colnames']) else '',
                                                  'page': rep.pg(r['page']), 'unit': t['unit'], 'raw': v, 'tid': t['id']})
    return out


def compare_note_numbers(cur, prior, note_pairs: list) -> list:
    """당기 보고서의 전기 칸 ↔ 전기 보고서의 당기 칸. note_pairs: compare_note_lists 결과(제목변경 주석 연결용)."""
    rename = {_clean_title(r['cur_title']): _clean_title(r['prior_title']) for r in note_pairs if r['cur_no'] and r['prior_no']}
    c_cells = _cells(cur, '전기')
    p_cells = _cells(prior, '당기')
    # 당기보고서 같은 칸의 당기금액 (0원 처리 기준: 당기·전기 모두 0이면 제외, 한쪽이라도 금액이 있으면 대사)
    c_cy = _cells(cur, '당기')
    for k, (v, info) in c_cells.items():
        info['cy_val'] = c_cy[k][0] if k in c_cy else None
    # 제목이 바뀐 주석은 전기 제목 키로 맞춤
    c_cells = {(rename.get(k[0], k[0]),) + k[1:]: v for k, v in c_cells.items()}
    # 표 제목이 조금 바뀐 경우: 같은 주석 안에서 표 키를 유사도로 연결
    p_tables = {}
    for k in p_cells:
        p_tables.setdefault(k[0], set()).add(k[1])
    tmap = {}
    for k in c_cells:
        if k[1] in p_tables.get(k[0], set()):
            continue
        cands = p_tables.get(k[0], set())
        best = max(cands, key=lambda x: _sim(k[1], x), default=None)
        if best is not None and _sim(k[1], best) >= 0.7:
            tmap[(k[0], k[1])] = best
    c_cells = {(k[0], tmap.get((k[0], k[1]), k[1])) + k[2:]: v for k, v in c_cells.items()}
    # 같은 (표, 구분, 행, 열)이 여러 번 나오는 경우(같은 이름의 차입처 등) 순번 대신 금액이 같은 칸끼리 먼저 짝짓기
    def regroup(cells):
        g = {}
        for k, v in cells.items():
            g.setdefault(k[:-1], []).append((k, v))
        return g
    cg, pg_ = regroup(c_cells), regroup(p_cells)
    pairs = {}
    for base, citems in cg.items():
        pitems = list(pg_.get(base, []))
        if len(citems) == 1 and len(pitems) == 1:
            pairs[citems[0][0]] = pitems[0][0]; continue
        free = list(pitems)
        rest = []
        for ck, (cv, ci) in citems:
            hit = next((pk for pk, (pv, pi) in free if abs(pv - cv) < 0.5), None)
            if hit is not None:
                pairs[ck] = hit; free = [x for x in free if x[0] != hit]
            else:
                rest.append(ck)
        if len(rest) == 1 and len(free) == 1 and len(citems) == 1:
            pairs[rest[0]] = free[0][0]   # 동일 이름 행이 여럿이면 금액이 다른 나머지는 순서로 억지로 짝짓지 않음(오탐 방지)
    # 1.5차: 행 이름이 한쪽에 포함된 경우(원문은 '그레이츠 강남 담보대출(후순위) 신한캐피탈㈜'처럼 셀 전체,
    #        PDF는 줄바꿈으로 '신한캐피탈㈜'만) → 같은 표·같은 열·같은 금액(0 제외)이고 양쪽 모두 유일하면 연결
    _contain_pass(c_cells, p_cells, pairs, lambda k: (k[0], k[1], _sp(k[4])))
    # 2차: 표 제목이 달라 못 찾은 칸 → 같은 주석 안에서 (구분, 행, 열, 순번)이 양쪽 모두 유일하면 연결
    pk_used = set(pairs.values())
    def loose(k):
        return (k[0],) + k[2:]
    cl, pl = {}, {}
    for k in c_cells:
        if k not in pairs:
            cl.setdefault(loose(k), []).append(k)
    for k in p_cells:
        if k not in pk_used:
            pl.setdefault(loose(k), []).append(k)
    for lk, cks in cl.items():
        if len(cks) == 1 and len(pl.get(lk, [])) == 1:
            pairs[cks[0]] = pl[lk][0]
    # 3차: 같은 표 안에서 구분(섹션) 문맥만 달라 못 찾은 칸 → (주석, 표, 행, 열, 순번)이 양쪽 모두 유일하면 연결
    pk_used = set(pairs.values())
    def nosec(k):
        return k[:2] + k[3:]
    cl, pl = {}, {}
    for k in c_cells:
        if k not in pairs:
            cl.setdefault(nosec(k), []).append(k)
    for k in p_cells:
        if k not in pk_used:
            pl.setdefault(nosec(k), []).append(k)
    for lk, cks in cl.items():
        if len(cks) == 1 and len(pl.get(lk, [])) == 1:
            pairs[cks[0]] = pl[lk][0]
    # 4차·5차: 같은 주석·같은 표 안에서 금액이 같은 칸 연결 (양쪽 모두 유일할 때만)
    #   4차 = 행 이름(각주표시 (*1) 제거)이 같고 금액이 같음 → 열 머리글 문구·비율(%)만 다른 경우
    #   5차 = 열 이름이 같고 금액이 같음(0 제외) → 계정명 변경(장단기→장기), 회사명이 행에 붙은 경우 등
    foot = lambda s: re.sub(r'\(\*[^)]*\)|\*\d+', '', s)
    colk_ = lambda s: re.sub(r'-?\d+(\.\d+)?%', '', s)
    paren = lambda s: re.sub(r'\(.*?\)|\*\d+', '', s)   # 괄호 안 문구 전체 제거: '대손설정(환입)' = '대손설정'
    for keyf, nonzero in ((lambda k, v: (k[0], k[1], foot(k[3]), round(v)), False),
                          (lambda k, v: (k[0], k[1], colk_(k[4]), round(v)), True),
                          # 표 제목이 해마다 달라 표 키가 안 맞는 경우: 같은 주석 안 행 이름+금액
                          (lambda k, v: (k[0], paren(k[3]), round(v)), True),
                          # 주석 통합·분리(예: 전기 '8.선급금' → 당기 '9.기타자산'): 주석과 무관하게 행 이름+금액
                          (lambda k, v: (paren(k[3]), round(v)), True)):
        pk_used = set(pairs.values())
        cl, pl = {}, {}
        for k, (v, _) in c_cells.items():
            if k not in pairs and not (nonzero and round(v) == 0):
                cl.setdefault(keyf(k, v), []).append(k)
        for k, (v, _) in p_cells.items():
            if k not in pk_used and not (nonzero and round(v) == 0):
                pl.setdefault(keyf(k, v), []).append(k)
        for lk, cks in cl.items():
            if len(cks) == 1 and len(pl.get(lk, [])) == 1:
                pairs[cks[0]] = pl[lk][0]
    # 5.5차: 같은 주석 안에서 행·열 이름이 한쪽에 포함되고 금액이 같은 칸 (회사명 열 '㈜신한알파광교위탁관리 부동산투자회' 등)
    _contain_pass(c_cells, p_cells, pairs, lambda k: (k[0],), col_too=True)
    # 6차: 행 이름이 바뀐 행 - 이미 짝지어진 칸으로 '당기 행 ↔ 전기 행' 대응을 알면, 같은 행의 나머지 칸(0 포함)을 열 기준으로 연결
    alias, bad = {}, set()
    for ck, pk in pairs.items():
        a = (ck[0], ck[1], ck[3])
        if a in alias and alias[a] != pk[3]:
            bad.add(a)
        alias.setdefault(a, pk[3])
    pk_used = set(pairs.values())
    cl, pl = {}, {}
    for k in c_cells:
        a = (k[0], k[1], k[3])
        if k not in pairs and a in alias and a not in bad and alias[a] != k[3]:
            cl.setdefault((k[0], k[1], alias[a], k[4], k[5]), []).append(k)
    for k in p_cells:
        if k not in pk_used:
            pl.setdefault((k[0], k[1], k[3], k[4], k[5]), []).append(k)
    for lk, cks in cl.items():
        if len(cks) == 1 and len(pl.get(lk, [])) == 1:
            pairs[cks[0]] = pl[lk][0]
    out, used = [], set()
    for k, (cv, ci) in c_cells.items():
        n_before = len(out)
        pk = pairs.get(k)
        pv = p_cells.get(pk) if pk else None
        # 당기보고서 기준 (사용자 기준):
        #  - 당기 0 · 전기 0 → 공시 불필요, 제외 (단, 전기보고서 당기금액이 있으면 불일치로 대사)
        #  - 당기 금액 있음 · 전기 0 → 전기보고서 당기금액도 0(또는 해당 칸 없음)이면 '일치', 금액이 있으면 '불일치'
        #  - 전기 금액 있음 → 전기보고서 당기금액과 대사
        if abs(cv) < 0.5 and (pv is None or abs(pv[0]) < 0.5):
            cyv = ci.get('cy_val')
            if pv is not None:
                used.add(pk)
            if cyv is None or abs(cyv) < 0.5:
                continue
            out.append({'note': ci['note'], 'note_title': ci['note_title'], 'table': ci['table'], 'row': ci['row'],
                        'col': ci['col'], 'unit': ci['unit'], 'cur_prior': ci['raw'], 'prior_cur': 0 if pv is not None else None,
                        'cur_tid': ci.get('tid'),
                        'cur_page': ci['page'], 'prior_page': pv[1].get('page') if pv else None,
                        'prior_note': pv[1].get('note') if pv else None, 'prior_row': pv[1].get('row') if pv else None,
                        'prior_note_title': pv[1].get('note_title') if pv else None,
                        'result': '일치' if pv is not None else '일치(전기 0원 - 전기보고서 미공시)'})
            continue
        if pv is None:
            res, pval, pinfo = '전기보고서에 없음(신설·재분류·표 형식 변경 확인)', None, {}
        else:
            used.add(pk)
            pval, pinfo = pv
            tol = 1000 if ci['unit'] == '천원' or pinfo.get('unit') == '천원' else 1
            d = abs(cv - pval)
            res = '일치' if d == 0 else ('단수차이' if d <= tol else '불일치(재작성·재분류 확인)')
            if res.startswith('불일치') and ci['unit'] != pinfo.get('unit') and abs(ci['raw'] - pinfo.get('raw', 0)) < 0.5:
                res = f"확인필요(숫자는 같고 단위 표기만 다름: 당기보고서 {ci['unit']} / 전기보고서 {pinfo.get('unit')})"
            elif res.startswith('불일치') and abs(abs(cv) - abs(pval)) <= tol and cv * pval < 0:
                res = '확인필요(금액은 같고 부호 표시만 다름)'
        out.append({'note': ci['note'], 'note_title': ci['note_title'], 'table': ci['table'], 'row': ci['row'],
                    'col': ci['col'], 'unit': ci['unit'], 'cur_prior': ci['raw'], 'cur_tid': ci.get('tid'),
                    'prior_cur': pinfo.get('raw') if pv else None, 'cur_page': ci['page'],
                    'prior_page': pinfo.get('page') if pv else None,
                    'prior_note': pinfo.get('note') if pv else None, 'prior_row': pinfo.get('row') if pv else None,
                    'prior_note_title': pinfo.get('note_title') if pv else None,
                    'result': res, '_k': k, '_v': cv, '_pv': pval})
    for k, (pv, pi) in p_cells.items():
        # 전기보고서에만 있는 칸: 당기보고서 기준 대사 대상이 아니므로 결과에서는 뺀다(아래 후처리에서 짝 찾기용으로만 사용)
        if k not in used and abs(pv) >= 0.5:
            out.append({'_k': k, '_pv': pv, 'note': None, 'note_title': pi['note_title'], 'table': pi['table'], 'row': pi['row'], 'col': pi['col'],
                        'unit': pi['unit'], 'cur_prior': None, 'prior_cur': pi['raw'], 'cur_page': None,
                        'prior_page': pi['page'], 'prior_note': pi['note'],
                        'result': '당기보고서에 없음(삭제·통합·표 형식 변경 확인)'})
    # 후처리: 여러 줄 셀 때문에 '구분' 문맥이 해마다 달라 잘못 짝지어진 불일치 → 같은 표·행·열에서 같은 금액이 있으면 일치로 정정
    by_loose = {}
    for k, (pv, pi) in p_cells.items():
        by_loose.setdefault((k[0], k[1], k[3], k[4]), []).append((k, pv))
    unpaired_prior = {id(r): r for r in out if r['cur_prior'] is None}
    ckey = {}
    for k, (cv, ci) in c_cells.items():
        ckey[(ci['note'], ci['table'], ci['row'], ci['col'], ci['raw'])] = k
    for r in out:
        if not r['result'].startswith('불일치'):
            continue
        k = ckey.get((r['note'], r['table'], r['row'], r['col'], r['cur_prior']))
        if not k:
            continue
        scale = {'천원': 1000, '백만원': 1e6, '원': 1}.get(r['unit'], 1)
        alt = [pv for pk, pv in by_loose.get((k[0], k[1], k[3], k[4]), []) if abs(pv - r['cur_prior'] * scale) < 0.5]
        if alt:
            r['result'] = '일치'
            r['prior_cur'] = r['cur_prior']
            for x in list(unpaired_prior.values()):
                if x['row'] == r['row'] and x['col'] == r['col'] and x['prior_cur'] == r['cur_prior']:
                    out.remove(x); unpaired_prior.pop(id(x)); break
    _note_reclass(out)
    out = [r for r in out if r['cur_prior'] is not None]   # 당기보고서 기준 - 전기보고서에만 있는 칸은 결과에서 제외
    for r in out:
        for x in ('_k', '_v', '_pv'):
            r.pop(x, None)
    out += _fv_level_compare(cur, prior, rename)
    order = {'불일치(재작성·재분류 확인)': 0, '단수차이': 1}
    out.sort(key=lambda r: (order.get(r['result'], 3 if r['result'] == '일치' else 2), r['note'] or 999))
    return out


def _sp(s: str) -> str:
    return re.sub(r'\s+', '', s or '')


def _contains(a: str, b: str) -> bool:
    a, b = _sp(re.sub(r'\(\*[^)]*\)|\*\d+', '', a)), _sp(re.sub(r'\(\*[^)]*\)|\*\d+', '', b))
    if not a or not b:
        return False
    if a == b:
        return True
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    return len(short) >= 2 and short in long_


def _contain_pass(c_cells: dict, p_cells: dict, pairs: dict, grp, col_too: bool = False) -> None:
    """아직 짝이 없는 칸 중 grp가 같고 금액이 같으며(0 제외) 행 이름(col_too면 열 이름도)이 한쪽에 포함된 칸을
    양쪽 모두 후보가 하나뿐일 때만 연결."""
    used = set(pairs.values())
    pc = {}
    for k, (v, _) in p_cells.items():
        if k not in used and round(v) != 0:
            pc.setdefault(grp(k) + (round(v),), []).append(k)
    cand, multi = {}, {}
    for k, (v, _) in c_cells.items():
        if k in pairs or round(v) == 0:
            continue
        # PDF는 줄바꿈 때문에 금액 줄에 계정명이 없는(빈 행 이름) 경우가 있음 → 열이 같으면 빈 이름도 후보
        hits = [pk for pk in pc.get(grp(k) + (round(v),), [])
                if (_contains(k[3], pk[3]) or (col_too and (not _sp(k[3]) or not _sp(pk[3]))))
                and (not col_too or _contains(k[4], pk[4]) or _sp(k[4]) == _sp(pk[4]))]
        if len(hits) > 1:   # 같은 금액 행이 여럿(당기순이익 = 총포괄이익)이면 이름이 정확히 같은 쪽으로 좁힌다
            hits = [pk for pk in hits if _sp(k[3]) == _sp(pk[3])] or hits
        if len(hits) > 1 and col_too:
            hits = [pk for pk in hits if _sp(k[4]) == _sp(pk[4])] or hits
        if len(hits) == 1:
            cand[k] = hits[0]
        elif hits:
            multi.setdefault(tuple(sorted(hits)), []).append(k)
    # 같은 후보 묶음을 가진 칸 수 = 후보 수(예: 당기순이익·총포괄이익이 같은 금액, PDF는 둘 다 빈 이름) → 표 안 순서대로 연결
    for hs, cks in multi.items():
        if len(hs) == len(cks):
            for ck, pk in zip(sorted(cks, key=lambda x: list(c_cells).index(x)), sorted(hs, key=lambda x: list(p_cells).index(x))):
                cand.setdefault(ck, pk)
    rev = {}
    for ck, pk in cand.items():
        rev.setdefault(pk, []).append(ck)
    for pk, cks in rev.items():
        if len(cks) == 1:
            pairs[cks[0]] = pk


def _note_reclass(out: list) -> None:
    """주석 전기대사 불일치 중, 차이가 같은 표·같은 열에서 한쪽 보고서에만 있는 행 금액(1~2개)과 같으면 재분류로 판정.
    예) 전기보고서 '브랜드' 행이 당기보고서에서 '기타무형자산'에 합쳐짐 → 기타무형자산 차이 = 브랜드 금액."""
    from itertools import combinations
    grp = lambda k: (k[0], k[1], k[4])
    pool = {}
    for r in out:
        k = r.get('_k')
        if not k:
            continue
        if r['cur_prior'] is None and r.get('_pv'):
            pool.setdefault(grp(k), []).append((r, 1, r['_pv']))
        elif r['result'].startswith('전기보고서에 없음') and r.get('_v'):
            pool.setdefault(grp(k), []).append((r, -1, r['_v']))
    # 같은 행 안에서 열끼리 금액이 맞바뀐 경우(전기보고서 '기타채무' ↔ 당기보고서 '차입금'): 열 간 재분류
    rows_ = {}
    for r in out:
        k = r.get('_k')
        if k and r['result'].startswith('불일치') and r.get('_pv') is not None:
            rows_.setdefault((k[0], k[1], k[2], k[3], k[5]), []).append(r)
    for lst in rows_.values():
        for a in lst:
            if not a['result'].startswith('불일치'):
                continue
            b = next((x for x in lst if x is not a and x['result'].startswith('불일치')
                      and abs(x['_v'] - a['_pv']) < 0.5 and abs(a['_v'] - x['_pv']) < 0.5), None)
            if b:
                a['result'] = f"재분류(열 이동: 전기보고서 '{b['col']}' 금액이 당기보고서 '{a['col']}'에 표시 - 분류 변경 확인)"
                b['result'] = f"재분류(열 이동: 전기보고서 '{a['col']}' 금액이 당기보고서 '{b['col']}'에 표시 - 분류 변경 확인)"
    # 같은 표·같은 열에서 두 행의 차이가 크기는 같고 부호가 반대(합계는 그대로) → 행 간 재분류 (예: PCB ↔ 기타)
    cols_ = {}
    for r in out:
        k = r.get('_k')
        if k and r['result'].startswith('불일치') and r.get('_pv') is not None:
            cols_.setdefault(grp(k), []).append(r)
    for lst in cols_.values():
        for a in lst:
            if not a['result'].startswith('불일치'):
                continue
            da = a['_v'] - a['_pv']
            tol = 1000 if a['unit'] == '천원' else (1e6 if a['unit'] == '백만원' else 1)
            b = next((x for x in lst if x is not a and x['result'].startswith('불일치')
                      and abs((x['_v'] - x['_pv']) + da) <= tol), None)
            if b:
                amt = abs(da) / (tol if tol > 1 else 1)
                a['result'] = f"재분류(행 간 이동 {amt:,.0f}: '{a['row']}' ↔ '{b['row']}' - 분류 변경 확인)"
                b['result'] = f"재분류(행 간 이동 {amt:,.0f}: '{b['row']}' ↔ '{a['row']}' - 분류 변경 확인)"
    taken = set()
    for m in out:
        if not m['result'].startswith('불일치') or m.get('_pv') is None or not m.get('_k'):
            continue
        d = m['_v'] - m['_pv']
        free = [x for x in pool.get(grp(m['_k']), []) if id(x[0]) not in taken]
        hit = None
        for n in (1, 2):
            hit = next((c for c in combinations(free, n) if abs(sum(s * v for _, s, v in c) - d) < 0.5), None)
            if hit:
                break
        if not hit:
            continue
        desc = []
        for o, sg, v in hit:
            taken.add(id(o))
            desc.append(f"전기보고서 '{o['row']}' 행 통합" if sg > 0 else f"'{o['row']}' 행 분리")
            if sg < 0:
                o['result'] = f"재분류(전기보고서 '{m['row']}'에서 분리)"
        m['result'] = '재분류(' + ', '.join(desc) + ' 시 일치 - 재분류 공시 확인)'


def _fv_level_compare(cur, prior, rename: dict) -> list:
    """공정가치 서열 표: 당기보고서 전기말 수준 ↔ 전기보고서 당기말 수준 (같은 항목의 수준 분류가 바뀌었는지)."""
    def tabs(rep, want):
        out = {}
        for t in rep.note_tables:
            lv = rep.fv_levels(t)
            if lv and rep.period_tag(t) == want:
                out.setdefault(_clean_title(t['note_title']), []).append((t, lv))
        return out
    ct, pt = tabs(cur, '전기'), tabs(prior, '당기')
    fmt = lambda x: ','.join(f'수준{i}' for i in sorted(x))
    res = []
    for nk, lst in ct.items():
        plist = pt.get(rename.get(nk, nk)) or []
        for t, lv in lst:
            for k, cv in lv.items():
                hit = next((plv[k] for _, plv in plist if k in plv), None)
                if hit is None:
                    continue
                same = hit['levels'] == cv['levels']
                res.append({'note': t['note'], 'note_title': t['note_title'], 'table': t['title'], 'row': cv['label'],
                            'col': '공정가치 수준', 'unit': t['unit'], 'cur_prior': cv['amt'], 'prior_cur': hit['amt'],
                            'cur_page': cur.pg(t['page']), 'prior_page': None, 'prior_note': None, 'prior_row': None,
                            'prior_note_title': None, 'cur_tid': t['id'],
                            'result': f"일치(수준 동일: {fmt(cv['levels'])})" if same else
                                      f"불일치(수준 변경: 전기보고서 {fmt(hit['levels'])} → 당기보고서 전기 {fmt(cv['levels'])})"})
    return res


def annotate_table_list(wb, prefix: str, note_nums: list) -> None:
    """추출표목록 시트에 '전기대사' 건수 열을 붙이고, 합계/롤포워드 구조가 없어도 전기대사를 한 표는 상태에 표시."""
    name = f'{prefix}추출표목록'[:31]
    if name not in wb.sheetnames:
        return
    from openpyxl.styles import Font, PatternFill
    from copy import copy
    ws = wb[name]
    cnt, bad = {}, {}
    for r in note_nums:
        tid = r.get('cur_tid')
        if tid is None:
            continue
        cnt[tid] = cnt.get(tid, 0) + 1
        if r['result'].startswith('불일치'):
            bad[tid] = bad.get(tid, 0) + 1
    hdr = [c.value for c in ws[1]]
    if '상태' not in hdr or '표ID' not in hdr:
        return
    jst, jid = hdr.index('상태') + 1, hdr.index('표ID') + 1
    jc = ws.max_column + 1
    ws.cell(1, jc, '전기대사건수')
    ws.cell(1, jc + 1, '전기대사불일치')
    for k in (jc, jc + 1):
        ws.cell(1, k).font = copy(ws.cell(1, jst).font); ws.cell(1, k).fill = copy(ws.cell(1, jst).fill)
        ws.cell(1, k).alignment = copy(ws.cell(1, jst).alignment)
        ws.column_dimensions[ws.cell(1, k).column_letter].width = 12
    for i in range(2, ws.max_row + 1):
        tid = ws.cell(i, jid).value
        if tid is None:
            continue
        n, b = cnt.get(tid, 0), bad.get(tid, 0)
        ws.cell(i, jc, n); ws.cell(i, jc + 1, b)
        for k in (jc, jc + 1):
            ws.cell(i, k).font = copy(ws.cell(i, jst).font)
        st = ws.cell(i, jst).value or ''
        if st == '합계/롤포워드 구조 없음' and n:
            ws.cell(i, jst, '합계구조 없음(전기대사만)')
    if ws.auto_filter.ref:
        ws.auto_filter.ref = f'A1:{ws.cell(ws.max_row, jc + 1).coordinate}'


def summary(note_list: list, note_nums: list, fs_rows: list) -> dict:
    cnt = lambda lst, key, val: sum(1 for r in lst if r[key] == val)
    return {
        'fs_total': sum(1 for r in fs_rows if r['cur_prior_col'] is not None and r['prior_report_cy'] is not None),
        'fs_mismatch': sum(1 for r in fs_rows if r['result'].startswith('불일치')),
        'notes_new': [f"{r['cur_no']}. {r['cur_title']}" for r in note_list if r['status'] == '당기 신설'],
        'notes_removed': [f"{r['prior_no']}. {r['prior_title']}" for r in note_list if r['status'] == '당기 삭제'],
        'notes_renamed': [f"{r['prior_title']} → {r['cur_title']}" for r in note_list if r['status'] == '제목변경'],
        'num_total': sum(1 for r in note_nums if r['cur_prior'] is not None and r['prior_cur'] is not None),
        'num_ok': cnt(note_nums, 'result', '일치'), 'num_round': cnt(note_nums, 'result', '단수차이'),
        'num_mismatch': cnt(note_nums, 'result', '불일치(재작성·재분류 확인)'),
        'num_unpaired': sum(1 for r in note_nums if str(r['result']).startswith(('전기보고서에 없음', '당기보고서에 없음'))),
    }


def _prior_row_note(r) -> str | None:
    """주석전기대사 시트 M열: 전기보고서의 짝 행 이름이 다르거나, 다른 제목의 주석(통합·분리)에서 짝을 찾았을 때만 표시."""
    if r.get('note') is None or not r.get('prior_row'):
        return None
    parts = []
    if r.get('prior_note_title') and _clean_title(r['prior_note_title']) != _clean_title(r.get('note_title') or ''):
        parts.append(f"전기 주석{r['prior_note']}")
    if norm(r['prior_row']) != norm(r['row'] or ''):
        parts.append(r['prior_row'])
    elif parts:
        parts.append(r['prior_row'])
    return ' '.join(parts) or None


def add_sheets(wb, prefix: str, note_list: list, note_nums: list) -> None:
    from openpyxl.styles import Font, PatternFill
    from openpyxl.formatting.rule import CellIsRule, FormulaRule
    HDR = PatternFill('solid', start_color='1F3864')
    YEL = PatternFill('solid', start_color='FFF9C4')

    ws = wb.create_sheet(f'{prefix}주석목록비교'[:31])
    ws.append(['당기 주석번호', '당기 주석 제목', '당기 p.', '전기 주석번호', '전기 주석 제목', '전기 p.', '판정'])
    for c in ws[1]:
        c.font = Font(name='Arial', bold=True, color='FFFFFF'); c.fill = HDR
    for r in note_list:
        ws.append([r['cur_no'], r['cur_title'], r['cur_page'], r['prior_no'], r['prior_title'], r['prior_page'], r['status']])
        for c in ws[ws.max_row]:
            c.font = Font(name='Arial', size=9)
            if r['status'] != '유지':
                c.fill = YEL
    for col, w in zip('ABCDEFG', (10, 40, 8, 10, 40, 8, 12)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = 'A2'

    ws = wb.create_sheet(f'{prefix}주석전기대사'[:31])
    ws.append(['주석', '주석명', '표', '행', '열', '단위', '당기보고서 전기금액', '전기보고서 당기금액', '차이', '당기 p.',
               '전기 p.', '결과', '전기보고서 행(이름이 다를 때)'])
    for c in ws[1]:
        c.font = Font(name='Arial', bold=True, color='FFFFFF'); c.fill = HDR
    for i, r in enumerate(note_nums, start=2):
        ws.append([r['note'] if r['note'] is not None else f"(전기 {r['prior_note']})", r['note_title'], r['table'], r['row'],
                   r['col'], r['unit'], r['cur_prior'], r['prior_cur'], f'=IF(OR(G{i}="",H{i}=""),"",G{i}-H{i})',
                   r['cur_page'], r['prior_page'], r['result'],
                   _prior_row_note(r)])
        for j in (7, 8, 9):
            ws.cell(i, j).number_format = '#,##0;(#,##0);-'
        for c in ws[i]:
            c.font = Font(name='Arial', size=9)
    for col, w in zip('ABCDEFGHIJKLM', (8, 22, 36, 26, 18, 6, 18, 18, 12, 7, 7, 34, 30)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = 'A2'
    ws.auto_filter.ref = ws.dimensions
    n = len(note_nums) + 1
    if n > 1:
        ws.conditional_formatting.add(f'L2:L{n}', CellIsRule(operator='equal', formula=['"일치"'],
                                                             fill=PatternFill('solid', start_color='E2EFDA')))
        ws.conditional_formatting.add(f'L2:L{n}', FormulaRule(formula=['LEFT(L2,3)="불일치"'],
                                                              fill=PatternFill('solid', start_color='F8CBAD')))
        ws.conditional_formatting.add(f'L2:L{n}', FormulaRule(formula=['AND(L2<>"일치",LEFT(L2,3)<>"불일치")'],
                                                              fill=PatternFill('solid', start_color='FFF2CC')))
