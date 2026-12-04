"""사업보고서 ↔ 감사보고서 대사.

사업보고서 'III. 재무에 관한 사항'에서 연결재무제표·연결재무제표 주석, 재무제표·재무제표 주석 부분만 잘라
감사보고서와 같은 구조(가상 페이지)로 만든 뒤, 원문↔PDF 대사와 같은 방식(재무제표 행 + 주석 칸)으로 비교한다.

사업보고서 재무제표는 3개 기간(당기·전기·전전기)을 싣는 경우가 많다.
 - 재무상태표·손익계산서·현금흐름표: 머리글 '제 n 기 제 n-1 기 제 n-2 기'가 3개면 맨 오른쪽 금액 열(전전기)을 뺀다.
 - 자본변동표: 기간 블록(기초~기말)이 3개면 가장 오래된 블록을 뺀다.
"""
import re

from . import audit_footing as af
from . import format_compare as fc
from . import prior_note_compare as pnc

H_III = re.compile(r'^III\.\s*재무에\s*관한\s*사항')
H_CONS_FS = re.compile(r'^\d\.\s*연결\s*재무제표$')
H_CONS_NT = re.compile(r'^\d\.\s*연결\s*재무제표\s*주석$')
H_SEP_FS = re.compile(r'^\d\.\s*재무제표$')
H_SEP_NT = re.compile(r'^\d\.\s*재무제표\s*주석$')
H_END = re.compile(r'^\d\.\s*(배당에\s*관한\s*사항|증권의\s*발행|기타\s*재무에\s*관한)|^IV\.\s*이사의|^V\.\s*회계감사인')
PERIOD_HDR = re.compile(r'^(제\s*\d+\s*(?:\(당\)|\(전\)|\(전전\))?\s*기\s*)+$')
AMT = re.compile(r'^\(?-?[\d,]+(?:\.\d+)?\)?$')
SUB_STMT = re.compile(r'^\d+(?:-\d+)?\.\s*')   # '2-1. 연결 재무상태표' · '1. 재 무 상 태 표' 소제목
STMT_NAME = re.compile(r'^(연결)?(재무상태표|포괄손익계산서|손익계산서|자본변동표|현금흐름표|이익잉여금처분계산서|결손금처리계산서)$')

A_NAME, B_NAME = '감사보고서', '사업보고서'


def is_business_report(pages) -> bool:
    """앞쪽 몇 쪽 안에 '사업보고서' 표지/목차와 'III. 재무에 관한 사항'이 있으면 사업보고서."""
    head = ' '.join(l['text'] for p in pages[:6] for l in p['lines'])
    if '사업보고서' not in head.replace(' ', '') and '반기보고서' not in head.replace(' ', '') \
            and '분기보고서' not in head.replace(' ', ''):
        return False
    return any(H_III.match(l['text'].strip()) for p in pages for l in p['lines'])


def _col_edges(lines):
    """금액 열의 오른쪽 끝 x 위치들(왼→오). 금액 토큰 x1 군집(6px 단위, 3회 이상)."""
    from collections import Counter
    x1s = [round(t['x1']) for l in lines for t in l['toks'] if AMT.match(t['t']) and ',' in t['t'] and t['x1'] > 100]
    c = Counter(x // 6 for x in x1s)
    groups = []
    for e in sorted(k for k, n in c.items() if n >= 3):
        if groups and e - groups[-1][-1] <= 2:
            groups[-1].append(e)
        else:
            groups.append([e])
    return [(g[0] * 6 - 6, g[-1] * 6 + 12, sum(c[k] for k in g)) for g in groups]   # (lo, hi, 금액 수)


def _normalize_cols(lines, three, keep_all=False):
    """재무제표 줄 정리: 3기간이면 맨 오른쪽(전전기) 금액을 빼고, 빈 칸(사업보고서는 '-' 없이 비워 둠)은 0으로 채워
    감사보고서와 같이 금액 2개짜리 행이 되게 한다."""
    edges = _col_edges(lines)
    if len(edges) < 2:
        return lines
    if not keep_all:
        # 금액이 가장 많이 몰린 열 n개(3기간이면 3, 아니면 2)만 기간 열로 본다 - 드문 위치(소계 들여쓰기 등)는 제외
        n = 3 if three else 2
        edges = sorted(sorted(edges, key=lambda e: -e[2])[:n])
        if len(edges) < 2:
            return lines
    edges = [(lo, hi) for lo, hi, _ in edges]
    if keep_all:   # 자본변동표: 열(자본 구성요소) 전부 유지, 빈 칸만 0으로
        keep, drop_lo = edges, None
    else:
        keep = edges[:-1] if three and len(edges) >= 3 else edges[-2:]
        drop_lo = edges[-1][0] if three and len(edges) >= 3 else None
    out = []
    for l in lines:
        toks = l['toks']
        is_amt = lambda t: (AMT.match(t['t']) or t['t'] == '-') and t['x1'] >= edges[0][0]
        if drop_lo is not None:
            # 가장 가까운 열이 전전기(맨 오른쪽) 열인 금액을 뺀다 - 칸 안에서 조금 비켜 찍힌 금액(x1 519 vs 543)도 포함
            cen = [(lo + hi) / 2 for lo, hi in edges]
            near_last = lambda t: min(range(len(cen)), key=lambda i: abs(cen[i] - t['x1'])) == len(cen) - 1
            toks = [t for t in toks if not (is_amt(t) and (t['x1'] >= drop_lo or near_last(t)))]
            if not toks:
                continue
        amts = [t for t in toks if is_amt(t)]
        if not any(',' in t['t'] or t['t'] == '-' for t in amts) or re.search(r'부터|까지|현재|Page', l['text']):
            amts = []   # 날짜·기수·쪽번호 줄은 금액 줄이 아님
        if amts and len(amts) < len(keep):
            have = {i for i, (lo, hi) in enumerate(keep) for t in amts if lo <= t['x1'] <= hi}
            if len(have) == len(amts):   # 모든 금액이 열 위치에 맞을 때만 채움
                for i, (lo, hi) in enumerate(keep):
                    if i not in have:
                        x1 = hi - 12
                        toks = toks + [{'t': '0', 'x0': x1 - 6, 'x1': x1}]
                toks = sorted(toks, key=lambda t: t['x0'])
        if toks is not l['toks']:
            l = {**l, 'toks': toks, 'text': ' '.join(t['t'] for t in toks)}
        out.append(l)
    return out


UNIT_FRAG = re.compile(r'^\(?\s*단위\s*:?\s*(천원|백만원|원)?\s*\)?$|^(천원|백만원|원)\)$')


def _strip_unit_frag(lines):
    """계정명 칸 안에 끼어든 '(단위 : 원)' 조각(주당이익 행) 제거 - 표 머리의 첫 단위 줄은 둔다."""
    out, seen_amt = [], False
    for l in lines:
        t = l['text'].strip()
        if seen_amt:
            if UNIT_FRAG.match(t):
                continue
            if '(단위' in t:
                i = next(k for k, x in enumerate(l['toks']) if x['t'].startswith('(단위'))
                toks = [x for k, x in enumerate(l['toks']) if k < i or not (x['t'] in (':', '원)', '천원)', '백만원)') or k == i)]
                toks = [x for x in toks if not x['t'].startswith('(단위')]
                if not toks:
                    continue
                l = {**l, 'toks': toks, 'text': ' '.join(x['t'] for x in toks)}
        if any(AMT.match(x['t']) and ',' in x['t'] for x in l['toks']):
            seen_amt = True
        out.append(l)
    return out


def _drop_oldest_sce_block(lines):
    """자본변동표: '기초' 행이 3번 이상이면 첫 기초~첫 기말(전전기) 블록을 지운다."""
    starts = [i for i, l in enumerate(lines) if '기초' in l['text'].replace(' ', '') and
              (any(AMT.match(t['t']) for t in l['toks']) or re.match(r'^\d{4}[.\-/]\d{1,2}[.\-/]\d{1,2}', l['text'].strip()))]
    if len(starts) < 3:
        return lines
    # 남긴 줄은 build()에서 원래 쪽 대신 머리글 쪽에 이어 붙임(자본변동표 열 머리글을 같은 쪽에서 찾도록)
    kept, off, prev = [], 2000, None   # 머리글 쪽 줄들과 세로 위치가 겹치지 않게
    for l in lines[starts[1]:]:
        if prev is not None and l['top'] < prev - 50:   # 원래 쪽이 바뀜 → 세로 위치가 겹치지 않게 밀어 둠
            off += 2000
        prev = l['top']
        kept.append({**l, 'top': l['top'] + off, '_pg': None})   # 머리글 쪽에 이어 붙임
    return lines[:starts[0]] + kept


def _clean_fs(lines):
    """재무제표 부분: 기간 머리글 정리, 3기간이면 전전기 제거."""
    # 재무제표별로 나눔
    blocks, cur, kind = [], [], None
    for l in lines:
        nm = SUB_STMT.sub('', l['text'].strip()).replace(' ', '')
        if STMT_NAME.match(nm) and nm != l['text'].strip():
            # 번호·자간을 뗀 제목만 남김 → 감사보고서 엔진이 재무제표 시작으로 인식
            l = {**l, 'text': nm, 'toks': [{'t': nm, 'x0': l['toks'][0]['x0'], 'x1': l['toks'][-1]['x1']}]}
        t = SUB_STMT.sub('', l['text']).replace(' ', '')
        k = ('BS' if t.endswith('재무상태표') else 'IS' if t.endswith(('손익계산서', '포괄손익계산서')) else
             'SCE' if t.endswith('자본변동표') else 'CF' if t.endswith('현금흐름표') else None)
        if k and k != kind:
            if cur:
                blocks.append((kind, cur))
            cur, kind = [], k
        cur.append(l)
    if cur:
        blocks.append((kind, cur))
    out = []
    for kind, bl in blocks:
        three = any(len(re.findall(r'제\s*\d+\s*(?:\([^)]*\))?\s*기', l['text'])) >= 3 and PERIOD_HDR.match(l['text'].strip())
                    for l in bl)
        three = three or sum(1 for l in bl if re.match(r'^제\s*\d+\s*기\s*\d{4}', l['text'].strip())) >= 3
        if three:
            bl = _drop_oldest_sce_block(bl) if kind == 'SCE' else bl
        if kind in ('BS', 'IS', 'CF'):
            bl = _normalize_cols(_strip_unit_frag(bl), three)
        elif kind == 'SCE':
            bl = _normalize_cols(bl, False, keep_all=True)
        # 기간 머리글 줄(제 11 기 제 10 기 …)은 금액 행으로 읽히지 않도록 뺀다
        bl = [l for l in bl if not PERIOD_HDR.match(l['text'].strip())]
        out.extend(bl)
    return out


BARE_PERIOD = re.compile(r'^(당\s*기\s*말?|전\s*기\s*말?|당\s*기\s*초|전\s*기\s*초)(?=\s*\(단위|\s*$)')


def _bracket_period(l):
    """XBRL 표준 주석 서식의 '당기 (단위 : 천원)' · '전기' 줄 → '(당기) (단위 : 천원)' (감사보고서 '(당기)' 표기와 같게)."""
    m = BARE_PERIOD.match(l['text'].strip())
    if not m or not l['toks']:
        return l
    toks = [dict(t) for t in l['toks']]
    toks[0]['t'] = f"({toks[0]['t']})"
    return {**l, 'toks': toks, 'text': ' '.join(t['t'] for t in toks)}


def split(pages):
    """사업보고서 페이지 → {'연결': 가상 pages, '별도': 가상 pages} (+ 원래 쪽번호 page_map)."""
    seq = [(p['page'], l) for p in pages for l in p['lines']]

    def find(rx, start=0):
        for i in range(start, len(seq)):
            t = seq[i][1]['text'].strip()
            if '...' in t or '···' in t or '…' in t:
                continue   # 목차
            if rx.match(t):
                return i
        return None

    iii = find(H_III)
    if iii is None:
        return {}
    cfs, cnt = find(H_CONS_FS, iii), find(H_CONS_NT, iii)
    sfs, snt = find(H_SEP_FS, iii), find(H_SEP_NT, iii)
    found = [x for x in (cfs, cnt, sfs, snt) if x is not None]
    if not found:
        return {}
    end = find(H_END, max(found))
    end = end if end is not None else len(seq)

    def build(a, b, c):
        fs_lines = _clean_fs([{**seq[i][1], '_pg': seq[i][0]} for i in range(a + 1, b)])   # _pg: 원래 쪽
        fs_orig = [seq[i][0] for i in range(a + 1, b)]
        newp, pmap = [], {}

        def newpage(orig):
            newp.append({'page': len(newp) + 1, 'lines': []})
            pmap[len(newp)] = orig
        # 재무제표: 원래 쪽 경계를 유지 (줄 → 원래 쪽)
        last = None
        for l in fs_lines:
            o = l.get('_pg') or (last if last is not None else fs_orig[0])
            if o != last:
                newpage(o); last = o
            newp[-1]['lines'].append(l)
        # 주석: '주석' 머리글 한 줄로 시작하는 새 쪽
        last = None
        for i in range(b, c):
            orig, l = seq[i]
            if i == b:
                newpage(orig); last = orig
                newp[-1]['lines'].append({**l, 'text': '주석', 'toks': [{'t': '주석', 'x0': 50, 'x1': 70}]})
                continue
            if orig != last:
                newpage(orig); last = orig
            newp[-1]['lines'].append(_bracket_period(l))
        return newp, pmap

    out = {}
    if cfs is not None and cnt is not None and cnt > cfs:
        out['연결'] = build(cfs, cnt, sfs if sfs is not None and sfs > cnt else end)
    if sfs is not None and snt is not None and snt > sfs:
        out['별도'] = build(sfs, snt, end)
    return out


def build_reports(path_or_pages, name=''):
    """사업보고서 → {'연결': Report, '별도': Report} (run() 까지 마친 상태)."""
    pages = path_or_pages if isinstance(path_or_pages, list) else af.Report(path_or_pages, name).pages
    # 쪽 번호: 원래 PDF 쪽의 바닥글('전자공시시스템 dart.fss.or.kr Page 43') 번호 = 감사보고서와 같은 기준
    printed = {}
    for p in pages:
        for l in p['lines'][::-1]:
            m = re.search(r'Page\s+(\d+)\s*$', l['text'])
            if m:
                printed[p['page']] = int(m.group(1)); break
    reps = {}
    for k, (ps, pmap) in split(pages).items():
        r = af.Report(ps, f'{name} 사업보고서({k})')
        try:
            r.run()
        except Exception as e:  # noqa: BLE001 - 한 부분이 실패해도 다른 부분은 대사
            r.errors = getattr(r, 'errors', []) + [f'사업보고서 {k} 분석 실패: {e}']
        r.page_map = {vp: printed.get(o, o) for vp, o in pmap.items()}
        reps[k] = r
    return reps


OPPOSITE = [('증가', '감소'), ('취득', '처분'), ('유입', '유출'), ('수익', '비용'), ('이익', '손실'), ('차입', '상환'),
            ('자산', '부채'), ('수취', '지급')]


def _opposite(a: str, b: str) -> bool:
    """금액은 같은데 계정명이 반대 뜻(증가↔감소 등)이면 어느 한쪽 계정명 오기 가능성.
    '영업이익(손실)' · '재고자산의 감소(증가)'처럼 한쪽 이름에 두 말이 함께 있으면 표기 방식 차이일 뿐."""
    ra, rb = re.sub(r'\s', '', a), re.sub(r'\s', '', b)
    ka, kb = fc._key(a), fc._key(b)
    for x, y in OPPOSITE:
        if (x in ra and y in ra) or (x in rb and y in rb):
            continue
        for p, q in ((x, y), (y, x)):
            if p in ka and q in kb and ka.replace(p, q) == kb:
                return True
    return False


_SCALE = {'천원': 1000, '백만원': 1e6}
FRAG = re.compile(r'^\(?-?\d{1,3}(?:,\d{3})*,$')


def _wrapped_notes(rep) -> set:
    """XBRL 표준 서식의 넓은 표는 원 단위 금액이 칸 안에서 '84,699,' / '123,456'처럼 줄바꿈된다 - 그런 주석 번호."""
    out = set()
    for no, lines in getattr(rep, 'note_text', {}).items():
        n = sum(1 for _, t in lines for w in t.split() if FRAG.match(w))
        if n >= 5:
            out.add(no)
    return out


NUM_TXT = re.compile(r'\(?-?\d{1,3}(?:,\d{3})+(?:\.\d+)?\)?')


def _note_numbers(rep) -> dict:
    """{주석번호: {절댓값 정수}} - 주석 본문 줄 전체(표가 아닌 서술·텍스트 칸이 섞인 표 포함)의 콤마 숫자."""
    out = {}
    for no, lines in getattr(rep, 'note_text', {}).items():
        st = out.setdefault(no, set())
        for _, t in lines:
            for m in NUM_TXT.findall(t):
                try:
                    st.add(round(abs(float(re.sub(r'[(),\-]', '', m)))))
                except ValueError:
                    pass
    return out


SUBTOTAL = re.compile(r'^[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩIVX]+\.|합계|소계|현금유입액|현금유출액|창출된\s*현금|창출된현금|금융손익$|영업외손익$')


def _loose(lbl: str) -> str:
    """계정명 느슨한 비교: 번호·공백·괄호·'의'·'측정' 제거 ('배당금의 지급' = '(4)배당금지급')."""
    t = re.sub(r'^\s*(\(?\d+\)|\d+\.|[가-하]\.|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+\.)', '', lbl or '')
    return re.sub(r'\s|\(.*?\)|의|측정|으로인한|로인한', '', t)


def _fs_regroup(rows, biz_rep):
    """재무제표 행 중 한쪽에만 있는 행 정리.
    ① 감사보고서 여러 행의 합 = 사업보고서 한 행(사업보고서는 XBRL 표준 계정으로 묶어 표시: '매입채무 및 기타유동채무') → 일치(통합 표시)
    ② 사업보고서 여러 행의 합 = 감사보고서 한 행 → 일치(분리 표시)
    ③ 그래도 남은 감사보고서 소계 행(로마자 구분·유입액/유출액·합계) → 참고(사업보고서는 소계 행 없음)"""
    from itertools import combinations
    fs = [r for r in rows if r['area'] == '재무제표' and r['stmt'] != '자본변동표']
    a_only = {}
    for r in fs:
        if r['result'] == f'{B_NAME}에 없음':
            a_only.setdefault((r['stmt'], r['row']), {})[r['period']] = r
    b_vals = {}
    for code, stmt in (('BS', '재무상태표'), ('IS', '손익계산서'), ('CF', '현금흐름표')):
        for x in biz_rep.fs_rows.get(code, []):
            b_vals.setdefault((stmt, x['label']), []).append((x['cy'] or 0, x['py'] or 0))
    b_only = [r for r in fs if r['result'] == f'{A_NAME}에 없음']
    av = lambda k, per: (a_only[k].get(per) or {}).get('a') or 0
    used_a = set()
    # ⓪ 같은 계정인데 금액이 다르고, 차이 = 감사보고서에만 있는 행 1~3개의 합 → 사업보고서가 그 행을 포함해 표시
    mism = {}
    for r in fs:
        if r['result'] == '불일치':
            mism.setdefault((r['stmt'], r['row']), {})[r['period']] = r
    for k, per_rows in mism.items():
        d = {per: (x['b'] or 0) - (x['a'] or 0) for per, x in per_rows.items()}
        keys = [q for q in a_only if q[0] == k[0] and q not in used_a][:18]
        hit = None
        for n in (1, 2, 3):
            for combo in combinations(keys, n):
                if all(abs(sum(av(q, per) for q in combo) - dv) < 0.5 for per, dv in d.items()):
                    hit = combo; break
            if hit:
                break
        if hit:
            names = ', '.join(q[1] for q in hit)[:80]
            for x in per_rows.values():
                x['result'] = f'일치({B_NAME}는 다음 행을 포함해 표시: {names})'
            for q in hit:
                used_a.add(q)
                for x in a_only[q].values():
                    x['result'] = f"일치({B_NAME}는 '{k[1]}'에 포함해 표시)"
    for br_ in b_only:
        cands = b_vals.get((br_['stmt'], br_['row']), [])
        if not cands:
            continue
        bcy, bpy = cands[0]
        if not bcy and not bpy:
            continue
        keys = [k for k in a_only if k[0] == br_['stmt'] and k not in used_a][:18]
        hit = None
        for n in (2, 3, 4):
            for combo in combinations(keys, n):
                if abs(sum(av(k, '당기') for k in combo) - bcy) < 0.5 and abs(sum(av(k, '전기') for k in combo) - bpy) < 0.5:
                    hit = combo; break
            if hit:
                break
        if hit:
            for k in hit:
                used_a.add(k)
                for r in a_only[k].values():
                    r['result'] = f"일치({B_NAME}는 합쳐서 표시: '{br_['row']}')"
            br_['result'] = f"일치({A_NAME}는 나누어 표시: {', '.join(k[1] for k in hit)[:80]})"
    # ② 사업보고서 여러 행 = 감사보고서 한 행
    b_rest = [r for r in b_only if r['result'] == f'{A_NAME}에 없음']
    for k, per_rows in a_only.items():
        if k in used_a:
            continue
        acy, apy = av(k, '당기'), av(k, '전기')
        if not acy and not apy:
            continue
        pool = [r for r in b_rest if r['stmt'] == k[0] and b_vals.get((r['stmt'], r['row']))][:18]
        val = lambda r: b_vals[(r['stmt'], r['row'])][0]
        hit = None
        for n in (2, 3, 4):
            for combo in combinations(pool, n):
                if abs(sum(val(r)[0] for r in combo) - acy) < 0.5 and abs(sum(val(r)[1] for r in combo) - apy) < 0.5:
                    hit = combo; break
            if hit:
                break
        if hit:
            used_a.add(k)
            for r in per_rows.values():
                r['result'] = f"일치({B_NAME}는 나누어 표시: {', '.join(x['row'] for x in hit)[:80]})"
            for r in hit:
                r['result'] = f"일치({A_NAME}는 합쳐서 표시: '{k[1]}')"
                b_rest.remove(r)
    # ③ 금액 절댓값이 같고 이름·부호 표시만 다른 행('기타비용' -1,355 ↔ '기타손실' 1,355, '이자수익' ↔ '이자수익에 대한 조정')
    for k, per_rows in a_only.items():
        if k in used_a:
            continue
        acy, apy = abs(av(k, '당기')), abs(av(k, '전기'))
        if not acy and not apy:
            continue
        m = [r for r in b_rest if r['stmt'] == k[0] and b_vals.get((r['stmt'], r['row'])) and
             (abs(b_vals[(r['stmt'], r['row'])][0][0]), abs(b_vals[(r['stmt'], r['row'])][0][1])) == (acy, apy)]
        if len(m) == 1:
            used_a.add(k)
            same = _loose(k[1]) == _loose(m[0]['row'])
            for r in per_rows.values():
                r['result'] = (f"일치(부호 표시만 다름 - {B_NAME}: '{m[0]['row']}')" if same else
                               f"확인필요(계정명·부호 표시 다름 - {B_NAME}: '{m[0]['row']}')")
            m[0]['result'] = (f"일치(부호 표시만 다름 - {A_NAME}: '{k[1]}')" if same else
                              f"확인필요(계정명·부호 표시 다름 - {A_NAME}: '{k[1]}')")
            b_rest.remove(m[0])
    for k, per_rows in a_only.items():
        if k not in used_a and SUBTOTAL.search(re.sub(r'\s', '', k[1])):
            for r in per_rows.values():
                r['result'] = f'참고(소계 행 - {B_NAME}에는 이 소계가 없음)'


def compare(audit_rep, biz_rep) -> list:
    """감사보고서(a) ↔ 사업보고서(b): 재무제표 행 + 주석 칸."""
    rows = fc.compare_fs(audit_rep, biz_rep, A_NAME, B_NAME) + fc.compare_notes(audit_rep, biz_rep, A_NAME, B_NAME)
    fc._fix_mismatch_by_alt(rows)
    fc._explain_by_presence(rows, A_NAME, B_NAME)
    # 사업보고서 주석은 XBRL 표준 서식이라 표 모양(텍스트 칸이 낀 표·축 배치)이 달라 칸 짝이 안 맞는 경우가 많다.
    # 한쪽에만 읽힌 칸이라도 그 금액이 상대 문서 같은 주석 본문에 그대로 있으면 내용은 같음(표 구성만 다름)
    na, nb = _note_numbers(audit_rep), _note_numbers(biz_rep)
    # 주석 번호가 문서마다 다를 수 있음 → 제목으로 짝지은 번호(감사보고서 n ↔ 사업보고서 m)
    a2b = {r['cur_no']: r['prior_no'] for r in pnc.compare_note_lists(audit_rep, biz_rep) if r['cur_no'] and r['prior_no']}
    b2a = {v: k for k, v in a2b.items()}

    def has(nums, v):
        """같은 숫자, 또는 단위만 다른 같은 금액(천원 ↔ 원·백만원 ↔ 천원, 반올림 1 이내)."""
        v = round(abs(v))
        if v in nums:
            return True
        return v >= 1000 and any(abs(n / 1000 - v) <= 1 or abs(n * 1000 - v) <= 1000 for n in nums
                                 if n and (abs(n / 1000 - v) <= 1 or abs(n - v / 1000) <= 1))
    wrapped = _wrapped_notes(biz_rep)
    na_all = set().union(*na.values()) if na else set()
    nb_all = set().union(*nb.values()) if nb else set()
    for r in rows:
        if r['area'] != '주석' or not (r['result'] == '불일치' or r['result'].startswith('확인필요(한쪽만')) or \
                r['a'] is None or r['b'] is None:
            continue
        sa_, sb_ = r['a'] * _SCALE.get(r['unit'], 1), r['b'] * _SCALE.get(r.get('b_unit') or r['unit'], 1)
        if has(nb.get(a2b.get(r['note'], r['note']), ()), r['a']) and has(na.get(r['note'], ()), r['b']):
            r['result'] = f'일치(같은 금액이 양쪽 같은 주석에 있음 - 칸 위치만 다르게 읽힘)'
        elif r['result'] == '불일치' and ((r['a'] > 0) != (r['b'] > 0) or max(abs(r['a']), abs(r['b'])) > 3 * max(1, min(abs(r['a']), abs(r['b'])))):
            # 부호가 다르거나 3배 넘게 차이 → 같은 항목끼리 짝지어졌다고 보기 어려움(표 구성 차이)
            r['result'] = '확인필요(짝지은 칸이 같은 항목인지 불확실 - 표 구성 다름)'
    for r in rows:
        if r['area'] != '주석' or not r['result'].startswith('확인필요(') or '부호' in r['result']:
            continue
        if r['note'] in wrapped or b2a.get(r['note']) in wrapped or a2b.get(r['note']) in wrapped:
            pass
        if r['b'] is None and r['a'] not in (None, 0) and has(nb.get(a2b.get(r['note'], r['note']), ()), r['a']):
            r['result'] = f'일치(같은 주석에 같은 금액 있음 - {B_NAME} 표 구성 다름)'
        elif r['a'] is None and r['b'] not in (None, 0) and has(na.get(b2a.get(r['note'], r['note']), ()), r['b']):
            r['result'] = f'일치(같은 주석에 같은 금액 있음 - {B_NAME} 표 구성 다름)'
        elif r['b'] is None and r['a'] and has(nb_all, r['a']):
            r['result'] = f'참고(같은 금액이 {B_NAME} 다른 주석에 있음 - 주석 구성 다름)'
        elif r['a'] is None and r['b'] and has(na_all, r['b']):
            r['result'] = f'참고(같은 금액이 {A_NAME} 다른 주석에 있음 - 주석 구성 다름)'
        elif (r['b'] is None and a2b.get(r['note'], r['note']) in wrapped) or (r['a'] is None and r['note'] in wrapped):
            r['result'] = f'참고({B_NAME} 표의 숫자가 좁은 칸 안에서 줄바꿈되어 읽을 수 없음 - 원문 확인)'
    # 한쪽에만 남은 칸끼리 같은 주석에서 1단위 차이(천원 반올림)면 단수차이로 짝지음
    a_only = [r for r in rows if r['area'] == '주석' and r['b'] is None and r['a'] and r['result'].startswith('확인필요(')]
    b_only = [r for r in rows if r['area'] == '주석' and r['a'] is None and r['b'] and r['result'].startswith('확인필요(')]
    for r in a_only:
        m = next((q for q in b_only if q['note'] == r['note'] and abs(abs(q['b']) - abs(r['a'])) <= 1
                  and (q['b'] > 0) == (r['a'] > 0) and r['unit'] in ('천원', '백만원')), None)
        if m:
            r.update(b=m['b'], b_page=m['b_page'], diff=r['a'] - m['b'], result='단수차이')
            b_only.remove(m); rows.remove(m)
    _fs_regroup(rows, biz_rep)
    for r in rows:
        if r['stmt'] == '자본변동표' and r['result'] == '불일치' and r['a'] is not None and r['b'] is not None and \
                (not r['a'] or not r['b'] or (r['a'] > 0) != (r['b'] > 0) or
                 max(abs(r['a']), abs(r['b'])) > 3 * min(abs(r['a']), abs(r['b']))):
            # 한쪽 0·부호 반대·3배 넘는 차이 → 자본변동표 행·열 구성이 달라 다른 칸끼리 짝지어졌을 가능성
            r['result'] = '확인필요(자본변동표 행·열 구성 다름 - 짝지은 칸 확인)'

    for r in rows:
        if r['area'] == '재무제표' and r['result'] == '불일치' and r['a'] and r['b'] and abs(abs(r['a']) - abs(r['b'])) < 0.5:
            # 감사보고서는 '현금유출' 묶음 아래 양수, 사업보고서(XBRL 표준)는 음수(괄호)로 표시
            r['result'] = ('일치(부호 표시만 다름 - 현금유출 표시 방식)' if r['stmt'] == '현금흐름표'
                           else '확인필요(부호 표시만 다름)')
        if r['area'] == '재무제표' and r['result'].startswith('일치') and r.get('b_row') and _opposite(r['row'], r['b_row']):
            r['result'] = f"확인필요(계정명 다름 - {B_NAME}: '{r['b_row']}')"
        # 사업보고서 주석은 XBRL(원 단위)에서 천원·백만원으로 다시 반올림해 그리는 경우가 있어 1단위 차이가 날 수 있음
        if r['result'] == '불일치' and r['area'] == '주석' and r['unit'] in ('천원', '백만원') and \
                r['diff'] is not None and abs(r['diff']) <= 1:
            r['result'] = '단수차이'
    return fc._sort(rows)


def summary(rows):
    return fc.summary(rows, '감사보고서 ↔ 사업보고서 대사')


def add_sheet(wb, name, rows, title='감사보고서 ↔ 사업보고서 대사 (재무제표·주석 칸 단위)'):
    fc.add_sheet(wb, name, rows, A_NAME, B_NAME, title)
