"""사업보고서 항목별 ↔ 감사보고서 대사 (사용자 검토표 '사업보고서_리뷰.xlsx' 기준, 2026-12-05).

사업보고서의 장·절(biz_sections)마다 감사보고서의 어느 부분(주석·재무제표)과 맞춰 볼지 정해 두고,
① 공통: 사업보고서 표의 행(이름 + 금액)을 대응 주석의 같은 이름 행 / 같은 금액과 대사
② 항목별: 검토표 비고에 적힌 대사(종속회사 수·명단, 주식수, 매출 내부거래 기준, 환율 민감도 합계, 액면가,
   재고실사일, 운영실태보고서, 최대주주, 타법인출자 상세 등)
감사보고서는 사업보고서 I~XI장(연결 대상 항목)은 연결감사보고서(종속기업이 없으면 개별), IX장·XII-3 타법인출자는
별도(개별)감사보고서와 대사한다. 재무제표·주석(III-2~5)·요약재무·배당·V장은 biz_report / biz_other 가 맡는다.
"""
from __future__ import annotations

import re

from . import biz_sections as bs

B = '사업보고서'
NUM = re.compile(r'^\(?-?[\d,]*\d(?:\.\d+)?\)?%?$')
DATE = re.compile(r'(20\d{2}|19\d{2})\s*(?:년|\.|-)\s*(\d{1,2})\s*(?:월|\.|-)\s*(\d{1,2})\s*일?')
SCALE = {'원': 1, '천원': 1e3, '백만원': 1e6, '억원': 1e8}

# 감사보고서 주석 범주(제목 키워드)
CAT = {
    '개요': r'일반\s*사항|회사의\s*개요|당사의\s*개요|지배기업의\s*개요|^회사\s*개요',
    '부문': r'부문',
    '매출': r'매출|영업수익|고객과의\s*계약',
    '자본': r'^자본$|자본금|자본잉여금|자본조정|기타자본|^자본\s*\(|납입자본',
    '주식기준': r'주식기준|주식선택권|주식매수선택권',
    '자기주식': r'자기주식',
    '재고': r'재고자산',
    '위험': r'위험\s*관리|재무위험|금융위험',
    '금융상품': r'금융상품',
    '공정가치': r'공정가치',
    '파생': r'파생',
    '판관비': r'판매비|관리비',
    '비용성격': r'비용의\s*성격',
    '무형': r'무형자산|개발비',
    '사채': r'사채|전환|신주인수권|채무증권|기업어음|조건부자본|우선주|차입금',
    '채권': r'매출채권|채권|손실충당금|대손',
    '투자부동산': r'투자부동산',
    '우발': r'우발|약정|담보|지급보증|소송',
    '사업결합': r'사업결합|합병|분할|주식교환|처분|매각예정|중단영업',
    '특수관계': r'특수관계',
    '현금흐름': r'현금흐름',
    '투자주식': r'종속기업|관계기업|공동기업|투자주식|지분법',
}

# 사업보고서 절 → (감사보고서 구분, 주석 범주, 재무제표 포함)
SECTION_MAP = {
    'I-3': ('연결', ['자본'], False),
    'II-3': ('연결', ['재고'], False),
    'II-4': ('연결', ['부문', '매출'], True),
    'II-5': ('연결', ['위험', '금융상품', '공정가치', '파생'], False),
    'II-6': ('연결', ['판관비', '비용성격', '무형'], True),
    'III-7': ('연결', ['자본', '사채'], False),
    'III-8': ('연결', ['채권', '재고', '공정가치', '투자부동산', '금융상품'], False),
    'IV-3': ('연결', ['부문'], True),
    'IV-4': ('연결', ['사채', '현금흐름'], True),
    'IV-5': ('연결', ['우발'], False),
    'VIII-2': ('연결', ['주식기준'], False),
    'X': ('연결', ['특수관계'], False),
    'XI-1': ('연결', ['우발', '사업결합'], False),
    'XI-2': ('연결', ['우발', '사업결합'], False),
    'XI-3': ('연결', ['우발', '사업결합'], False),
    'XI-4': ('연결', ['우발', '사업결합'], False),
}
TITLE = {'I-1': '회사의 개요', 'I-2': '회사의 연혁', 'I-3': '자본금 변동사항', 'I-4': '주식의 총수 등',
         'II-3': '원재료 및 생산설비', 'II-4': '매출 및 수주상황', 'II-5': '위험관리 및 파생거래',
         'II-6': '주요계약 및 연구개발활동', 'III-6': '배당에 관한 사항', 'III-7': '증권의 발행을 통한 자금조달',
         'III-8': '기타 재무에 관한 사항', 'IV-2': '경영진단 개요', 'IV-3': '재무상태 및 영업실적',
         'IV-4': '유동성 및 자금조달과 지출', 'IV-5': '부외거래', 'V-2': '내부통제에 관한 사항',
         'VI-3': '주주총회 등에 관한 사항', 'VII': '주주에 관한 사항', 'VIII-2': '임원의 보수 등',
         'IX': '계열회사 등에 관한 사항', 'X': '대주주 등과의 거래내용', 'XI-1': '공시내용 진행 및 변경사항',
         'XI-2': '우발부채 등에 관한 사항', 'XI-3': '제재 등과 관련된 사항', 'XI-4': '작성기준일 이후 발생한 주요사항',
         'XII-1': '연결대상 종속회사 현황(상세)', 'XII-2': '계열회사 현황(상세)', 'XII-3': '타법인출자 현황(상세)'}

COUNTRY = re.compile(r'대한민국|한국|미국|중국|일본|베트남|홍콩|대만|싱가포르|인도네시아|인도(?!네)|태국|말레이시아|필리핀|'
                     r'캄보디아|미얀마|몽골|네팔|호주|뉴질랜드|캐나다|멕시코|브라질|칠레|독일|영국|프랑스|이탈리아|스페인|'
                     r'네덜란드|폴란드|헝가리|체코|슬로바키아|루마니아|러시아|터키|튀르키예|덴마크|스웨덴|핀란드|노르웨이|'
                     r'스위스|오스트리아|벨기에|아일랜드|룩셈부르크|이스라엘|아랍에미리트|UAE|사우디|카자흐스탄|우즈베키스탄|'
                     r'남아프리카|탄자니아|케냐|나이지리아|이집트')
GENERIC_LBL = re.compile(r'^(합계|소계|계|총계|합|기타|구분|비고|-|당기|전기|당기말|전기말|기초|기말|증가|감소)$')


# ------------------------------------------------------------------ 공통 도구
def _num(t):
    t = t.strip()
    if t in ('-', '－', '—'):
        return 0.0
    if not NUM.match(t) or re.fullmatch(r'\(?-?\)?', t):
        return None
    neg = t.startswith('(') or t.startswith('-')
    try:
        v = float(re.sub(r'[(),%\-]', '', t))
    except ValueError:
        return None
    return -v if neg else v


def _key(lbl: str) -> str:
    t = re.sub(r'^\s*(?:[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]+\.|[IVX]+\.|\(?\d{1,2}\)|\d{1,2}\.|[가-하]\.|[①-⑳]|주\d\)|※)\s*', '', lbl or '')
    t = re.sub(r'\(\*\d*\)|\(주\d*[,\d]*\)|\*\d*', '', t)
    return re.sub(r'[\s·ㆍ,.()\[\]<>]', '', t)


def _norm_name(t: str) -> str:
    t = re.sub(r'\((?:前|舊|구)\s*[^()]*(?:\([^()]*\)[^()]*)*\)', '', t or '')
    t = re.sub(r'\(주\d[^)]*\)|\(\*\d*[,\d]*\)', '', t)
    t = re.sub(r'\(주\)|㈜|주식회사|유한회사|\(유\)|\(사\)', '', t)
    t = t.lower()
    t = re.sub(r'co\.?,?\s*ltd\.?|corporation|corp\.?|inc\.?|l\.?l\.?c\.?|limited|company|jointstock|joint stock', '', t)
    return re.sub(r'[^0-9a-z가-힣]', '', t)


def _name_hit(name_key: str, text_key: str) -> bool:
    if len(name_key) < 3:
        return False
    k = name_key[:max(6, min(len(name_key), 12))]
    return k in text_key


def parse_rows(lines):
    """[(쪽, 글자)] → [{'label','vals','pct','scale','count','page','text'}] (끝쪽 숫자를 금액으로)"""
    out, scale, count = [], 1, False
    for pg, t in lines:
        m = re.search(r'단위\s*[:：]?\s*([^)]*)', t)
        if m:
            u = m.group(1)
            sm = re.search(r'백만원|천원|억원|원', u)
            if sm:
                scale, count = SCALE[sm.group(0)], False
            elif re.search(r'(?<![가-힣])주(?![가-힣])', u):
                scale, count = 1, True
            continue
        toks = t.split()
        vals, pct = [], []
        while toks:
            x = toks[-1]
            if x.endswith('%') and _num(x[:-1]) is not None:
                pct.insert(0, _num(x[:-1])); toks.pop(); continue
            v = _num(x)
            if v is None:
                break
            if re.fullmatch(r'(19|20)\d{2}', x):   # 연도
                break
            vals.insert(0, v); toks.pop()
        label = ' '.join(toks)
        if vals or pct:
            out.append({'label': label, 'key': _key(label), 'vals': vals, 'pct': pct, 'scale': scale,
                        'count': count, 'page': pg, 'text': t})
    return out


def _close(bv, bs_, av, as_):
    """두 금액이 같은지(단위가 다르면 큰 단위 반올림 1 허용)."""
    if bv is None or av is None:
        return False
    x, y = bv * bs_, av * as_
    if bs_ == as_:
        return abs(x - y) <= 0.5
    big = max(bs_, as_)
    # 단위가 다르면 큰 단위로 반올림한 값끼리 - 0이나 아주 작은 금액(큰 단위 100 미만)은 우연히 같아 보이므로 제외
    if not bv or not av or min(abs(x), abs(y)) < 100 * big:
        return False
    return abs(x - y) <= big


def _round_eq(bv, bs_, av, as_):
    """같은 회사·같은 행 안에서의 단위 환산 비교(작은 금액도 허용): 큰 단위로 반올림한 차이가 1 이내."""
    if bv is None or av is None:
        return False
    return abs(bv * bs_ - av * as_) <= max(bs_, as_) * 1.0 and (bv != 0) == (av != 0)


def _fs_scale(rep) -> float:
    s = getattr(rep, 'sections', {}) or {}
    st = s.get('fs_start') or 1
    for p in rep.pages[max(0, st - 1):st + 2]:
        for l in p['lines']:
            m = re.search(r'단위\s*[:：]?\s*(백만원|천원|원)', l['text'])
            if m:
                return SCALE[m.group(1)]
    return 1


def notes_for(rep, cats):
    if rep is None:
        return []
    idx = getattr(rep, 'note_index', []) or []
    out = []
    for c in cats:
        if c == '개요' and idx:
            out.append(idx[0]['no'])
        rx = re.compile(CAT[c])
        out += [n['no'] for n in idx if rx.search(re.sub(r'\s+', ' ', n['title']).strip())]
    seen, res = set(), []
    for n in out:
        if n not in seen:
            seen.add(n); res.append(n)
    return res


class AuditIndex:
    """감사보고서 한 권: 주석별 행(이름+금액), 재무제표 행."""

    def __init__(self, rep):
        self.rep = rep
        self.rows = {}
        for no, ls in (getattr(rep, 'note_text', {}) or {}).items():
            self.rows[no] = [dict(r, note=no) for r in parse_rows([(rep.pg(pg), t) for pg, t in ls])]
        sc = _fs_scale(rep)
        self.fs = []
        for code in ('BS', 'IS', 'CF'):
            for r in rep.fs_rows.get(code, []):
                vals = [v for v in (r['cy'], r['py']) if v is not None]
                if vals:
                    self.fs.append({'label': r['label'], 'key': _key(r['label']), 'vals': [r['cy'] or 0, r['py'] or 0],
                                    'pct': [], 'scale': sc, 'count': False, 'page': rep.pg(r['page']), 'note': '재무제표'})

    def pool(self, notes, with_fs=False):
        out = []
        for n in notes:
            out += self.rows.get(n, [])
        return out + (self.fs if with_fs else [])

    def text(self, notes):
        return [(self.rep.pg(pg), t) for n in notes for pg, t in (self.rep.note_text.get(n) or [])]


def _row(sec, side, table, item, a, b, result, a_page=None, b_page=None, unit=''):
    diff = (a - b) if isinstance(a, (int, float)) and isinstance(b, (int, float)) else None
    return {'area': f"{sec} {TITLE.get(sec, '')}".strip(), 'stmt': side, 'note': None, 'table': table, 'row': item,
            'col': '', 'period': '당기', 'a': a, 'b': b, 'diff': diff, 'unit': unit, 'result': result,
            'a_page': a_page, 'b_page': b_page}


def _where(r):
    return f"주석 {r['note']}" if r['note'] != '재무제표' else '재무제표'


# ------------------------------------------------------------------ ① 공통: 행 단위 대사
def generic(sec_key, lines, idx: AuditIndex, side, cats, with_fs, basis='', skip=()):
    out = []
    seen = set()
    notes = notes_for(idx.rep, cats)
    pool = idx.pool(notes, with_fs)
    if not pool:
        return out
    tag = f' [{basis}]' if basis else ''
    parsed = parse_rows([x for x in lines if x not in skip])
    by_key = {}
    for r in parsed:
        if r['vals']:
            by_key.setdefault(r['key'], []).append(r['vals'][0] * r['scale'])
    for r in parsed:
        vals = [v for v in r['vals']]
        if not vals or not r['label'] or len(_key(r['label'])) < 2:
            continue
        v0 = vals[0]
        if not v0 or (abs(v0) < 100 and not r['count']):   # 0·작은 수(일수·개수·비율)는 건너뜀
            continue
        if re.search(r'\d{4}년|\d{1,2}월|\d{1,2}일', r['label']) and len(vals) == 1:
            continue
        k = r['key']
        repeat = k in seen
        seen.add(k)
        same = [a for a in pool if a['key'] == k] if not GENERIC_LBL.match(k) else []
        hit = next(((a, av) for a in same for av in a['vals'] if _close(v0, r['scale'], av, a['scale'])), None)
        if hit:
            a, av = hit
            out.append(_row(sec_key, side, _where(a), r['label'], av, v0, '일치' + tag, a['page'], r['page']))
            continue
        any_hit = next(((a, av) for a in pool for av in a['vals'] if _close(v0, r['scale'], av, a['scale'])), None)
        if any_hit:
            a, av = any_hit
            out.append(_row(sec_key, side, _where(a), r['label'], av, v0,
                            f"일치({_where(a)}에 같은 금액 - '{a['label'][:20]}'){tag}", a['page'], r['page']))
        elif same:
            a = same[0]
            av0 = a['vals'][0] if a['vals'] else None
            ratio = abs(v0 * r['scale']) / abs(av0 * a['scale']) if av0 else 0
            seq = by_key.get(k, [])
            seg_sum = next((n for n in range(2, min(5, len(seq)) + 1)
                            if any(abs(sum(seq[:n]) - x * a['scale']) <= max(r['scale'], a['scale'])
                                   for x in a['vals'] if x)), None)
            if seg_sum and not repeat:
                out.append(_row(sec_key, side, _where(a), r['label'], av0, v0,
                                f'일치(같은 이름 행 {seg_sum}개 합 - 사업부문 등으로 나뉜 표){tag}', a['page'], r['page']))
                continue
            # 차이가 같은 표의 다른 행(미착품 등) 금액과 같으면 분류 차이
            tol = max(r['scale'], a['scale'])
            gap = (av0 or 0) * a['scale'] - v0 * r['scale']
            diff_hit = next((x for x in parsed if x is not r and x['page'] == r['page'] and x['vals'] and x['vals'][0]
                             and abs(gap - x['vals'][0] * x['scale']) <= tol), None) if av0 else None
            if repeat:
                res = '참고(같은 이름 행이 앞에 있음 - 전기·전전기 표로 보임)'
            elif diff_hit:
                res = (f"참고(차이가 같은 표 '{diff_hit['label'][:15]}' 행 금액과 같음 - "
                       f"감사보고서는 두 행을 합쳐 표시한 분류 차이)")
            elif len(seq) >= 3:
                res = '참고(같은 이름 행이 여러 개 - 사업부문·기간별로 나뉜 표로 보임)'
            elif not (0.2 <= ratio <= 5):
                res = '참고(같은 이름 행이 있으나 금액 규모가 달라 다른 표로 보임)'
            else:
                res = '확인필요(같은 이름 행의 금액이 다름 - 단위·기준일 확인)'
            out.append(_row(sec_key, side, _where(a), r['label'], av0, v0, res + tag, a['page'], r['page']))
        else:
            out.append(_row(sec_key, side, '', r['label'], None, v0,
                            f'참고(감사보고서 대응 주석에서 같은 금액을 찾지 못함){tag}', None, r['page']))
    return out


# ------------------------------------------------------------------ ② 항목별 대사
def _sub_lines(sec, key):
    return bs.text(sec, key)


def _audit_subs(idx: AuditIndex):
    """연결감사보고서 주석 1의 종속기업 표 → (기말 수, 증가 수, 감소 수, 회사 줄들, 쪽)."""
    rep = idx.rep
    no = rep.note_index[0]['no'] if getattr(rep, 'note_index', None) else None
    if no is None:
        return None
    ls = [(rep.pg(pg), t) for pg, t in rep.note_text.get(no, [])]
    st = next((i for i, (_, t) in enumerate(ls) if '종속기업' in t and re.search(r'현황|개요|내역', t)), None)
    if st is None:
        return None
    # 표가 끝나는 줄: 첫 회사 행이 나온 뒤의 다음 소제목·요약재무정보 줄
    first = next((i for i in range(st + 1, min(len(ls), st + 15)) if COUNTRY.search(ls[i][1])), st)
    en = next((i for i in range(first + 1, len(ls)) if re.match(r'^\(\d+\)\s*\S{2}|^\d\)\s*\S{2}|^[가-하]\.\s', ls[i][1]) or
               re.search(r'요약\s*재무|재무\s*정보|재무\s*현황|비지배\s*지분에', ls[i][1])), len(ls))
    reg = ls[st:en]
    end_n, rows = 0, []
    for pg, t in reg:
        if not COUNTRY.search(t) or re.search(r'소재지|소재국', t) or \
                re.search(r'습니다|하였|되었|하여|으며|이며|에서\s|으로\s|입니다', t):
            continue
        toks = re.findall(r'(?<![\w.])(\d{1,3}(?:\.\d+)?%?|-)(?![\w.])', re.sub(r'\(\*?주?\d*[,\d]*\)|\*\d*', ' ', t))
        # 당기말 지분율 '-' 이고 전기말에만 지분율이 있는 행 = 당기 중 제외
        if len(toks) >= 2 and toks[0] == '-':
            continue
        end_n += 1
        rows.append((pg, t))
    # 기초 수: 모든 행에 당기·전기 지분율 칸이 있을 때만 (전기말 칸이 숫자인 행 + 당기 중 제외된 행)
    allrows = []
    for pg, t in reg:
        if COUNTRY.search(t) and not re.search(r'소재지|소재국|습니다|하였|되었|하여|으며|이며|에서\s|으로\s|입니다', t):
            allrows.append(re.findall(r'(?<![\w.])(\d{1,3}(?:\.\d+)?%?|-)(?![\w.])', t))
    beg = None
    if allrows and all(len(x) >= 2 for x in allrows) and re.search(r'전\s*기', ' '.join(t for _, t in reg[:6])):
        beg = sum(1 for x in allrows if re.match(r'\d', x[1]))
    foot = ' '.join(t for _, t in reg)
    inc = len(re.findall(r'(종속기업|연결\s*대상|연결\s*범위)[^.]{0,15}(에|으로)\s*(포함|편입|추가|변경)|신규\s*(설립|편입|연결)', foot))
    dec = len(re.findall(r'(종속기업|연결\s*대상|연결\s*범위)[^.]{0,6}에서\s*제외|제외되었습니다', foot))
    return {'end': end_n, 'inc': inc, 'dec': dec, 'beg': beg, 'rows': rows, 'page': reg[0][0] if reg else None, 'text': foot,
            'note': no, 'all': ' '.join(t for _, t in ls)}


def subsidiaries(sec, cons: AuditIndex | None) -> list:
    out = []
    L = _sub_lines(sec, 'I-1')
    if not L:
        return out
    m = next(((pg, _num_list(t)) for pg, t in L if re.match(r'^합\s*계', t) and len(_num_list(t)) >= 4), None)
    if not m:
        return out
    pg, v = m
    b_beg, b_inc, b_dec, b_end = v[:4]
    if cons is None:
        if b_end:
            out.append(_row('I-1', '연결', '연결대상 종속회사 수', '기말', None, b_end,
                            '확인필요(연결감사보고서가 없음 - 종속회사가 있으면 연결감사보고서와 대사)', b_page=pg, unit='사'))
        return out
    a = _audit_subs(cons)
    if not a or not a['end']:
        out.append(_row('I-1', '연결', '연결대상 종속회사 수', '기말', None, b_end,
                        '확인필요(감사보고서 주석 1에서 종속기업 표를 읽지 못함)', b_page=pg, unit='사'))
        return out
    t = f"주석 {a['note']} 종속기업 표(당기말 지분율 행 수)"
    out.append(_row('I-1', '연결', t, '연결대상회사 수 - 기말', a['end'], b_end,
                    '일치' if a['end'] == b_end else '불일치', a['page'], pg, '사'))
    if b_beg + b_inc - b_dec != b_end:
        out.append(_row('I-1', '연결', '연결대상 종속회사 현황(요약) 자체 합', '기초+증가-감소=기말', b_beg + b_inc - b_dec, b_end,
                        '불일치(사업보고서 요약표의 기초+증가-감소가 기말과 다름)', None, pg, '사'))
    # 변동 회사 이름
    ch = [x for x in L if re.search(r'설립|지분\s*취득|취득|매각|청산|합병|처분|지배력', x[1])]
    st = next((i for i, (_, t) in enumerate(L) if '변동' in t and '연결' in t), None)
    if st is not None:
        nxt = next((i for i in range(st + 1, len(L)) if re.match(r'^\d+\.\s', L[i][1])), len(L))
        allk = _norm_name(a['all'])
        for pg2, t in L[st + 1:nxt]:
            mm = re.match(r'^(?:신규|연결|제외|신규\s*연결|연결\s*제외)?\s*(.+?)\s+(설립|지분\s*취득|신규\s*취득|취득|매각|청산|합병|처분|지배력\s*상실|지배력\s*획득)\b', t)
            if not mm:
                continue
            nm = re.sub(r'^(신규|연결|제외)\s*', '', mm.group(1)).strip()
            nm = re.sub(r'\s*(신규\s*법인|신규\s*설립|신설\s*법인)$', '', nm)
            if len(_norm_name(nm)) < 3 or re.match(r'^[-\d(]', nm) or DATE.search(nm) or re.search(r'\d{4}\s*년', nm):
                continue
            ok = _name_hit(_norm_name(nm), allk)
            out.append(_row('I-1', '연결', f"연결대상회사 변동 ↔ 주석 {a['note']}", f'{nm} ({mm.group(2)})',
                            '주석에 있음' if ok else None, mm.group(2),
                            '일치' if ok else '확인필요(감사보고서 주석 1에서 회사 이름을 찾지 못함)', a['page'], pg2))
    _ = ch
    return out


def _num_list(t):
    out = []
    for x in t.split():
        v = _num(x)
        if v is not None and not x.endswith('%'):
            out.append(v)
    return out


def _dates(t):
    return {f'{int(a)}-{int(b):02d}-{int(c):02d}' for a, b, c in DATE.findall(t or '')}


def _ym_dates(t):
    """문장 안 날짜 → {'YYYY-MM-DD' 또는 'YYYY-MM'}"""
    out = set(_dates(t))
    for y, m in re.findall(r'((?:19|20)\d{2})\s*년\s*(\d{1,2})\s*월(?!\s*\d{1,2}\s*일)', t or ''):
        out.add(f'{int(y)}-{int(m):02d}')
    return out


def founding_listing(sec, idx: AuditIndex) -> list:
    """I-1 설립일자·상장일 ↔ 감사보고서 주석 1 (문장 단위: '설립'·'상장' 문구가 있는 문장의 날짜끼리)."""
    out = []
    L = _sub_lines(sec, 'I-1')
    if not L or idx is None or not idx.rep.note_index:
        return out
    n1 = idx.rep.note_index[0]['no']
    a_ls = idx.rep.note_text.get(n1, [])
    atxt = ' '.join(t for _, t in a_ls)
    a_sent = re.split(r'(?<=[다\.])\s+(?=\S)', atxt)
    btxt = ' '.join(t for _, t in L)
    b_sent = re.split(r'(?<=[다\.])\s+(?=\S)', btxt)
    apg = idx.rep.pg(a_ls[0][0]) if a_ls else None
    for kw, item in (('설립', '설립일자'), ('상장', '상장(등록·지정)일자')):
        bd = set()
        for x in b_sent:
            if kw in x:
                # 한 문장에 설립·상장이 함께 있으면 키워드 바로 앞의 날짜
                for m in re.finditer(kw, x):
                    pre = x[max(0, m.start() - 40):m.start()]
                    ds = _ym_dates(pre)
                    if ds:
                        last = max(ds, key=lambda d: pre.rfind(d[:4]))
                        bd.add(last)
        if not bd:
            continue
        ad = set()
        for x in a_sent:
            if kw in x:
                ad |= _ym_dates(x)
        d = sorted(bd)[0]
        if not ad:
            continue
        ok = d in ad or (len(d) == 7 and any(x[:7] == d for x in ad)) or (len(d) == 10 and d[:7] in ad)
        out.append(_row('I-1', '연결', f'주석 {n1} 일반사항', item, ', '.join(sorted(ad)), d,
                        ('일치' if d in ad else '일치(한쪽은 연·월까지만 기재)') if ok else
                        f'확인필요(감사보고서 주석 1의 {kw} 시기와 다름 - 분할·재상장·이전상장 등 기준 확인)', apg, L[0][0]))
    return out


def shares(sec, idx: AuditIndex, side) -> list:
    """I-4 발행주식의 총수·자기주식수, VI-3 의결권 현황, III-6 주당액면가액 ↔ 감사보고서 자본(금)·주석 1·자기주식."""
    out = []
    notes = notes_for(idx.rep, ['자본', '자기주식', '개요'])
    atext = idx.text(notes)
    nums = {}
    for pg, t in atext:
        for x in re.findall(r'[\d,]{3,}', t):
            v = _num(x)
            if v:
                nums.setdefault(v, pg)

    atxt_all = ' '.join(t for _, t in atext)
    treasury_cnt = bool(re.search(r'자기주식[^.]{0,40}?[\d,]{2,}\s*주|자기주식\s*\(?주\)?|주식수[^.]{0,20}자기주식', atxt_all))

    def chk(sec_key, table, item, v, pg, parts=()):
        """v: 합계, parts: 종류별(보통주·우선주) - 합계가 없으면 종류별로 모두 있는지."""
        if not v:
            return
        hit = nums.get(v)
        res = '일치' if hit else None
        parts = [x for x in parts if x]
        if not hit and len(parts) >= 2 and all(nums.get(x) for x in parts):
            hit, res = nums.get(parts[0]), '일치(보통주·우선주 종류별 주식수가 각각 있음)'
        if not hit:
            if '자기주식' in item and not treasury_cnt:
                res = '참고(감사보고서에 자기주식 주식수 기재가 없음 - 금액만 공시)'
            elif '발행할' in item:
                res = '참고(감사보고서에서 같은 수권주식수를 찾지 못함 - 정관 기준·종류별 표시 확인)'
            else:
                res = '확인필요(감사보고서 자본·자본금·주석 1에서 같은 주식수를 찾지 못함)'
        out.append(_row(sec_key, side, table, item, v if hit else None, v, res, hit, pg, '주'))

    L = _sub_lines(sec, 'I-4')
    for pg, t in L:
        v = _num_list(t)
        if not v:
            continue
        tot = v[2] if len(v) >= 3 else v[0]
        parts = v[:2] if len(v) >= 3 else ()
        if re.search(r'발행주식의\s*총수', t):
            chk('I-4', '주식의 총수 현황', 'Ⅳ. 발행주식의 총수(합계)', tot, pg, parts)
        elif re.search(r'^Ⅴ\.\s*자기주식수|^V\.\s*자기주식수', t):
            chk('I-4', '주식의 총수 현황', 'Ⅴ. 자기주식수(합계)', tot, pg, parts)
        elif re.search(r'발행할\s*주식의\s*총수', t):
            chk('I-4', '주식의 총수 현황', 'Ⅰ. 발행할 주식의 총수(수권주식수, 합계)', tot, pg, parts)
    L = _sub_lines(sec, 'VI-3')
    st = next((i for i, (_, t) in enumerate(L) if '의결권' in t and '현황' in t), None)
    if st is not None:
        seg = L[st:st + 30]
        for j, (pg, t) in enumerate(seg):
            near = ' '.join(x for _, x in seg[max(0, j - 1):j + 2])
            if t.startswith('보통주') and re.search(r'발행주식\s*총수', near):
                v = _num_list(t)
                if v:
                    chk('VI-3', '의결권 현황', '발행주식총수(A) 보통주', v[0], pg)
            if t.startswith('보통주') and re.search(r'의결권\s*없는\s*주식', near):
                v = _num_list(t)
                if v and v[0]:
                    chk('VI-3', '의결권 현황', '의결권없는 주식수(B) 보통주 (자기주식 등)', v[0], pg)
    # 주당액면가액 - 감사보고서 주석 전체에서 '액면·1주당 금액·1주의 금액' 줄과 다음 두 줄
    L = _sub_lines(sec, 'III-6')
    for pg, t in L:
        if re.search(r'주당\s*액면\s*가액', t):
            v = _num_list(t)
            if v and v[0]:
                fv = v[0]
                rx = re.compile(rf'(?<![\d,.]){int(fv):,}(?![\d,])\s*원?')
                allx = [(idx.rep.pg(p_), x) for no in sorted(idx.rep.note_text) for p_, x in idx.rep.note_text[no]]
                hit, seen_kw = None, False
                for i, (p_, x) in enumerate(allx):
                    if re.search(r'액면\s*(금액|가액|가)|주당\s*(금액|가액)|1주의\s*금액', x) and \
                            not re.search(r'사채|이자율|채권|상각', x):
                        seen_kw = True
                        if any(rx.search(y) for _, y in allx[i:i + 3]):
                            hit = p_
                            break
                out.append(_row('III-6', side, '주요배당지표 ↔ 자본(금) 주석', '주당액면가액(원)', fv if hit else None, fv,
                                '일치' if hit else ('확인필요(감사보고서 액면금액 문구의 금액이 다름)' if seen_kw else
                                                   '참고(감사보고서 주석에 1주당 액면금액 기재가 없음)'), hit, pg, '원'))
            break
    return out


def largest_holder(sec, idx: AuditIndex, side) -> list:
    """VII 최대주주 및 특수관계인 주식소유 현황 ↔ 감사보고서 주석 1 주주현황 표(이름으로 시작하는 행) 또는 최대주주 지분율 문구."""
    out = []
    L = _sub_lines(sec, 'VII')
    if not L or not idx.rep.note_index:
        return out
    n1 = idx.rep.note_index[0]['no']
    al = [(idx.rep.pg(pg), t) for pg, t in idx.rep.note_text.get(n1, [])]
    got = False
    total_pct, tpg = None, None
    for pg, t in L[:80]:
        mt = re.match(r'^(?:합\s*계|계)\s+(보통주|우선주)\s+(.*)$', t)
        if mt and mt.group(1) == '보통주' and total_pct is None:
            v = _num_list(mt.group(2))
            if len(v) >= 4:
                total_pct, tpg = v[3], pg
        m = re.match(r'^(\S+(?:\s\S+)?)\s+(최대주주|특수관계인|본인|임원|계열회사|친인척)\s+(보통주|우선주)\s+(.*)$', t)
        if not m:
            continue
        nm = m.group(1)
        v = _num_list(m.group(4))
        if len(v) < 3:
            continue
        end_sh = v[2]
        nk = _norm_name(nm)
        cand = [(p, x) for p, x in al if len(nk) >= 2 and _num_list(x) and
                _norm_name(re.split(r'\s[\d,.()%-]+(?:\s|$)', x, maxsplit=1)[0]) == nk]
        if not cand:
            continue
        got = True
        an = [a for _, x in cand for a in _num_list(x) if a]
        ok = end_sh in an
        out.append(_row('VII', side, f'주석 {n1} 주주현황', f'{nm} 기말 주식수', end_sh if ok else (an[0] if an else None), end_sh,
                        '일치' if ok else '불일치', cand[0][0], pg, '주'))
    if not got and total_pct is not None:
        txt = ' '.join(t for _, t in al)
        mm = re.search(r'최대주주[^.]{0,80}?(\d{1,2}\.\d{1,2})\s*%', txt)
        if mm:
            ap = float(mm.group(1))
            ok = abs(ap - total_pct) < 0.015
            out.append(_row('VII', side, f'주석 {n1} 최대주주 지분율 문구', '최대주주 및 특수관계인 기말 지분율 합계', ap, total_pct,
                            '일치' if ok else '확인필요(주석 1 문구의 지분율과 다름 - 특수관계인 포함 범위·기준일 확인)',
                            al[0][0] if al else None, tpg, '%'))
    return out


def sales_basis(sec) -> str:
    t = ' '.join(x for _, x in _sub_lines(sec, 'II-4'))
    if re.search(r'내부\s*거래\s*(차감|제거|상계)\s*전|연결\s*조정\s*전|내부거래\s*포함', t):
        return '내부거래 차감전 기준'
    if re.search(r'내부\s*거래\s*(차감|제거|상계)\s*후|연결\s*조정\s*후|내부거래\s*(차감|제거)된|연결\s*기준', t):
        return '내부거래 차감후 기준'
    return '내부거래 차감 여부 표시 없음'


FX_USED: set = set()


def fx_sensitivity(sec, idx: AuditIndex, side) -> list:
    """II-5 환율 변동 민감도: 통화별 당기 손익 영향 자동 합산 → 감사보고서 위험관리 주석 합계(또는 같은 금액) 대사."""
    out = []
    L = _sub_lines(sec, 'II-5')
    st = next((i for i, (_, t) in enumerate(L) if re.search(r'민감|환율이\s*\d+\s*%', t)), None)
    if st is None:
        return out
    cur, seen, pg0 = [], set(), None
    used = []
    for pg, t in L[st:st + 30]:
        m = re.match(r'^([A-Z]{3})\b\s+(.*)$', t)
        if not m:
            if cur and re.match(r'^(합\s*계|계)\b', t):
                break
            continue
        c = m.group(1)
        if c in seen:
            break
        v = _num_list(m.group(2))
        if not v:
            continue
        seen.add(c)
        cur.append((c, v[0], pg))
        used.append((pg, t))
        pg0 = pg0 or pg
    if len(cur) < 2:
        return out
    # 하락 시 효과(부호만 반대) 줄도 민감도 표 - 공통 대사에서 뺌
    for pg, t in L[st:st + 30]:
        m = re.match(r'^([A-Z]{3})\b\s+(.*)$', t)
        if m and m.group(1) in seen and (pg, t) not in used:
            v = _num_list(m.group(2))
            if v and any(abs(v[0] + x) < 0.5 for c, x, _ in cur if c == m.group(1)):
                used.append((pg, t))
    FX_USED.update(used)
    tot = sum(v for _, v, _ in cur)
    notes = notes_for(idx.rep, ['위험', '금융상품'])
    pool = idx.pool(notes)
    hit = next((a for a in pool for av in a['vals'] if abs(abs(av) - abs(tot)) <= 1), None)
    if not hit:
        # 감사보고서가 통화별로만 공시한 경우 - 통화별로 같은 금액이 모두 있으면 일치
        per = {c: next((a for a in pool for av in a['vals'] if abs(v) >= 1 and abs(abs(av) - abs(v)) <= 1), None)
               for c, v, _ in cur}
        if all(per.values()):
            for c, v, pg in cur:
                out.append(_row('II-5', side, '환율 변동 민감도(통화별)', f'{c} 손익 영향', v, v,
                                f"일치({_where(per[c])} 통화별 민감도)", per[c]['page'], pg))
            return out
    out.append(_row('II-5', side, f"환율 변동 민감도 ({'+'.join(c for c, _, _ in cur)}) 자동 합산", '당기 손익 영향 합계',
                    tot if hit else None, tot,
                    (f"일치({_where(hit)} 합계 '{hit['label'][:12]}')" if hit else
                     '확인필요(감사보고서 위험관리 주석에 합계가 없음 - 통화별 행 대사 결과 확인)'),
                    hit['page'] if hit else None, pg0))
    for c, v, pg in cur:
        out.append(_row('II-5', side, '환율 변동 민감도(통화별)', f'{c} 손익 영향', None, v,
                        '참고(감사보고서는 통화별 민감도 대신 합계만 공시 - 위 합계 대사로 확인)' if hit else
                        '참고(통화별 민감도 - 감사보고서 위험관리 주석과 직접 대조)', None, pg))
    return out


def inventory_count_date(sec, idx: AuditIndex, side) -> list:
    out = []
    L = _sub_lines(sec, 'III-8')
    m = next(((pg, t) for pg, t in L if re.search(r'실사\s*일자', t) and DATE.search(t)), None)
    if not m:
        return out
    bd = sorted(_dates(m[1]))
    rep = idx.rep
    al = [(rep.pg(p['page']), l['text']) for p in rep.pages for l in p['lines']]
    k0 = next((i for i in range(len(al) - 1, -1, -1) if '외부감사' in al[i][1] and '실시내용' in al[i][1]), None)
    if k0 is None:
        out.append(_row('III-8', side, '재고자산 실사일자 ↔ 외부감사 실시내용', '재고실사일자', None, bd[0],
                        '참고(감사보고서에 외부감사 실시내용이 없음)', b_page=m[0]))
        return out
    seg = al[k0:]
    ad = set()
    for j, (pg, t) in enumerate(seg):
        if re.search(r'재고자산\s*실사', t):
            # 표에서 '실사(입회)시기' 줄은 항목 이름 줄 바로 위(세로 가운데 정렬) 또는 같은 줄·아래 줄에 있음
            for x in seg[max(0, j - 1):j + 3]:
                if re.search(r'시기|일자', x[1]) or x is seg[j]:
                    ad |= _dates(x[1])
                if x is not seg[j] and re.search(r'금융자산\s*실사', x[1]):
                    break
    hit = [d for d in bd if d in ad]
    out.append(_row('III-8', side, '재고자산 실사일자 ↔ 외부감사 실시내용(재고자산 실사·입회)', '재고실사일자',
                    ', '.join(sorted(ad)) if ad else None, ', '.join(bd),
                    '일치' if hit else ('확인필요(실사일과 감사인 입회일이 다름 - 기말 전후 실사·조정 여부 확인)' if ad else
                                       '확인필요(외부감사 실시내용에서 재고실사 일자를 찾지 못함)'),
                    seg[0][0], m[0]))
    return out


def subsidiaries_text_count(sec, cons: AuditIndex | None) -> list:
    out = []
    if cons is None:
        return out
    a = _audit_subs(cons)
    if not a or not a['end']:
        return out
    for key in ('IV-2', 'II-1'):
        t = ' '.join(x for _, x in _sub_lines(sec, key))
        m = re.search(r'국내\s*(\d+)\s*개[^.]{0,20}?해외\s*(\d+)\s*개', t)
        n = int(m.group(1)) + int(m.group(2)) if m else None
        if n is None:
            m = re.search(r'(\d+)\s*개(?:의)?\s*(?:종속\s*(?:회사|기업)|연결\s*대상)', t) or \
                re.search(r'종속\s*(?:회사|기업)\s*(\d+)\s*개', t)
            n = int(m.group(1)) if m else None
        if n is None:
            continue
        pg = next((p for p, x in _sub_lines(sec, key) if re.search(r'\d+\s*개', x)), None)
        out.append(_row(key, '연결', f"본문 종속회사 수 ↔ 주석 {a['note']} 종속기업 표", '종속회사 수(본문 문구)', a['end'], n,
                        '일치' if n == a['end'] else '확인필요(본문 문구의 회사 수와 감사보고서 종속기업 수가 다름)', a['page'], pg, '사'))
    return out


def icfr_report(sec, reps, side) -> list:
    """V-2 경영진의 내부회계관리제도 운영실태 보고서(보고일자·결론) ↔ 감사보고서에 첨부된 운영실태보고서·감사인 의견."""
    out = []
    L = _sub_lines(sec, 'V-2')
    st = next((i for i, (_, t) in enumerate(L) if re.search(r'경영진의\s*내부\s*회계|운영실태\s*보고', t)), None)
    if st is None:
        return out
    row = next(((pg, t) for pg, t in L[st:st + 15] if DATE.search(t)), None)
    if not row:
        return out
    bd = sorted(_dates(row[1]))[0]
    b_eff = '비효과적' if re.search(r'비효과|중요한\s*취약점이\s*(있습|있으|발견|존재합)', row[1]) else \
        ('효과적' if re.search(r'효과적', row[1]) else None)
    for idx in reps:
        if idx is None:
            continue
        rep = idx.rep
        al = [(rep.pg(p['page']), l['text']) for p in rep.pages for l in p['lines']]
        h = next((i for i, (_, t) in enumerate(al) if i > len(al) * 0.5 and
                  re.search(r'독립된\s*감사인의\s*내부\s*회계', t)), None)
        if h is None:
            continue
        tail = al[h:]
        e = next((i for i, (_, t) in enumerate(tail) if re.search(r'외부감사\s*실시\s*내용', t)), len(tail))
        tail = tail[:e] or al[h:h + 1]
        # 경영진 보고서 본문(글자로 된 경우): 대표이사·내부회계관리자 서명 줄 주변의 날짜
        sig = [i for i, (_, t) in enumerate(tail) if re.match(r'^\s*(대\s*표\s*이\s*사|내\s*부\s*회\s*계\s*관\s*리\s*자)\s', t)]
        # 감사인 보고서 끝의 회계법인 '대표이사' 서명과 구분: 대표이사·내부회계관리자 서명이 함께 있어야 경영진 보고서
        ceo = [i for i in sig if re.match(r'^\s*대\s*표', tail[i][1])]
        mgr = [i for i in sig if not re.match(r'^\s*대\s*표', tail[i][1])]
        sig = [i for i in ceo if any(abs(i - j) <= 10 for j in mgr)] + [j for j in mgr if any(abs(i - j) <= 10 for i in ceo)]
        ad = set()
        for i in sig:
            for _, t in tail[max(0, i - 6):i + 2]:
                ad |= _dates(t)
        if ad:
            out.append(_row('V-2', side, '경영진의 운영실태 보고서 ↔ 감사보고서 첨부 운영실태보고서', '보고일자',
                            ', '.join(sorted(ad)), bd, '일치' if bd in ad else '불일치', tail[sig[0]][0], row[0]))
        else:
            out.append(_row('V-2', side, '경영진의 운영실태 보고서 ↔ 감사보고서 첨부 운영실태보고서', '보고일자', None, bd,
                            '참고(첨부된 운영실태보고서가 이미지라 글자를 읽을 수 없음 - 원본에서 보고일자·결론 대조)',
                            tail[0][0], row[0]))
        if b_eff:
            txt = ' '.join(t for _, t in tail[:40])
            a_eff = None
            if re.search(r'효과적으로\s*(설계|운영|유지)|중요성의\s*관점에서[^.]{0,60}(작성|설계|운영)', txt):
                a_eff = '효과적'
            if re.search(r'중요한\s*취약점이\s*(있습니다|있으며|존재합니다|존재하며|발견되었)|부적정\s*의견|의견\s*거절|효과적으로\s*(설계|운영)되고\s*있지\s*않', txt):
                a_eff = '비효과적'
            out.append(_row('V-2', side, '경영진 평가 결론 ↔ 감사인 내부회계관리제도 감사(검토) 의견', '평가 결론', a_eff, b_eff,
                            '일치' if a_eff == b_eff else ('확인필요(감사인 의견 문구를 찾지 못함)' if a_eff is None else '불일치'),
                            tail[0][0], row[0]))
        break
    else:
        out.append(_row('V-2', side, '경영진의 운영실태 보고서 ↔ 감사보고서 첨부', '보고일자', None, bd,
                        '참고(감사보고서에 내부회계관리제도 감사(검토)보고서가 첨부되지 않음)', b_page=row[0]))
    return out


def detail_subsidiaries(sec, cons: AuditIndex | None) -> list:
    """XII-1 연결대상 종속회사 현황(상세): 회사별 최근사업연도말 자산총액 ↔ 연결감사보고서 주석 1(종속기업 요약 재무정보)."""
    out = []
    L = _sub_lines(sec, 'XII-1')
    if not L or cons is None:
        return out
    n1 = cons.rep.note_index[0]['no'] if cons.rep.note_index else None
    al = [(cons.rep.pg(pg), t) for pg, t in cons.rep.note_text.get(n1, [])] if n1 else []
    scale = 1e6
    for pg, t in L:
        m = re.search(r'단위\s*[:：]\s*(백만원|천원|원)', t)
        if m:
            scale = SCALE[m.group(1)]
    cnt = 0
    for i, (pg, t) in enumerate(L):
        dm = DATE.search(t)
        if not dm or re.match(r'^\(?\*?주?\d\)|^※', t):
            continue
        name = t[:dm.start()].strip()
        if not name and i:
            name = L[i - 1][1]
        if len(_norm_name(name)) < 3:
            name = (L[i - 1][1] + ' ' + name).strip() if i else name
        toks = t[dm.end():].split()
        while toks and toks[-1] in ('X', 'O', 'x', 'o', '-'):
            toks.pop()
        amt = _num(toks[-1]) if toks and re.fullmatch(r'[\d,]+', toks[-1]) else None
        cnt += 1
        nk = _norm_name(name)
        cand = [(p, x) for p, x in al if _name_hit(nk, _norm_name(x))]
        if not cand:
            # 이름 뒤에 주소 등이 붙었거나 줄바꿈된 경우: 앞 단어 1~2개로 다시
            for k in (2, 1):
                nk2 = _norm_name(' '.join(name.split()[:k]))
                if len(nk2) >= 4:
                    cand = [(p, x) for p, x in al if nk2 in _norm_name(x)]
                    if cand:
                        name = ' '.join(name.split()[:k])
                        break
            if not cand and len(nk) >= 6:
                cand = [(p, x) for p, x in al if nk[:6] in _norm_name(x)]
        if not cand:
            out.append(_row('XII-1', '연결', f'주석 {n1} 종속기업', f'{name[:40]} (회사 존재)', None, '사업보고서에 있음',
                            '확인필요(연결감사보고서 주석 1에서 회사를 찾지 못함 - 이름 표기 확인)', b_page=pg))
            continue
        if amt is None:
            continue
        an = []
        for p, x in cand:
            k = next((j for j, (pp, xx) in enumerate(al) if xx == x), None)
            span = al[k:k + 2] if k is not None else [(p, x)]
            for _, xx in span:
                an += [v for v in _num_list(xx) if v]
        ok = next((v for v in an for sc in (1e3, 1, 1e6) if _round_eq(amt, scale, v, sc)), None)
        out.append(_row('XII-1', '연결', f'주석 {n1} 종속기업 요약 재무정보(자산총액)', f'{name[:40]} 최근사업연도말 자산총액',
                        ok, amt, '일치' if ok is not None else '확인필요(감사보고서 종속기업 요약 재무정보와 자산총액이 다름 - 기준일·단위 확인)',
                        cand[0][0], pg, '백만원' if scale == 1e6 else ''))
    return out


def _parse_xii3(L):
    """XII-3 타법인출자 현황(상세) → [{'name','vals'(뒤에서 12칸),'page'}], 합계 행."""
    rows, total = [], None
    for i, (pg, t) in enumerate(L):
        toks = t.split()
        vals = []
        while toks and (_num(toks[-1]) is not None) and not re.fullmatch(r'(19|20)\d{2}', toks[-1]):
            vals.insert(0, _num(toks.pop()))
        if len(vals) < 9:
            continue
        head = ' '.join(toks)
        purpose = (re.search(r'경영\s*참여|일반\s*투자|단순\s*투자', head) or [None])[0]
        if re.match(r'^합\s*계', head):
            total = (vals, pg)
            continue
        dm = DATE.search(head)
        name = head[:dm.start()].strip() if dm else head
        name = re.sub(r'\s*(경영\s*참여|일반\s*투자|단순\s*투자).*$', '', name).strip()
        name = re.sub(r'\s*\b(상장|비상장|-)$', '', name).strip()
        name = re.sub(r'^(상장|비상장)$', '', name)
        if len(_norm_name(name)) < 2 and i:
            name = (L[i - 1][1] + ' ' + name).strip()
        if re.search(r'가액|수량|손익|법인명|출자\s*목적', name) or len(_norm_name(name)) < 2:
            continue
        rows.append({'name': name, 'vals': vals, 'page': pg, 'purpose': re.sub(r'\s', '', purpose) if purpose else ''})
    return rows, total


def other_corp_detail(sec, sep: AuditIndex | None, cons: AuditIndex | None) -> list:
    """XII-3 타법인출자 현황(상세) ↔ 별도감사보고서 종속·관계·공동기업 투자주식 주석(+ 연결 주석 1 요약재무)."""
    out = []
    L = _sub_lines(sec, 'XII-3')
    if not L or sep is None:
        return out
    rows, total = _parse_xii3(L)
    notes = notes_for(sep.rep, ['투자주식'])
    if not notes:
        return out
    # 투자주식 주석 줄 (전기 구간 제외)
    al, skip = [], False
    for p, t in sep.text(notes):
        if re.match(r'^[(<\[]\s*전\s*기', t):
            skip = True
        elif re.match(r'^[(<\[]\s*당\s*기|^\(\d+\)', t):
            skip = False
        if not skip:
            al.append((p, t))
    extra = []
    if cons is not None and cons.rep.note_index:
        n1 = cons.rep.note_index[0]['no']
        extra = [(cons.rep.pg(pg), t) for pg, t in cons.rep.note_text.get(n1, [])]
    cols = ['최초취득금액', '기초 수량', '기초 지분율', '기초 장부가액', '취득(처분) 수량', '취득(처분) 금액', '평가손익',
            '기말 수량', '기말 지분율', '기말 장부가액', '최근사업연도 총자산', '최근사업연도 당기순손익']
    # 오른쪽부터: 순손익 -1, 총자산 -2, 기말 장부 -3, 기말 지분율 -4, 기말 수량 -5, 평가 -6, 취득 금액 -7, 취득 수량 -8,
    # 기초 장부 -9, 기초 지분율 -10, 기초 수량 -11, 최초취득금액 -12 (빈 칸을 '-' 없이 비운 경우가 있어 오른쪽 기준)
    use = {'기초 장부가액': -9, '취득(처분) 금액': -7, '평가손익': -6, '기말 지분율': -4, '기말 장부가액': -3,
           '최근사업연도 총자산': -2, '최근사업연도 당기순손익': -1, '최초취득금액': -12}
    for r in rows:
        if len(r['vals']) < 9:
            continue
        nk = _norm_name(r['name'])
        lines_ = [(p, t) for p, t in al if _name_hit(nk, _norm_name(t))]
        lines_x = [(p, t) for p, t in extra if _name_hit(nk, _norm_name(t))]
        if not lines_:
            elsewhere = next((no for no, ls in sep.rep.note_text.items() for _, t in ls if _name_hit(nk, _norm_name(t))), None)
            if elsewhere is not None:
                res = f'참고(투자주식 주석이 아닌 주석 {elsewhere}에 기재 - 금융자산 등으로 분류)'
            elif r['purpose'] == '경영참여':
                res = '확인필요(경영참여 목적 출자인데 별도감사보고서에서 회사를 찾지 못함 - 이름 표기 확인)'
            else:
                res = '참고(감사보고서에 회사명이 없음 - 단순·일반투자는 개별 기재되지 않을 수 있음)'
            out.append(_row('XII-3', '별도', '타법인출자 ↔ 별도 감사보고서', f"{r['name'][:30]} (회사 존재)", None, '사업보고서에 있음',
                            res, b_page=r['page']))
            continue
        nums = [v for _, t in lines_ for v in _num_list(t)]
        if not any(nums):
            out.append(_row('XII-3', '별도', '타법인출자 ↔ 별도 투자주식 주석', f"{r['name'][:30]} (금액)", None, '사업보고서에 있음',
                            '확인필요(감사보고서에 회사는 있으나 이름 줄에 금액이 없음 - 넓은 표·줄바꿈, 원문에서 대조)',
                            lines_[0][0], r['page']))
            continue
        pcts = [float(x[:-1]) for _, t in lines_ for x in t.split() if re.fullmatch(r'\d{1,3}(?:\.\d+)?%', x)]
        nums_x = [v for _, t in lines_x for v in _num_list(t)]
        # 관계기업 요약재무정보 등 다른 주석의 같은 회사 줄
        nums_x += [v for no, ls in sep.rep.note_text.items() if no not in notes for _, t in ls
                   if _name_hit(nk, _norm_name(t)) for v in _num_list(t)]
        apg = lines_[0][0]
        for c, j in use.items():
            if -j > len(r['vals']):
                continue
            bv = r['vals'][j]
            if c == '기말 지분율':
                if not pcts:
                    continue
                if not bv and not r['vals'][-3]:
                    continue    # 기말 지분율·장부가액 0 = 당기 중 처분·청산 (감사보고서 지분율은 전기말일 수 있음)
                ok = any(abs(p - bv) < 0.01 for p in pcts)
                rnd = not ok and bv == round(bv) and any(abs(p - bv) <= 0.5 for p in pcts)
                out.append(_row('XII-3', '별도', '타법인출자(상세) ↔ 별도 투자주식 주석', f"{r['name'][:30]} {c}",
                                next((p for p in pcts if abs(p - bv) <= 0.5), pcts[0]), bv,
                                '일치' if ok else ('단수차이(사업보고서 지분율을 정수로 반올림 표시)' if rnd else '불일치'),
                                apg, r['page'], '%'))
                continue
            if not bv:
                if c in ('기말 장부가액',) and any(nums):
                    pass
                else:
                    continue
            pool = nums + (nums_x if c.startswith('최근사업연도') else [])
            ok = next((v for v in pool for sc in (1e3, 1, 1e6) if _round_eq(bv, 1e6, v, sc)), None)
            if ok is None and c != '최초취득금액':
                # 투자주식 주석 밖(기타포괄손익공정가치금융자산 등)에 같은 회사·금액이 있는지
                other = [v for no, ls in sep.rep.note_text.items() if no not in notes for _, t in ls
                         if _name_hit(nk, _norm_name(t)) for v in _num_list(t)]
                ok2 = next((v for v in other for sc in (1e3, 1) if _round_eq(bv, 1e6, v, sc)), None)
                if ok2 is not None:
                    out.append(_row('XII-3', '별도', '타법인출자(상세) ↔ 별도 감사보고서 다른 주석', f"{r['name'][:30]} {c}",
                                    ok2, bv, '일치(투자주식 외 주석 - 금융자산 등으로 분류)', None, r['page'], '백만원'))
                    continue
            if c == '최초취득금액':
                res = '일치' if ok is not None else '참고(감사보고서 취득가액은 누적 취득원가라 최초취득금액과 다를 수 있음)'
            elif c == '기말 장부가액':
                res = '일치' if ok is not None else '불일치'
            elif c == '기초 장부가액':
                res = '일치' if ok is not None else '확인필요(투자주식 주석 기초금액과 다름 - 당기 중 계정 재분류·취득 여부 확인)'
            else:
                res = '일치' if ok is not None else \
                    '참고(감사보고서 같은 회사 줄에서 같은 금액을 찾지 못함 - 손상·지분법·요약재무 표시 방식 차이 가능)'
            out.append(_row('XII-3', '별도', '타법인출자(상세) ↔ 별도 투자주식 주석' + (' · 연결 주석 1 요약재무' if c.startswith('최근') else ''),
                            f"{r['name'][:30]} {c}", ok, bv, res, apg, r['page'], '백만원'))
    if total:
        tv, tpg = total
        tot_nums = [v for _, t in al if re.match(r'^(합\s*계|계)\b', t) for v in _num_list(t)]
        for c, j in (('기초 장부가액', -9), ('취득(처분) 금액', -7), ('평가손익', -6), ('기말 장부가액', -3)):
            if len(tv) < -j or not tv[j]:
                continue
            ok = next((v for v in tot_nums for sc in (1e3, 1, 1e6) if _round_eq(tv[j], 1e6, v, sc)), None)
            only_mgmt = rows and all(r['purpose'] == '경영참여' for r in rows)
            out.append(_row('XII-3', '별도', '타법인출자(상세) 합계 ↔ 별도 투자주식 주석 합계', f'합계 {c}', ok, tv[j],
                            '일치' if ok is not None else
                            ('참고(투자주식 주석은 종속·관계기업별 합계라 직접 비교가 어려움 - 회사별 대사 결과 확인)' if only_mgmt else
                             '참고(단순·일반투자가 포함된 합계라 투자주식 주석 합계와 다를 수 있음 - 회사별 대사 결과 확인)'),
                            None, tpg, '백만원'))
    return out


def _cnt(x):
    return 0 if x in ('-', '－') else int(x.replace(',', ''))


def affiliates_internal(sec) -> list:
    """IX 사업보고서 안 대사: 계열회사 수(요약) ↔ 상세표-2 / 타법인출자 요약 ↔ 상세표-3 합계 / 요약표 자체 합."""
    out = []
    L = _sub_lines(sec, 'IX')
    h = next((i for i, (_, t) in enumerate(L) if re.search(r'상장\s+비상장\s+계', t)), None)
    m = None
    if h is not None:
        for pg, t in L[h + 1:h + 5]:
            mm = re.search(r'(\d+|-)\s+(\d+|-)\s+(\d+|-)\s*$', t)
            if mm:
                m = (pg, [_cnt(x) for x in mm.groups()])
                break
    L2 = _sub_lines(sec, 'XII-2')
    if m and L2:
        pg, v = m
        cnt = {}
        for _, t in L2:
            mm = re.match(r'^(상장|비상장)\s+(\d+|-)(?:\s|$)', t)
            if mm and mm.group(1) not in cnt:
                cnt[mm.group(1)] = _cnt(mm.group(2))
        if cnt:
            for k, j in (('상장', 0), ('비상장', 1)):
                if k in cnt:
                    out.append(_row('IX', '사업보고서 내부', '계열회사 현황(요약) ↔ 상세표-2 회사 수', f'{k} 계열회사 수',
                                    cnt[k], v[j], '일치' if cnt[k] == v[j] else
                                    '확인필요(요약표와 상세표 회사 수가 다름 - 회사 자신 포함 여부 등 확인)', L2[0][0], pg, '사'))
    st = next((i for i, (_, t) in enumerate(L) if '타법인출자' in t), None)
    L3 = _sub_lines(sec, 'XII-3')
    if st is None:
        return out
    tot = next(((pg, _num_list(t)) for pg, t in L[st:] if re.match(r'^계\s', t) and len(_num_list(t)) >= 7), None)
    if not tot:
        return out
    pg, v = tot
    beg, chg, val, end = v[-4:]
    if abs(beg + chg + val - end) > 1.5:
        out.append(_row('IX', '사업보고서 내부', '타법인출자 현황(요약) 계 - 기초+취득(처분)+평가손익=기말', '기말 장부가액',
                        beg + chg + val, end, '불일치(요약표 자체 합이 맞지 않음 - 부호·금액 확인)', pg, pg, '백만원'))
    _, total = _parse_xii3(L3) if L3 else (None, None)
    if not total:
        return out
    tv = total[0]
    exact = len(tv) >= 12
    for c, bi, ti in (('기초 장부가액', -4, -9), ('취득(처분)', -3, -7), ('평가손익', -2, -6), ('기말 장부가액', -1, -3)):
        if len(tv) < -ti:
            continue
        a_, b_ = tv[ti], v[bi]
        sc = next((k for k in (1, 1e3, 1e-3) if abs(a_ / k - b_) < 1.0), None) if (a_ or b_) else 1
        if sc is not None:
            res = '일치' if abs(a_ / sc - b_) < 0.5 or sc != 1 else '단수차이'
        else:
            res = '불일치' if exact else '확인필요(상세표 합계 행에 빈 칸이 있어 열 위치가 불확실 - 원문 확인)'
        out.append(_row('IX', '사업보고서 내부', '타법인출자 현황(요약) ↔ 상세표-3 합계', c, a_, b_, res, total[1], pg, '백만원'))
    return out


def mergers(sec, idx: AuditIndex, side) -> list:
    """I-2 6. 회사가 합병등을 한 경우 ↔ 감사보고서 사업결합·합병·분할·주식교환·처분 주석."""
    out = []
    L = _sub_lines(sec, 'I-2')
    part = bs.sub_split(L, ['회사가 합병등을 한 경우', '회사의 업종 또는 주된 사업'])
    seg = part.get('회사가 합병등을 한 경우') or []
    body = ' '.join(t for _, t in seg[1:])
    if not seg or re.search(r'해당\s*(사항)?\s*없', body) and len(body) < 40:
        return out
    notes = notes_for(idx.rep, ['사업결합'])
    titles = [n['title'] for n in idx.rep.note_index if n['no'] in notes]
    out.append(_row('I-2', side, '회사가 합병등을 한 경우 ↔ 사업결합·합병·분할·처분 주석', '합병 등 기재',
                    ', '.join(titles[:3]) if titles else None, '기재 있음',
                    ('참고(감사보고서 관련 주석: ' + ', '.join(titles[:3]) + ' - 당기 거래 여부와 내용 대조)') if titles else
                    '확인필요(사업보고서에 합병 등 기재가 있으나 감사보고서에 관련 주석이 없음 - 당기 거래인지 확인)',
                    None, seg[0][0]))
    return out


# ------------------------------------------------------------------ 실행
def check(pages, audit: dict) -> list:
    """audit: {'연결': Report|None, '별도': Report|None} (개별이면 '별도'에)."""
    sec = bs.split(pages)
    cons = AuditIndex(audit['연결']) if audit.get('연결') is not None else None
    sep = AuditIndex(audit['별도']) if audit.get('별도') is not None else None
    main = cons or sep
    side = '연결' if cons else '개별'
    out = []
    if main is None:
        return out
    basis = sales_basis(sec)
    FX_USED.clear()
    jobs = [
        lambda: subsidiaries(sec, cons) if cons or bs.text(sec, 'I-1') else [],
        lambda: founding_listing(sec, main),
        lambda: mergers(sec, main, side),
        lambda: shares(sec, main, side),
        lambda: fx_sensitivity(sec, main, side),
        lambda: inventory_count_date(sec, main, side),
        lambda: subsidiaries_text_count(sec, cons),
        lambda: icfr_report(sec, [sep, cons], side),
        lambda: largest_holder(sec, main, side),
        lambda: detail_subsidiaries(sec, cons),
        lambda: other_corp_detail(sec, sep, cons),
        lambda: affiliates_internal(sec),
    ]
    for key, (_, cats, with_fs) in SECTION_MAP.items():
        jobs.append(lambda key=key, cats=cats, with_fs=with_fs: generic(
            key, bs.text(sec, key), main, side, cats, with_fs, basis if key == 'II-4' else '',
            FX_USED if key == 'II-5' else ()))
    for j in jobs:
        try:
            out += j()
        except Exception as e:  # noqa: BLE001 - 한 항목이 실패해도 나머지 진행
            out.append(_row('', side, '', '대사 실패', None, None, f'확인필요(대사 실패: {type(e).__name__}: {e})'))
    order = {k: i for i, k in enumerate(['I-1', 'I-2', 'I-3', 'I-4', 'II-1', 'II-3', 'II-4', 'II-5', 'II-6', 'III-6', 'III-7',
                                         'III-8', 'IV-2', 'IV-3', 'IV-4', 'IV-5', 'V-2', 'VI-3', 'VII', 'VIII-2', 'IX', 'X',
                                         'XI-1', 'XI-2', 'XI-3', 'XI-4', 'XII-1', 'XII-2', 'XII-3'])}
    out.sort(key=lambda r: order.get(r['area'].split()[0] if r['area'] else '', 99))
    return out


def summary(rows, area='사업보고서 항목별 대사(I~XII장)'):
    res = [r['result'] for r in rows]
    return {'area': area, 'total': len(res), 'ok': sum(1 for x in res if x.startswith('일치')),
            'rounding': res.count('단수차이'), 'mismatch': sum(1 for x in res if x.startswith('불일치')),
            'other': sum(1 for x in res if not x.startswith(('일치', '단수', '불일치')))}
