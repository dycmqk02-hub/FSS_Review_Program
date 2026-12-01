"""사업보고서 ↔ 감사보고서 기타 대사 (재무제표·주석 칸 대사 외).

① 요약재무정보 (III-1)  : 요약 연결/별도 재무정보의 계정 금액(당기·전기) ↔ 감사보고서 재무제표 본문
② 배당에 관한 사항 (III-6 주요배당지표) : (연결)/(별도) 당기순이익(백만원)·(연결)주당순이익 ↔ 감사보고서 손익계산서,
   현금배당금총액·주당 현금배당금 ↔ 감사보고서 주석, (연결)현금배당성향 = 배당총액 ÷ (연결)당기순이익 재계산
③ 감사의견 (V-1 회계감사인의 명칭 및 감사의견) : 당기 감사보고서·연결감사보고서 행의 감사인·감사의견·
   계속기업 불확실성·핵심감사사항 ↔ 감사보고서 본문
④ 감사보수·감사시간 (V-2 감사용역 체결현황, '실제수행내역' 기준) : 당기·전기 실제 감사시간 ↔ 감사보고서
   '외부감사 실시내용' 투입시간 합계, 감사인 이름. 보수는 감사보고서에 기재되지 않아 참고로만 표시.

결과 행은 format_compare 와 같은 칸(area/stmt/table/row/col/period/a/b/diff/unit/result/a_page/b_page)을 쓴다.
"""
from __future__ import annotations

import re

A_NAME, B_NAME = '감사보고서', '사업보고서'
NUM = re.compile(r'^\(?-?[\d,]+(?:\.\d+)?\)?%?$')


def _num(t: str):
    t = t.strip()
    if t in ('-', '－', '—'):
        return 0.0
    if not NUM.match(t):
        return None
    neg = t.startswith('(') or t.startswith('-')
    try:
        v = float(re.sub(r'[(),%\-]', '', t))
    except ValueError:
        return None
    return -v if neg else v


def _lines(pages) -> list:
    """[(쪽 번호(바닥글 Page N, 없으면 PDF 쪽), 줄 글자)]"""
    out = []
    for p in pages:
        pn = p['page']
        for l in p['lines'][::-1]:
            m = re.search(r'Page\s+(\d+)\s*$', l['text'])
            if m:
                pn = int(m.group(1)); break
        for l in p['lines']:
            if not re.search(r'dart\.fss\.or\.kr', l['text']):
                out.append((pn, l['text'].strip()))
    return out


def _find(lines, rx, start=0):
    for i in range(start, len(lines)):
        t = lines[i][1]
        if '...' in t or '···' in t or '…' in t:
            continue
        if re.search(rx, t):
            return i
    return None


def _split_vals(text: str):
    """'(연결)당기순이익(백만원) 41,451 49,807 79,512' → ('(연결)당기순이익(백만원)', [41451, 49807, 79512])"""
    toks = text.split()
    vals = []
    while toks and _num(toks[-1]) is not None:
        vals.insert(0, _num(toks.pop()))
    return ' '.join(toks), vals


def _row(area, side, table, item, period, a, b, result, unit='', a_page=None, b_page=None):
    diff = (a - b) if isinstance(a, (int, float)) and isinstance(b, (int, float)) else None
    return {'area': area, 'stmt': side, 'note': None, 'table': table, 'row': item, 'col': '', 'period': period,
            'a': a, 'b': b, 'diff': diff, 'unit': unit, 'result': result, 'a_page': a_page, 'b_page': b_page}


def _loose(lbl: str) -> str:
    t = re.sub(r'^\s*(\(?\d+\)|\d+\.|[가-하]\.|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩIVX]+\.)\s*', '', lbl or '')
    t = re.sub(r'\s|\[|\]|\(손실\)|\(이익\)|\(수익\)|의|계속기업|계속영업|연결', '', t)
    return t


SYN = {'수익(매출액)': ['매출액', '수익', '영업수익', '매출'], '지배기업소유주지분': ['지배기업소유주에게귀속되는자본', '지배기업소유주지분'],
       '부채와자본총계': ['자본과부채총계', '부채및자본총계'], '자본과부채총계': ['부채와자본총계', '부채및자본총계']}


# ---------------------------------------------------------------- ① 요약재무정보
def _audit_term(ov) -> int:
    v = {it['key']: it['value'] for it in (ov or [])}
    m = re.search(r'제\s*(\d+)\s*기', v.get('period') or '')
    return int(m.group(1)) if m else 0


def summary_fs(lines, audit: dict, audit_ov: dict) -> list:
    out = []
    i0 = _find(lines, r'^III\.\s*재무에\s*관한\s*사항')
    if i0 is None:
        return out
    s = _find(lines, r'^\d\.\s*요약\s*재무\s*정보', i0)
    e = _find(lines, r'^\d\.\s*(연결\s*)?재무제표$', (s or i0) + 1)
    if s is None:
        return out
    seg = lines[s + 1:e]
    # 소제목 없이 표 하나만 있는 회사(연결 없음)는 처음부터 별도
    side, scale, pend, bterm, flagged = (None if audit.get('연결') is not None else '별도'), 1, '', 0, set()
    ncols = 3
    for pg, t in seg:
        tt = t.replace(' ', '')
        if (re.match(r'^([가-하]\.|\d\)|\(\d\))', t) or '요약' in tt) and re.search(r'재무(정보|제표|상태)', tt):
            side = '연결' if '연결' in tt else '별도'
            bterm, scale = 0, 1
            continue
        if re.match(r'^([가-하]\.|\d\)|\(\d\))\s*\S', t):
            side = None   # 연결대상회사 변동·종속기업 요약 등 다른 표
            continue
        m = re.search(r'단위\s*:\s*(백만원|천원|원)\s*\)?\s*$', t)
        if m and not re.search(r'주당', t):
            scale = {'원': 1, '천원': 1000, '백만원': 1e6}[m.group(1)]
            continue
        mt = re.search(r'제\s*(\d+)\s*기', t)
        if mt and not bterm:
            bterm = int(mt.group(1))
        if len(re.findall(r'제\s*\d+\s*기', t)) >= 2:
            ncols = len(re.findall(r'제\s*\d+\s*기', t))
        if re.search(r'회\s*사\s*명|지분율|소재지', t):
            side = None   # 종속·관계기업 현황 표
            continue
        if side is None:
            continue
        lbl, vals = _split_vals(re.sub(r'\(\s*단위\s*:\s*원\s*\)', '', t))
        if not vals:
            pend = (pend + lbl) if len(lbl) < 30 else ''
            continue
        if not lbl and pend:
            lbl = pend
        pend = ''
        if not lbl or len(vals) < 2 or re.search(r'회사\s*수|평가방법|^구\s*분|^제\s*\d+\s*기|^\d{4}|\(주\)|㈜|주식회사', lbl):
            continue
        rep = audit.get(side)
        if rep is None:
            continue
        sc = 1 if '주당' in lbl else scale
        aterm = _audit_term(audit_ov.get(side))
        if bterm and aterm and bterm != aterm:
            if side not in flagged:
                flagged.add(side)
                out.append(_row('요약재무정보', side, '요약재무정보', '기수(당기 열)', '당기', f'제{aterm}기', f'제{bterm}기',
                                '불일치(사업보고서 요약재무정보가 감사보고서 당기가 아닌 기수로 작성됨)', b_page=pg))
            if bterm == aterm - 1:   # 한 해 전 숫자가 그대로 있음 → 감사보고서 전기와 대사
                out += _match_fs(rep, side, lbl, vals[0] * sc, vals[1] * sc, sc, pg, shift=True)
            continue
        out += _match_fs(rep, side, lbl, vals[0] * sc, vals[1] * sc, sc, pg, blank_first=len(vals) < ncols)
    return out


def _match_fs(rep, side, lbl, cy, py, scale, pg, shift=False, blank_first=False):
    eps = '주당' in lbl
    if re.match(r'^\s*[ㆍ·•]', lbl):
        return [_row('요약재무정보', side, '요약재무정보', lbl, '당기', None, cy,
                     '참고(사업보고서 요약 서식의 세부 구분 - 감사보고서 계정 구성과 다를 수 있음)', b_page=pg)]
    k = _loose(lbl)
    keys = {k} | {_loose(x) for x in SYN.get(re.sub(r'\s|\[|\]', '', lbl), [])}
    rows = [r for code in ('BS', 'IS') for r in rep.fs_rows.get(code, []) if r['cy'] is not None or r['py'] is not None]
    if eps:
        if '중단' in lbl:
            disc = [r for r in rows if '주당' in r['label'] and '중단' in r['label']]
            if not disc:
                res = '일치(감사보고서에 중단영업 주당이익 없음 - 0)' if not cy and not py else '확인필요(감사보고서에 중단영업 주당이익 없음)'
                return [_row('요약재무정보', side, '요약재무정보', lbl, '당기', None, cy, res, b_page=pg)]
            rows = disc
        else:
            rows = [r for r in rows if '주당' in r['label'] and '중단' not in r['label'] and (r['cy'] or r['py'])
                    and (('희석' in r['label']) == ('희석' in lbl) or '기본및희석' in r['label'].replace(' ', ''))]
            if not rows:
                return _eps_in_notes(rep, side, lbl, cy, py, pg)
    tol = 2 * scale if scale > 1 else 0.5   # 백만원·천원 요약: 반올림한 소계라 2단위까지 단수차이
    cand = [r for r in rows if _loose(r['label']) in keys]
    if cand and len(k) >= 4:   # '비지배지분' ↔ '비지배지분에 귀속될 당기순이익'처럼 더 긴 이름도 후보 → 금액이 가장 가까운 행
        cand += [r for r in rows if r not in cand and _loose(r['label']).startswith(k)]
    if not cand and eps and rows:
        cand = rows[:1]
    if '지배' in lbl and '비지배' not in lbl and '당기순이익' in lbl:   # 지배기업의 소유주에게 귀속되는 당기순이익
        cand = [r for r in rep.fs_rows.get('IS', []) if '지배' in r['label'] and '비지배' not in r['label']][:1] or cand
    if '비지배' in lbl and '당기순이익' in lbl:
        cand = [r for r in rep.fs_rows.get('IS', []) if '비지배' in r['label']][:1] or cand
    if not cand:   # 이름이 달라도 당기·전기 금액이 모두 같은 행
        cand = [r for r in rows if r['cy'] is not None and abs((r['cy'] or 0) - cy) <= tol and abs((r['py'] or 0) - py) <= tol
                and (cy or py)]
        if cand:
            r = cand[0]
            return [_row('요약재무정보', side, '요약재무정보', lbl, per, r[f], v, f"일치(감사보고서 계정명: '{r['label']}')",
                         a_page=rep.pg(r['page']), b_page=pg) for per, f, v in (('당기', 'cy', cy), ('전기', 'py', py))]
        if not cy and not py:
            return [_row('요약재무정보', side, '요약재무정보', lbl, '당기', None, cy, '참고(0원 - 감사보고서에 계정 없음)', b_page=pg)]
        return [_row('요약재무정보', side, '요약재무정보', lbl, '당기', None, cy,
                     '확인필요(감사보고서 재무제표에서 같은 계정·금액을 찾지 못함)', b_page=pg)]
    # 같은 이름이 여럿(유동/비유동 차입금, 재무상태표·손익계산서의 비지배지분 등)이면 금액이 가장 가까운 행
    if shift:
        r = min(cand, key=lambda c: abs((c['py'] or 0) - cy))
    else:
        r = min(cand, key=lambda c: abs((c['cy'] or 0) - cy) + abs((c['py'] or 0) - py))
    out = []
    if blank_first and not shift and abs((r['cy'] or 0)) < 0.5 and abs((r['py'] or 0) - cy) <= tol:
        # 사업보고서는 빈 칸을 '-' 없이 비워 두어 금액이 한 칸씩 당겨 읽힘(당기 0) → 당기 0 · 전기 = 첫 금액
        cy, py = 0, cy
    pairs = (('당기', 'cy', cy), ('전기', 'py', py)) if not shift else (('전기(사업보고서 당기 열)', 'py', cy),)
    for per, f, v in pairs:
        av = r[f] or 0
        d = abs(av - v)
        res = '일치' if d < 0.5 else ('단수차이' if d <= tol else ('확인필요(부호 표시만 다름)' if abs(abs(av) - abs(v)) <= tol else '불일치'))
        if res == '불일치' and not cy and not py:
            res = '확인필요(사업보고서는 0 - 같은 이름의 다른 구분(유동/비유동) 계정일 수 있음)'
        out.append(_row('요약재무정보', side, '요약재무정보', lbl, per, av, v, res, a_page=rep.pg(r['page']), b_page=pg))
    return out


def _eps_in_notes(rep, side, lbl, cy, py, pg):
    """재무제표 본문에서 주당이익 금액을 못 읽은 경우: 주석의 '주당' 문장·표에 같은 숫자가 있는지."""
    out = []
    for per, v in (('당기', cy), ('전기', py)):
        s_ = f'{abs(v):,.0f}'
        hit = next(((no, npg) for no, ls in getattr(rep, 'note_text', {}).items() for npg, t in ls
                    if '주당' in t and re.search(rf'(?<![\d,]){re.escape(s_)}(?![\d,])', t)), None) if v else None
        res = f'일치(감사보고서 주석 {hit[0]} 주당이익에 같은 금액)' if hit else '확인필요(감사보고서에서 주당이익 금액을 읽지 못함)'
        out.append(_row('요약재무정보', side, '요약재무정보', lbl, per, v if hit else None, v, res,
                        a_page=rep.pg(hit[1]) if hit else None, b_page=pg))
    return out


# ---------------------------------------------------------------- ② 배당
def _note_nums(reps) -> list:
    out = []
    for rep in reps:
        for no, ls in getattr(rep, 'note_text', {}).items():
            for pg, t in ls:
                out.append((rep, no, pg, t))
    return out


def dividends(lines, audit: dict, audit_ov: dict = None) -> list:
    out = []
    s = _find(lines, r'주요\s*배당\s*지표')
    if s is None:
        return out
    rows, pend = {}, ''
    for pg, t in lines[s + 1:s + 60]:
        if re.match(r'^(\d+\.|\d+-\d+\.|[가-하]\.)\s*\S', t) and not re.search(r'배당|순이익', t) or re.match(r'^주\d\)', t):
            break
        lbl, vals = _split_vals(t)
        if not vals:
            pend = lbl
            continue
        if lbl in ('보통주', '우선주') or not lbl:
            lbl = f'{pend} {lbl}'.strip()
        else:
            pend = lbl
        key = re.sub(r'\s', '', lbl)
        rows.setdefault(key, (vals, pg))
    get = lambda *keys: next(((k, *rows[k]) for k in rows if all(x in k for x in keys)), None)
    cons, sep = audit.get('연결'), audit.get('별도')
    bterm = next((int(m) for _, t in lines[s + 1:s + 8] for m in re.findall(r'제\s*(\d+)\s*기', t)), 0)
    aterm = max((_audit_term(audit_ov.get(k)) for k in ('연결', '별도')), default=0) if audit_ov else 0
    if bterm and aterm and bterm != aterm:
        out.append(_row('배당', '공통', '주요배당지표', '기수(당기 열)', '당기', f'제{aterm}기', f'제{bterm}기',
                        '불일치(주요배당지표 당기 열 기수가 감사보고서 당기와 다름)', b_page=lines[s][0]))
        return out

    def ni(rep, parent):
        isr = rep.fs_rows.get('IS', [])
        if parent:
            r = next((x for x in isr if '지배' in x['label'] and '비지배' not in x['label']), None)
            if r:
                return r
        return next((x for x in isr if re.search(r'당기순(이익|손실|손익)', x['label'].replace(' ', ''))), None)

    for keys, rep, parent, side in ((('연결', '당기순이익'), cons, True, '연결'), (('별도', '당기순이익'), sep, False, '별도')):
        g = get(*keys)
        if not g or rep is None:
            continue
        k, vals, pg = g
        r = ni(rep, parent)
        if r is None:
            continue
        for per, f, j in (('당기', 'cy', 0), ('전기', 'py', 1)):
            if j >= len(vals) or r[f] is None:
                continue
            a = round(r[f] / 1e6)
            res = '일치' if abs(a - vals[j]) <= 1 else '불일치'
            if res == '불일치' and parent:
                tot = next((x for x in rep.fs_rows.get('IS', []) if re.search(r'당기순(이익|손실|손익)', x['label'].replace(' ', ''))
                            and '지배' not in x['label']), None)
                if tot is not None and tot[f] is not None and abs(round(tot[f] / 1e6) - vals[j]) <= 1:
                    res = '확인필요(연결 전체 당기순이익이 기재됨 - 작성기준은 지배기업 소유주지분)'
            if res == '불일치':
                other = ni(sep if parent else cons, not parent) if (sep if parent else cons) is not None else None
                if other is not None and other[f] is not None and abs(round(other[f] / 1e6) - vals[j]) <= 1:
                    res = f"불일치({'별도' if parent else '연결'} 금액이 기재됨 - 연결/별도 바뀜 확인)"
            out.append(_row('배당', side, '주요배당지표', k, per, a, vals[j], res, unit='백만원', a_page=rep.pg(r['page']), b_page=pg))
    g = get('주당순이익')
    rep = cons or sep
    if g and cons is None and not any(g[1][:2]):
        g = None   # 연결재무제표가 없는 회사: '(연결)주당순이익' 칸은 '-'
    if g and rep is not None:
        k, vals, pg = g
        r = next((x for x in rep.fs_rows.get('IS', []) if '기본' in x['label'] and '주당' in x['label'] and (x['cy'] or x['py'])), None) or \
            next((x for x in rep.fs_rows.get('IS', []) if '주당' in x['label'] and (x['cy'] or x['py'])), None)
        if r is None and len(vals) >= 2:
            for x in _eps_in_notes(rep, '연결' if cons else '별도', k, vals[0], vals[1], pg):
                x['area'], x['table'] = '배당', '주요배당지표'
                out.append(x)
        if r is not None:
            for per, f, j in (('당기', 'cy', 0), ('전기', 'py', 1)):
                if j < len(vals) and r[f] is not None:
                    res = '일치' if abs(r[f] - vals[j]) <= 1 else '불일치'
                    out.append(_row('배당', '연결' if cons else '별도', '주요배당지표', k, per, r[f], vals[j], res, unit='원',
                                    a_page=rep.pg(r['page']), b_page=pg))
    notes = _note_nums([x for x in (sep, cons) if x is not None])
    g = get('현금배당금총액')
    if g:
        k, vals, pg = g
        if vals and vals[0]:
            target = vals[0] * 1e6
            hit = None
            for rp, no, npg, t in notes:
                for m in re.findall(r'\(?[\d,]{4,}\)?', t):
                    v = _num(m)
                    if v and any(abs(v * u - target) < 1e6 for u in (1, 1000)) and v >= 1000:
                        hit = (rp, no, npg, m); break
                if hit:
                    break
            res = (f"일치(감사보고서 주석 {hit[1]}에 같은 금액 {hit[3]})" if hit else
                   '확인필요(감사보고서 주석에서 배당금 총액을 찾지 못함 - 보고기간 후 결의 배당 기재 여부 확인)')
            out.append(_row('배당', '공통', '주요배당지표', k, '당기', _num(hit[3]) if hit else None, vals[0], res, unit='백만원',
                            a_page=hit[0].pg(hit[2]) if hit else None, b_page=pg))
    g = get('주당현금배당금', '보통주') or get('주당현금배당금')
    if g:
        k, vals, pg = g
        if vals and vals[0]:
            s_ = f'{vals[0]:,.0f}'
            hit = next(((rp, no, npg) for rp, no, npg, t in notes if '배당' in t and re.search(rf'(?<![\d,]){re.escape(s_)}(?![\d,])', t)), None)
            res = f'일치(감사보고서 주석 {hit[1]}에 주당 {s_}원)' if hit else '확인필요(감사보고서 주석에서 주당 배당금을 찾지 못함)'
            out.append(_row('배당', '공통', '주요배당지표', k, '당기', vals[0] if hit else None, vals[0], res, unit='원',
                            a_page=hit[0].pg(hit[2]) if hit else None, b_page=pg))
    g, gt = get('배당성향'), get('현금배당금총액')
    base_rep, parent = (cons, True) if cons is not None else (sep, False)
    if g and gt and base_rep is not None:
        r = ni(base_rep, parent)
        for per, f, j in (('당기', 'cy', 0), ('전기', 'py', 1)):
            if r is None or r[f] in (None, 0) or j >= min(len(g[1]), len(gt[1])) or not g[1][j]:
                continue
            calc = round(gt[1][j] * 1e6 / r[f] * 100, 1)
            res = '일치' if abs(calc - g[1][j]) <= 0.15 else '불일치'
            if res == '불일치' and parent:
                tot = next((x for x in base_rep.fs_rows.get('IS', []) if re.search(r'당기순(이익|손실|손익)', x['label'].replace(' ', ''))
                            and '지배' not in x['label']), None)
                if tot is not None and tot[f] and abs(round(gt[1][j] * 1e6 / tot[f] * 100, 1) - g[1][j]) <= 0.15:
                    res = '확인필요(연결 전체 당기순이익 기준으로 계산됨 - 작성기준은 지배기업 소유주지분)'
            out.append(_row('배당', '공통', '주요배당지표(재계산: 현금배당금총액 ÷ 감사보고서 '
                            + ('연결 지배기업 귀속 당기순이익)' if parent else '당기순이익)'), g[0], per, calc, g[1][j], res,
                            unit='%', b_page=g[2]))
    return out


# ---------------------------------------------------------------- ③ 감사의견 · ④ 감사보수·시간
OPN = re.compile(r'적정의견|한정의견|부적정의견|의견거절|적정|한정|부적정')
DATA = lambda t: bool(re.search(r'회계법인|감사반|적정|한정|의견거절', t)) or len(re.findall(r'(?<!\S)(-|해당없음|없음)(?!\S)', t)) >= 3


def _norm(t):
    return re.sub(r'[\s·ㆍ,.()\-]', '', t or '')


def _sim(a, b):
    """짧은 쪽 글자가 긴 쪽에 순서대로 들어 있는 비율(LCS)."""
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0
    if a in b or b in a:
        return 1
    if len(a) > len(b):
        a, b = b, a
    prev = [0] * (len(b) + 1)
    for ch in a:
        cur = [0]
        for j, c2 in enumerate(b):
            cur.append(prev[j] + 1 if ch == c2 else max(prev[j + 1], cur[-1]))
        prev = cur
    return prev[-1] / len(a)


def opinion(lines, audit_ov: dict) -> list:
    out = []
    s = _find(lines, r'^(\(?\d+\)|\d+\.|[가-하]\.)?\s*회계감사인의\s*명칭\s*및\s*감사의견')
    if s is None:
        return out
    hdr = _find(lines, r'사업연도.*감사인|사업연도.*감사의견', s)
    e = _find(lines, r'감사용역\s*체결현황', s)
    if hdr is None or e is None:
        return out
    seg = lines[hdr + 1:e]
    data = [k for k, (pg, t) in enumerate(seg) if DATA(t)]
    two = any(re.sub(r'\s', '', t) in ('연결감사', '연결감사보고서') or t.replace(' ', '').startswith('(당기)')
              for _, t in seg[:max(1, (data[2] if len(data) > 2 else len(seg)))])
    n = 2 if two else 1
    if len(data) < n:
        return out
    end = data[n] if len(data) > n else len(seg)
    block_rows = {}
    for idx, side in zip(data[:n], ('별도', '연결')):
        nxt = next((d for d in data if d > idx), end)
        txt = ' '.join(t for _, t in seg[idx:min(nxt, end)])
        block_rows[side] = (txt, seg[idx][0])
    whole = ' '.join(t for _, t in seg[:end])
    for side, ov in audit_ov.items():
        if not ov:
            continue
        txt, pg = block_rows.get(side) or block_rows.get('별도')
        v = {it['key']: it['value'] for it in ov}
        aud = re.sub(r'\s', '', v.get('auditor') or '')
        if aud and aud != '해당없음':
            core = re.sub(r'회계법인|감사반|\(주\)|㈜|주식회사', '', aud)
            wtxt = re.sub(r'\s', '', whole)
            res = ('일치' if aud in re.sub(r'\s', '', txt) else
                   '일치(사업보고서 표에서 감사인 이름이 줄바꿈됨)' if core and core in wtxt and re.search(r'회계법인|감사반', wtxt) else '불일치')
            out.append(_row('감사의견', side, 'V-1 회계감사인의 명칭 및 감사의견(당기)', '감사인', '당기', v.get('auditor'),
                            (re.search(r'\S*(회계법인|감사반)\S*', txt) or [None])[0], res, b_page=pg))
        op = (v.get('opinion') or '')
        m = OPN.search(txt)
        bop = m.group(0) if m else None
        if op and op != '해당없음':
            ak = '의견거절' if '거절' in op else '부적정' if '부적정' in op else '한정' if '한정' in op else '적정'
            bk = None if not bop else ('의견거절' if '거절' in bop else '부적정' if '부적정' in bop else '한정' if '한정' in bop else '적정')
            res = '일치' if ak == bk else ('확인필요(사업보고서 감사의견 칸을 읽지 못함)' if bk is None else '불일치')
            out.append(_row('감사의견', side, 'V-1 회계감사인의 명칭 및 감사의견(당기)', '감사의견', '당기', op, bop, res, b_page=pg))
        gc = v.get('going_concern') or ''
        after = txt[m.end():] if m else txt
        # 계속기업 칸: '있음' 또는 사유 서술('영업손실, 당기순손실, 유동부채 등의 사유')이면 있음
        b_gc = '있음' if re.search(r'(?<![가-힣])있음|영업손실|순손실|유동부채가|유동부채\s*등|자본잠식', after) else '없음'
        a_gc = '있음' if gc.startswith('있음') else '없음'
        out.append(_row('감사의견', side, 'V-1 회계감사인의 명칭 및 감사의견(당기)', '계속기업 관련 중요한 불확실성', '당기', gc, b_gc,
                        '일치' if a_gc == b_gc else '불일치', b_page=pg))
        kam = v.get('kam') or ''
        titles = [x.strip() for x in kam.split(' / ') if x.strip()] if kam not in ('없음', '해당없음') and not kam.startswith('기재됨') else []
        for ttl in titles:
            # 사업보고서 칸은 짧게 요약되거나 줄바꿈되므로 당기 블록 전체에서 비슷한 문구를 찾는다
            words = re.split(r'\s{1,}', after)
            best = max((_sim(ttl, ' '.join(words[i:i + j])) for i in range(len(words)) for j in range(1, 8)), default=0)
            best = max(best, _sim(ttl, after) if len(_norm(ttl)) <= len(_norm(after)) else 0)
            res = '일치' if best >= 0.85 else ('확인필요(비슷한 문구 - 표현 차이)' if best >= 0.6 else '확인필요(사업보고서 핵심감사사항 칸에서 찾지 못함)')
            out.append(_row('감사의견', side, 'V-1 회계감사인의 명칭 및 감사의견(당기)', '핵심감사사항', '당기', ttl, after[:120], res, b_page=pg))
        if not titles and kam in ('없음', '해당없음'):
            rest = re.sub(r'해당\s*없음|없음|해당사항|제\s*\d+\s*기|연결감사|감사보고서|보고서|\((당|전|전전)기\)', '', after)
            b_has = bool(re.search(r'[가-힣]{4,}', rest))
            out.append(_row('감사의견', side, 'V-1 회계감사인의 명칭 및 감사의견(당기)', '핵심감사사항', '당기', '없음', after[:120],
                            '일치' if not b_has else '확인필요(감사보고서에는 KAM 없음 - 사업보고서 칸 확인)', b_page=pg))
        emp = v.get('emphasis') or '없음'
        if emp not in ('없음', '해당없음'):
            out.append(_row('감사의견', side, 'V-1 회계감사인의 명칭 및 감사의견(당기)', '강조사항', '당기', emp[:120], after[:120],
                            '확인필요(감사보고서에 강조사항 있음 - 사업보고서 강조사항 칸 확인)', b_page=pg))
    # 표 안 '(당기)' 표시가 두 해에 붙은 오기 (예: 제63기·제62기 모두 '(당기)')
    marks = [(pg, t) for pg, t in seg if '(당기)' in t.replace(' ', '')]
    terms = sorted({int(m) for _, t in seg for m in re.findall(r'제\s*(\d+)\s*기', t)}, reverse=True)
    if len(marks) > (1 if n == 1 else 1) and len(terms) >= 2:
        # 연결·별도 두 행이어도 '(당기)'는 기수마다 한 번만 쓰인다
        cnt = sum(1 for _, t in seg if re.sub(r'\s', '', t).startswith('(당기)') or '(당기)' in t.replace(' ', ''))
        if cnt >= 2:
            out.append(_row('감사의견', '공통', 'V-1 회계감사인의 명칭 및 감사의견', "'(당기)' 표시", '', None, f'{cnt}회',
                            "확인필요(사업보고서 표에 '(당기)'가 여러 사업연도에 표시됨 - 기수 표기 확인)", b_page=marks[1][0]))
    return out


def audit_fee(lines, audit_ov: dict) -> list:
    out = []
    s = _find(lines, r'감사용역\s*체결현황')
    if s is None:
        return out
    e = _find(lines, r'비감사용역', s + 1)
    seg = lines[s + 1:(e if e is not None else s + 40)]
    rows = []
    for pg, t in seg:
        lbl, vals = _split_vals(t)
        if len(vals) >= 4 and re.search(r'회계법인|감사반', t):
            rows.append((pg, t, vals[-4:]))
    if not rows:
        return out
    for side, ov in audit_ov.items():
        if not ov:
            continue
        v = {it['key']: it for it in ov}
        aud = re.sub(r'\s', '', (v.get('auditor') or {}).get('value') or '')
        hours = v.get('hours')
        for (pg, t, vals), per in zip(rows[:2], ('당기', '전기')):
            fee, hr = vals[2], vals[3]
            if per == '당기' and aud and aud != '해당없음':
                bn = (re.search(r'\S*(회계법인|감사반)', t) or [None])[0]
                out.append(_row('감사보수·시간', side, 'V-2 감사용역 체결현황(실제수행내역)', '감사인', per, v['auditor']['value'], bn,
                                '일치' if aud in re.sub(r'\s', '', t) else '불일치', b_page=pg))
            out.append(_row('감사보수·시간', side, 'V-2 감사용역 체결현황(실제수행내역)', '실제 감사보수', per, None, fee,
                            '참고(감사보고서에는 감사보수가 기재되지 않음)', unit='백만원', b_page=pg))
            if hours:
                av = _num(str(hours['value'] if per == '당기' else (hours.get('prior_in_report') or '')).replace(' ', '')) \
                    if (hours['value'] if per == '당기' else hours.get('prior_in_report')) not in (None, '해당없음') else None
                if av is None:
                    continue
                res = '일치' if abs(av - hr) < 0.5 else '불일치'
                out.append(_row('감사보수·시간', side, 'V-2 감사용역 체결현황(실제수행내역)', '실제 감사시간', per, av, hr, res,
                                unit='시간', b_page=pg))
    return out


# ---------------------------------------------------------------- ⑤ 감사인과 내부감사기구의 논의(커뮤니케이션)
DATE = re.compile(r'(20\d{2})\s*(?:년|\.)\s*(\d{1,2})\s*(?:월|\.)\s*(\d{1,2})\s*일?')
METHOD = re.compile(r'대면회의|화상회의|서면회의|전화회의|유선통화|서면보고|비대면|대면|화상|서면|유선|전화|이메일|e-?mail', re.I)
ROLE = re.compile(r'(감사인|회사)\s*측?\s*[:：]\s*([^:：]+)')


def _entries(seg):
    """표의 줄들 → [{'date','page','text','method','auditor_side','company_side'}]. 한 회의의 줄은 날짜 줄 앞뒤에 흩어져 있어
    가장 가까운 날짜 줄에 붙인다."""
    idx = [(k, DATE.search(t)) for k, (pg, t) in enumerate(seg)]
    idx = [(k, m) for k, m in idx if m and re.match(r'^\s*\d{1,2}\s+20\d{2}', seg[k][1]) or (m and m.start() < 4)]
    if not idx:
        return []
    ents = [{'date': f'{int(m.group(1))}-{int(m.group(2)):02d}-{int(m.group(3)):02d}', 'page': seg[k][0], 'lines': [], 'k': k}
            for k, m in idx]
    for j, (pg, t) in enumerate(seg):
        e = min(ents, key=lambda x: (abs(x['k'] - j), x['k'] < j))
        e['lines'].append(t)
    for e in ents:
        txt = ' '.join(e['lines'])
        e['text'] = txt
        m = METHOD.search(txt)
        e['method'] = m.group(0) if m else ''
        roles = {}
        for l in e['lines']:
            for rm in ROLE.finditer(l):
                val = re.split(r'\s+-\s+|\s-\s*|(?=감사인\s*측?\s*[:：])', rm.group(2).strip())[0].strip()
                roles.setdefault(rm.group(1), val)
        e['auditor_side'] = roles.get('감사인', '')
        e['company_side'] = roles.get('회사', '')
    return ents


ROLE_KW = re.compile(r'업무수행이사|담당이사|파트너|인차지|매니저|담당회계사|회계사|감사팀|감사위원회|감사위원|상근감사|감사(?!인)|'
                     r'재무담당|재무이사|CFO|대표이사|이사회|사외이사|회계팀|재경')
GENERIC = {'감사팀', '회계사', '감사'}


def _role_kw(v) -> set:
    return set(ROLE_KW.findall(re.sub(r'\s', '', v or '')))


def _first_role(v):
    return _norm(re.split(r'[\s,]', v.strip())[0]) if v and v.strip() else ''


def _content(e):
    t = DATE.sub('', e['text'])
    t = METHOD.sub('', t)
    t = re.sub(r'(감사인|회사)\s*측?\s*[:：]\s*[^\s,]+(\s*(외\s*)?\d+\s*인)?(,\s*[^\s,]+(\s*\d+\s*인)?)*', '', t)
    return re.sub(r'^\s*\d{1,2}\s', '', t)


def communications(lines, audit: dict) -> list:
    out = []
    s = _find(lines, r'내부감사기구가\s*회계|회계감사인과\s*논의한\s*결과')
    if s is None:
        return out
    e = next((k for k in range(s + 2, min(len(lines), s + 200))
              if re.match(r'^\d\)\s|^\d\.\s*회계감사인의\s*변경|^\d\.\s*내부통제', lines[k][1])), min(len(lines), s + 200))
    hdr = next((k for k in range(s, e) if re.search(r'일자.*참석자|참석자.*방식', lines[k][1])), s)
    biz = _entries(lines[hdr + 1:e])
    bmap = {}
    for x in biz:
        bmap.setdefault(x['date'], x)
    for side, rep in audit.items():
        if rep is None:
            continue
        al = [(rep.pg(p['page']), l['text'].strip()) for p in rep.pages for l in p['lines']
              if not re.search(r'dart\.fss\.or\.kr', l['text'])]
        a0 = next((k for k in range(len(al) - 1, -1, -1) if re.search(r'감사\s*\(?감사위원회\)?\s*와의\s*커뮤니케이션|지배기구와의\s*커뮤니케이션$', al[k][1])
                   and re.match(r'^\d\.', al[k][1])), None)
        if a0 is None:
            continue
        ah = next((k for k in range(a0, min(len(al), a0 + 5)) if re.search(r'일자.*참석자|참석자.*방식', al[k][1])), a0)
        aud = _entries(al[ah + 1:])
        tbl = 'V-1 5) 내부감사기구와 회계감사인의 논의 ↔ 외부감사 실시내용 4. 감사(감사위원회)와의 커뮤니케이션'
        for a in aud:
            b = bmap.get(a['date'])
            if b is None:
                out.append(_row('감사인 커뮤니케이션', side, tbl, f"{a['date']} 회의", '당기', a['date'], None,
                                '불일치(사업보고서 논의 표에 이 일자 없음)', a_page=a['page']))
                continue
            out.append(_row('감사인 커뮤니케이션', side, tbl, f"{a['date']} 일자", '당기', a['date'], b['date'], '일치',
                            a_page=a['page'], b_page=b['page']))
            am, bm = METHOD.sub(lambda m: m.group(0)[:2], a['method']), METHOD.sub(lambda m: m.group(0)[:2], b['method'])
            if a['method'] or b['method']:
                out.append(_row('감사인 커뮤니케이션', side, tbl, f"{a['date']} 방식", '당기', a['method'], b['method'],
                                '일치' if am == bm else ('확인필요(방식을 한쪽에서 읽지 못함)' if not (am and bm) else '불일치'),
                                a_page=a['page'], b_page=b['page']))
            for role, key in (('감사인 참석자', 'auditor_side'), ('회사 참석자', 'company_side')):
                av, bv = a[key], b[key]
                if not av and not bv:
                    continue
                ka, kb = _role_kw(av), _role_kw(bv)
                if not bv and b['text']:   # 사업보고서가 '회사:'·'감사인:' 없이 '감사위원회, 업무수행이사'로만 적은 경우
                    kb_all = _role_kw(b['text'])
                    if ka:
                        res = '일치' if ka & kb_all else '확인필요(참석자 표기 다름)'
                        out.append(_row('감사인 커뮤니케이션', side, tbl, f"{a['date']} {role}", '당기', av,
                                        ', '.join(sorted(kb_all)), res, a_page=a['page'], b_page=b['page']))
                        continue
                fa, fb = _first_role(av), _first_role(bv)
                if not (fa and fb):
                    res = '확인필요(참석자를 한쪽에서 읽지 못함)'
                elif fa in _norm(bv) or fb in _norm(av) or (ka & kb):
                    res = '일치'
                elif ka and kb and not (ka & GENERIC) and not (kb & GENERIC):
                    res = '불일치'
                else:
                    res = '확인필요(참석자 표기 다름)'
                out.append(_row('감사인 커뮤니케이션', side, tbl, f"{a['date']} {role}", '당기', av, bv, res,
                                a_page=a['page'], b_page=b['page']))
            sim = _sim(_content(a), _content(b))
            out.append(_row('감사인 커뮤니케이션', side, tbl, f"{a['date']} 주요 논의 내용", '당기', _content(a).strip()[:120],
                            _content(b).strip()[:120], '일치' if sim >= 0.8 else ('확인필요(논의 내용 표현 다름)' if sim >= 0.4 else
                                                                               '확인필요(논의 내용 다름)'),
                            a_page=a['page'], b_page=b['page']))
    return out


# ---------------------------------------------------------------- ⑥ 내부회계관리제도 감사의견 · ⑦ 감사인 변경
def icfr(lines, audit_ov: dict) -> list:
    out = []
    s = _find(lines, r'감사인의\s*내부회계\s*관리\s*제도\s*감사\s*의견|내부회계관리제도\s*감사의견\s*\(?검토')
    if s is None:
        return out
    e = next((k for k in range(s + 1, min(len(lines), s + 40)) if re.match(r'^\d\.\s|^\d\)\s', lines[k][1])), s + 40)
    seg = lines[s + 1:e]
    data = [(pg, t) for pg, t in seg if re.search(r'회계법인|감사반', t) or re.search(r'(?<!\S)(감사|검토)(?!\S).*(적정|의견|결론)', t)
            or len(re.findall(r'(?<!\S)-(?!\S)', t)) >= 4]
    rows = {'별도': data[0] if data else None, '연결': data[1] if len(data) > 1 else None}
    tbl = 'V-2 감사인의 내부회계관리제도 감사의견(당기)'
    for side, ov in audit_ov.items():
        if not ov:
            continue
        v = {it['key']: it['value'] for it in ov}
        a = v.get('icfr') or ''
        r = rows.get(side) if rows.get(side) and not re.fullmatch(r'[\s\-]*', re.sub(r'[가-힣()]+관리제도|연결내부회계', '', rows[side][1])) else None
        if a.startswith('기재 없음'):
            if r and re.search(r'적정|비적정|의견거절|결론', r[1]):
                out.append(_row('내부회계관리제도', side, tbl, '감사(검토) 의견', '당기', a, r[1][:80],
                                '확인필요(감사보고서에 내부회계 의견 없음 - 별도 보고서에 첨부 여부 확인)', b_page=r[0]))
            continue
        if not r:
            out.append(_row('내부회계관리제도', side, tbl, '감사(검토) 의견', '당기', a, None,
                            '확인필요(사업보고서 표에서 해당 행을 찾지 못함)'))
            continue
        bt = r[1]
        ak = '검토' if a.startswith('검토') else '감사'
        bk = '검토' if re.search(r'(?<!\S)검토(?!\S)', bt) else ('감사' if re.search(r'(?<!\S)감사(?!\S)', bt) else None)
        out.append(_row('내부회계관리제도', side, tbl, '유형(감사/검토)', '당기', ak, bk,
                        '일치' if ak == bk else ('확인필요(유형을 읽지 못함)' if bk is None else '불일치'), b_page=r[0]))
        aop = '비적정' if '비적정' in a or '취약점' in a else ('의견거절' if '거절' in a else ('적정' if '적정' in a else None))
        bop = '비적정' if re.search(r'비적정|부적정|중요한\s*취약점\s*있', bt) else ('의견거절' if '거절' in bt else ('적정' if re.search(r'적정|효과적', bt) else None))
        if aop:
            out.append(_row('내부회계관리제도', side, tbl, '의견(결론)', '당기', a, bop,
                            '일치' if aop == bop else ('확인필요(의견을 읽지 못함)' if bop is None else '불일치'), b_page=r[0]))
        aud = re.sub(r'\s', '', v.get('auditor') or '')
        if aud and aud != '해당없음' and re.search(r'회계법인|감사반', bt):
            out.append(_row('내부회계관리제도', side, tbl, '감사인', '당기', v.get('auditor'),
                            (re.search(r'\S*(회계법인|감사반)', bt) or [None])[0], '일치' if aud in re.sub(r'\s', '', bt) else '불일치',
                            b_page=r[0]))
    return out


def auditor_change(lines, audit_ov: dict) -> list:
    """V-1 표의 전기 감사인이 당기와 다르면 감사보고서 '기타사항'에 전기 감사인(비교표시 전기 재무제표 감사)이 적혀 있어야 한다."""
    out = []
    s = _find(lines, r'^(\(?\d+\)|\d+\.|[가-하]\.)?\s*회계감사인의\s*명칭\s*및\s*감사의견')
    e = _find(lines, r'감사용역\s*체결현황', (s or 0) + 1)
    if s is None or e is None:
        return out
    seg = lines[s:e]
    names = []
    for pg, t in seg:
        for m in re.finditer(r'\S*(회계법인|감사반)', t):
            names.append((pg, m.group(0)))
    if not names:
        return out
    terms = [int(x) for _, t in seg for x in re.findall(r'제\s*(\d+)\s*기', t)]
    if len(set(terms)) < 2:
        return out
    # 당기 행(첫 이름)과 전기 행: 당기 블록 다음에 처음 나오는 다른 사업연도 행의 감사인
    cur = names[0][1]
    k_prev = next((k for k, (pg, t) in enumerate(seg) if re.search(r'\(\s*전\s*기\s*\)', t)), None)
    prev = None
    if k_prev is not None:
        around = [m.group(0) for _, t in seg[max(0, k_prev - 3):k_prev + 2] for m in re.finditer(r'\S*(회계법인|감사반)', t)]
        prev = around[0] if around else None
    if not prev:
        return out
    for side, ov in audit_ov.items():
        if not ov:
            continue
        v = {it['key']: it['value'] for it in ov}
        om = re.sub(r'\s', '', v.get('other_matter') or '')
        tbl = 'V-1 감사인(전기) ↔ 감사보고서 기타사항(비교표시 전기 재무제표 감사인)'
        if _norm(prev) != _norm(cur):
            res = ('일치' if _norm(prev) in _norm(om) else
                   '일치(감사보고서 기타사항에 타감사인이 전기 재무제표를 감사했다고 기재)' if re.search(r'타감사인|다른감사인|다른회계법인', om) else
                   '불일치(감사인이 바뀌었는데 감사보고서 기타사항에 전기 감사인 기재 없음)')
            out.append(_row('감사인 변경', side, tbl, '전기 감사인', '전기', (v.get('other_matter') or '')[:100], prev, res,
                            b_page=names[0][0]))
        else:
            other = [m.group(0) for m in re.finditer(r'\S*(회계법인|감사반)', v.get('other_matter') or '')]
            other = [x for x in other if _norm(x) != _norm(cur)]
            res = '일치' if not other else f"확인필요(감사보고서 기타사항에 다른 감사인 '{other[0]}' 기재 - 사업보고서는 전기도 {cur})"
            out.append(_row('감사인 변경', side, tbl, '전기 감사인', '전기', (v.get('other_matter') or '없음')[:100], prev, res,
                            b_page=names[0][0]))
    return out


def check(pages, audit: dict, audit_ov: dict) -> list:
    """audit: {'연결': Report|None, '별도': Report|None}, audit_ov: {'연결': overview|None, '별도': overview|None}"""
    lines = _lines(pages)
    out = []
    for fn, args in ((summary_fs, (lines, audit, audit_ov)), (dividends, (lines, audit, audit_ov)), (opinion, (lines, audit_ov)),
                     (auditor_change, (lines, audit_ov)), (audit_fee, (lines, audit_ov)), (communications, (lines, audit)),
                     (icfr, (lines, audit_ov))):
        try:
            out += fn(*args)
        except Exception as e:  # noqa: BLE001 - 한 항목이 실패해도 나머지는 진행
            out.append(_row(fn.__name__, '공통', '', '대사 실패', '', None, None, f'확인필요(대사 실패: {type(e).__name__}: {e})'))
    return out


def summary(rows, area='사업보고서 기타 대사(요약재무·배당·V.감사인 등)'):
    res = [r['result'] for r in rows]
    return {'area': area, 'total': len(res), 'ok': sum(1 for x in res if x.startswith('일치')),
            'rounding': res.count('단수차이'), 'mismatch': sum(1 for x in res if x.startswith('불일치')),
            'other': sum(1 for x in res if not x.startswith(('일치', '단수', '불일치')))}
