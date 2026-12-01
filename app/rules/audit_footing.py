"""감사보고서 정밀 풋팅(Footing) 엔진.

PDF 단어 좌표(pdfplumber extract_words)로 행/열을 복원한 뒤 아래 검증을 수행한다.
  1) 재무제표 본문 풋팅 - 재무상태표(로마자 소계/총계/자본과부채총계), 포괄손익계산서(이익 체인·
     기타포괄·귀속), 현금흐름표(활동별 소계·증감·기말), 자본변동표(가로 합계/총계, 세로 기초→기말)
  2) 재무제표 간 대사 - 기말/기초 현금, 당기순이익, 자본변동표 기말↔재무상태표 자본항목, 전기말=당기초
  3) 주석 표 풋팅 - 세로 합계(소계·합계 계층, 후보식 중 최소차이 채택), 가로 합계(헤더 합계열),
     기초→기말 롤포워드(세로/가로), 동일 '기말' 행 2회 표시 일관성, 부호표시 추정
  4) 재무제표 ↔ 주석 금액 대사 - 주석번호 컬럼이 가리키는 주석 표에서 단위 환산(원/천원/백만원) 후 탐색
  5) 본문 서술 금액 대사 - 감사보고서 본문·주석1의 'xx백만원/천원' 금액 ↔ 재무제표(파생값 포함)
  6) 특수 검증 - 성격별 비용 합계=매출원가+판관비, 주식수 대사, 자본금/주식수, 자본변동표 기간표기

판정: 일치 / 단수차이(천원표시 |차이|<=max(2,구성항목수)) / 불일치 / 부호표시 확인 / 표기 확인 / 미발견.
원 단위 재무제표 본문은 1원 차이도 불일치로 본다. 휴리스틱이므로 예외 항목은 원문 대조가 필요하다.
"""
import json, math, re, sys

import pdfplumber


NUM_RE = re.compile(r'^\(?-?\d{1,3}(?:,\d{3})*(?:\.\d+)?\)?%?$|^\(?-?\d+(?:\.\d+)?\)?%?$')
DASH = {'-', '–', '—', '−'}


def parse_num(tok):
    """Return float value or None. '-' -> 0.0"""
    t = tok.strip()
    if t in DASH:
        return 0.0
    if not NUM_RE.match(t):
        return None
    if t.endswith('%'):
        return None  # percentages are handled separately (skipped)
    neg = t.startswith('(') and t.endswith(')')
    t = t.strip('()').replace(',', '')
    if t.startswith('-'):
        neg = not neg if neg else True
        t = t[1:]
    try:
        v = float(t)
    except ValueError:
        return None
    return -v if neg else v


def extract(pdf_path):
    pages = []
    with pdfplumber.open(pdf_path) as pdf:
        for pno, page in enumerate(pdf.pages, start=1):
            words = page.extract_words(keep_blank_chars=False, use_text_flow=False,
                                       x_tolerance=1.5, y_tolerance=2)
            words.sort(key=lambda w: (round(w['top']), w['x0']))
            lines = []
            for w in words:
                if lines and abs(lines[-1]['top'] - w['top']) <= 2.5:
                    lines[-1]['words'].append(w)
                else:
                    lines.append({'top': w['top'], 'words': [w]})
            out = []
            for ln in lines:
                ws = sorted(ln['words'], key=lambda w: w['x0'])
                toks = [{'t': w['text'], 'x0': round(w['x0'], 1), 'x1': round(w['x1'], 1)} for w in ws]
                text = ' '.join(t['t'] for t in toks)
                out.append({'top': round(ln['top'], 1), 'text': text, 'toks': toks})
            pages.append({'page': pno, 'lines': out})
    return pages


"""(internal)
- 재무제표 본문 풋팅 (재무상태표/포괄손익계산서/자본변동표/현금흐름표)
- 재무제표 간 대사
- 주석 표 풋팅 (세로합계, 가로합계, 기초→기말 롤포워드)
- 재무제표 ↔ 주석 금액 대사
- 감사보고서/주석 본문 서술 금액 ↔ 재무제표 대사
"""

FOOTER = '전자공시시스템'
SCE_DATE = re.compile(r'(\d{4})(?:\.\s*\d{1,2}\.\s*\d{1,2}|년\s*\d{1,2}월\s*\d{1,2}일)')   # 2024.01.01 / 2024.1.1 / 2024. 4. 1 / 2024년 1월 1일
BS_GROUP_HEADERS = {'유동자산', '비유동자산', '유동부채', '비유동부채'}
ROMAN = re.compile(r'^(I|II|III|IV|V|VI|VII|VIII|IX|X|XI|XII|[\u2160-\u216B])\.\s*')   # ASCII(I, II…)와 유니코드 로마숫자(Ⅰ, Ⅱ…) 모두
NOTE_HEAD = re.compile(r'^(\d{1,2})\.\s*([가-힣A-Za-z(].*)$')
SUB_HEAD = re.compile(r'^\((\d{1,2})\)\s*(.*)$')
PERIOD_LINE = re.compile(r'^[<(\[]\s*(당\s*기\s*말?|전\s*기\s*말?|당\s*기\s*초|전\s*기\s*초)\s*[>)\]]')
SUBSUB_HEAD = re.compile(r'^(?:(\d{1,2})\)|[①-⑳]|[가-하]\.)\s*(.*)$')
MARK = re.compile(r'\(\*\d*\)|\(\*\)|\*\d+')


def norm(s):
    return MARK.sub('', s).replace(' ', '').replace('　', '').strip(':： ')


def is_num_tok(t):
    return parse_num(t) is not None


def is_pct_tok(t):
    return t.endswith('%') and NUM_RE.match(t) is not None


def status(diff, ncomp, exact=False):
    d = abs(diff)
    if d < 1e-6:
        return '일치'
    if exact:
        return '불일치'
    if d <= max(2, ncomp):
        return '단수차이'
    return '불일치'


class Report:
    def __init__(self, source, name=''):
        self.name = name
        if isinstance(source, list):
            self.pages = source
        elif str(source).lower().endswith('.json'):
            self.pages = json.load(open(source, encoding='utf-8'))
        else:
            from .. import doc_sources
            lp = doc_sources.layout_pages(source)   # DART 원문·XBRL → PDF와 같은 좌표 구조로 가상 조판
            self.pages = lp if lp is not None else extract(source)
        self.fs_rows = {}        # stmt -> rows
        self.fs_checks = []
        self.cross_checks = []
        self.note_tables = []
        self.note_checks = []
        self.fs_note_checks = []
        self.text_checks = []
        self.skipped = []
        self.sections = {}

    # ------------------------------------------------------------ layout
    def locate_sections(self):
        fs_start = notes_start = notes_end = None
        for p in self.pages:
            texts = [l['text'] for l in p['lines'][:6]]
            joined = ' '.join(texts).replace(' ', '')
            if fs_start is None and any(re.fullmatch(r'(연결)?재무상태표', x.replace(' ', '')) for x in texts):
                fs_start = p['page']
            if fs_start and notes_start is None and texts and texts[0].strip() == '주석':
                notes_start = p['page']
            if notes_start and notes_end is None and p['page'] > notes_start and (
                    '내부회계관리제도' in joined[:40] or '외부감사실시내용' in joined[:40]):
                notes_end = p['page'] - 1
        if notes_end is None:
            notes_end = len(self.pages)
        self.sections = dict(fs_start=fs_start, notes_start=notes_start, notes_end=notes_end)
        return self.sections

    def lines(self, p_from, p_to):
        for p in self.pages[p_from - 1:p_to]:
            for l in p['lines']:
                if l['text'].startswith(FOOTER):
                    continue
                yield p['page'], l

    # ------------------------------------------------------------ statements
    def parse_statements(self):
        s = self.sections
        cur = None
        rows = {'BS': [], 'IS': [], 'SCE': [], 'CF': []}
        sce_lines = []
        note_x1 = None   # '주석' 머리글 오른쪽 끝 x - 이보다 충분히 오른쪽이면 금액, 근처면 주석번호
        for pg, l in self.lines(s['fs_start'], s['notes_start'] - 1):
            t = l['text'].replace(' ', '')
            if t.endswith('재무상태표'):
                cur = 'BS'; note_x1 = None; continue
            if t.endswith('손익계산서'):
                cur = 'IS'; note_x1 = None; continue
            if t.endswith('자본변동표'):
                cur = 'SCE'; note_x1 = None; continue
            if t.endswith('현금흐름표'):
                cur = 'CF'; note_x1 = None; continue
            if cur is not None and cur != 'SCE' and (t.startswith('과목') or t.startswith('과') ) and \
                    any(tk['t'] == '주석' for tk in l['toks']):
                note_x1 = next(tk['x1'] for tk in l['toks'] if tk['t'] == '주석')
                continue
            if cur is None or t.startswith('"첨부된') or t.startswith('제4') or '(단위' in t:
                continue
            if cur == 'SCE':
                sce_lines.append((pg, l)); continue
            toks = l['toks']
            if note_x1 is not None:
                is_val = lambda tk: tk['x1'] > note_x1 + 45 and is_num_tok(tk['t'])
            else:   # 주석 열이 없는 표(현금흐름표 등): 왼쪽 라벨 영역의 '(1)', '1.' 같은 번호는 금액이 아님
                is_val = lambda tk: tk['x0'] > 150 and is_num_tok(tk['t'])
            vals = [tk for tk in toks if is_val(tk)]
            label_toks = [tk for tk in toks if not is_val(tk)]
            notes = [tk['t'] for tk in label_toks if re.fullmatch(r'[\d,]+', tk['t']) and tk['x0'] > 140]
            label = ' '.join(tk['t'] for tk in label_toks if tk['t'] not in notes).strip()
            if label.replace(' ', '').startswith('과목'):
                continue
            if len(vals) >= 2:
                cy, py = parse_num(vals[-2]['t']), parse_num(vals[-1]['t'])
            elif len(vals) == 1:
                continue
            else:
                cy = py = None
            rows[cur].append(dict(page=pg, label=label, n=norm(label), notes=','.join(notes), cy=cy, py=py))
        # 여러 줄로 나뉜 계정명 합치기 (예: '당기손익 공정가치' / [주석·금액] / '측정 금융자산')
        SECT = {'자산', '부채', '자본'}
        for k, lst in rows.items():
            out = []
            for i, r in enumerate(lst):
                if r.get('_drop'):
                    continue
                if r['cy'] is not None and not r['n']:
                    if out and out[-1]['cy'] is None and out[-1]['n'] not in SECT:
                        prev = out.pop()
                        r['label'] = prev['label']
                    if i + 1 < len(lst) and lst[i + 1]['cy'] is None and lst[i + 1]['n'] not in SECT and \
                            len(lst[i + 1]['n']) <= 12 and not ROMAN.match(lst[i + 1]['label']):
                        r['label'] = (r['label'] + ' ' + lst[i + 1]['label']).strip()
                        lst[i + 1]['_drop'] = True
                    r['n'] = norm(r['label'])
                out.append(r)
            rows[k] = out
        # 현금흐름표는 'VI. 기말의 현금및현금성자산' 행에서 끝난다 - 그 뒤 행(주석 첫 페이지 등이 섞여 들어온 경우)은 버린다
        cf = rows.get('CF', [])
        i_end = next((i for i, r in enumerate(cf) if ROMAN.match(r['label']) and '기말' in r['n'] and '현금' in r['n']), None)
        if i_end is not None:
            rows['CF'] = cf[:i_end + 1]
        self.fs_rows = rows
        self.parse_sce(sce_lines)

    def _add_fs(self, stmt, item, formula, period, reported, calc, page, exact=True, result=None):
        diff = (reported or 0) - (calc or 0)
        self.fs_checks.append(dict(구분=stmt, 항목=item, 기간=period, 검증식=formula, 보고금액=reported,
                                   계산금액=calc, 차이=diff, 결과=result or status(diff, 0, exact), 페이지=page))

    def foot_bs(self):
        rows = self.fs_rows['BS']
        sec = None
        groups = []  # (header_row, [details])
        totals = {}
        sec_groups = {}
        for r in rows:
            n = r['n']
            if r['cy'] is None:
                if n in ('자산', '부채', '자본'):
                    sec = n; sec_groups[sec] = []
                continue
            if '총계' in n:
                totals[n] = r
                continue
            if ROMAN.match(r['label']) or n.endswith('귀속되는자본') or n in BS_GROUP_HEADERS or \
                    (sec == '자본' and n.endswith('소유주지분')):
                g = [r, []]; sec_groups.setdefault(sec, []).append(g)
            elif n == '비지배지분' or not sec_groups.get(sec):
                sec_groups.setdefault(sec, []).append([None, [r]])
            else:
                sec_groups[sec][-1][1].append(r)
        stmt = '재무상태표'
        sec_tot = {}
        for sec, gs in sec_groups.items():
            for hdr, det in gs:
                if hdr is None or not det:
                    continue
                # 'Ⅰ.유동자산 > (1)당좌자산 > 항목' 계층: 소계 행과 항목을 함께 더하면 2배 → 후보식 중 최소차이
                cands = [('', det)]
                det_c = self._collapse_subtotals(det)
                if len(det_c) < len(det):
                    cands.append((', 번호 없는 소계 행의 하위 제외', det_c))
                for pat, nm in ((r'^\(\d+\)', '(1)'), (r'^\d+\.', '1.')):
                    subh = [d for d in det if re.match(pat, d['label'])]
                    if subh and len(subh) < len(det):
                        cands += [(f', {nm} 소계 행만', subh), (f', {nm} 소계 행 제외', [d for d in det if d not in subh])]
                for per in ('cy', 'py'):
                    best = min(cands, key=lambda c: abs((hdr[per] or 0) - sum((d[per] or 0) for d in c[1])))
                    calc = sum((d[per] or 0) for d in best[1])
                    res = None
                    if hdr[per] and abs(hdr[per] + calc) < 0.5 and abs(hdr[per] - calc) >= 0.5 and LOSS_LABEL.search(hdr['n']):
                        res = '일치(부호표시)'   # 결손금을 양수로 표시하고 하위 항목은 음수
                    self._add_fs(stmt, hdr['label'], f"{hdr['n']} = Σ하위 {len(best[1])}개 항목{best[0]}", per, hdr[per], calc,
                                 hdr['page'], result=res)
            # section total
            tot_key = [k for k in totals if sec and k.startswith(sec) and k.endswith('총계') and not re.search(r'과|와|및', k)]
            if tot_key:
                tr = totals[tot_key[0]]
                sec_tot[sec] = tr
                parts = [h if h is not None else None for h, _ in gs]
                for per in ('cy', 'py'):
                    calc = alt = 0
                    for h, det in gs:
                        v = h[per] if h is not None else sum((d[per] or 0) for d in det)
                        calc += v or 0
                        # 양수로 표시된 결손금은 차감 항목으로도 계산해 보고 더 맞는 쪽 채택
                        alt += -(v or 0) if h is not None and (v or 0) > 0 and LOSS_LABEL.search(h['n']) else (v or 0)
                    note = ''
                    if abs((tr[per] or 0) - alt) < abs((tr[per] or 0) - calc):
                        calc, note = alt, ' (양수 표시 결손금은 차감)'
                    self._add_fs(stmt, tr['label'], f"{tr['n']} = Σ{sec} 구분합계{note}", per, tr[per], calc, tr['page'])
        tl = [v for k, v in totals.items() if '자본과부채' in k or '부채와자본' in k or '부채및자본' in k]
        if tl and '부채' in sec_tot and '자본' in sec_tot:
            for per in ('cy', 'py'):
                self._add_fs(stmt, tl[0]['label'], '자본과부채총계 = 부채총계 + 자본총계', per, tl[0][per],
                             sec_tot['부채'][per] + sec_tot['자본'][per], tl[0]['page'])
                if '자산' in sec_tot:
                    self._add_fs(stmt, '자산총계', '자산총계 = 자본과부채총계', per, sec_tot['자산'][per], tl[0][per],
                                 tl[0]['page'])

    def foot_is(self):
        rows = [r for r in self.fs_rows['IS']]
        stmt = '포괄손익계산서'
        def get(key):
            for r in rows:
                if ROMAN.sub('', r['label']).replace(' ', '').startswith(key):
                    return r
            return next((r for r in rows if key in r['n']), None)

        def chk(target, comps, formula):
            t = get(target)
            cs = [(get(k), s) for k, s in comps]
            if t is None or any(c is None for c, _ in cs):
                return
            for per in ('cy', 'py'):
                calc = sum(s * c[per] for c, s in cs)
                self._add_fs(stmt, t['label'], formula, per, t[per], calc, t['page'])

        chk('매출총이익', [('매출액', 1), ('매출원가', -1)], '매출총이익 = 매출액 - 매출원가')
        chk('영업이익', [('매출총이익', 1), ('판매비와관리비', -1)], '영업이익 = 매출총이익 - 판관비')
        if get('매출총이익') is None and get('영업수익') is not None and get('영업비용') is not None:
            chk('영업이익', [('영업수익', 1), ('영업비용', -1)], '영업이익 = 영업수익 - 영업비용')
        # 영업이익 ~ 차감전 사이 항목은 명칭으로 부호 결정
        idx_op = next((i for i, r in enumerate(rows) if '영업이익' in r['n']), None)
        idx_pt = next((i for i, r in enumerate(rows) if '차감전' in r['n']), None)
        if idx_op is not None and idx_pt is not None:
            mids = [r for r in rows[idx_op + 1:idx_pt] if r['cy'] is not None]
            t = rows[idx_pt]
            desc = []
            for per in ('cy', 'py'):
                calc = rows[idx_op][per]
                for r in mids:
                    sgn = -1 if ('비용' in r['n'] or r['n'].endswith('손실')) else 1
                    calc += sgn * r[per]
                    if per == 'cy':
                        desc.append(('-' if sgn < 0 else '+') + r['n'])
                self._add_fs(stmt, t['label'], '차감전순이익 = 영업이익 ' + ' '.join(desc), per, t[per], calc, t['page'])
        chk('당기순이익', [('법인세비용차감전', 1), ('법인세비용(', -1)], '당기순이익 = 차감전순이익 - 법인세비용')
        # 기타포괄손익
        i_oci = next((i for i, r in enumerate(rows) if '기타포괄손익' in r['n'] and ROMAN.match(r['label'])), None)
        i_tci = next((i for i, r in enumerate(rows) if '총포괄손익' in r['n'] and ROMAN.match(r['label'])), None)
        if i_oci is None:   # 로마자 없는 서식
            i_oci = next((i for i, r in enumerate(rows) if ROMAN.sub('', r['n']).startswith('기타포괄손익') and r['cy'] is not None), None)
            i_tci = next((i for i, r in enumerate(rows) if re.sub(r'^(당기)?', '', r['n']).startswith('총포괄손익')
                          and '귀속' not in r['n'] and r['cy'] is not None), None)
        if i_oci is not None and i_tci is not None:
            subs = [r for r in rows[i_oci + 1:i_tci] if r['cy'] is not None]
            if subs:
                for per in ('cy', 'py'):
                    self._add_fs(stmt, rows[i_oci]['label'], f'기타포괄손익 = Σ세부항목 {len(subs)}개', per,
                                 rows[i_oci][per], sum((r[per] or 0) for r in subs), rows[i_oci]['page'])
            ni = get('당기순이익') or get('당기순손실') or get('당기순손익')
            for per in ('cy', 'py') if ni else ():
                self._add_fs(stmt, rows[i_tci]['label'], '총포괄손익 = 당기순이익 + 기타포괄손익', per, rows[i_tci][per],
                             (ni[per] or 0) + (rows[i_oci][per] or 0), rows[i_tci]['page'])
        # 귀속
        for key, base in (('당기순이익(손실)의귀속', '당기순이익'), ('총포괄손익의귀속', '총포괄손익')):
            i = next((i for i, r in enumerate(rows) if key.replace('(손실)', '') in r['n'].replace('(손실)', '')), None)
            if i is None and base == '당기순이익':
                i = next((i for i, r in enumerate(rows) if r['n'] in ('당기손익의귀속', '당기순손익의귀속')), None)
            if i is None:
                continue
            subs = []
            for r in rows[i + 1:]:
                if ROMAN.match(r['label']) or (r['cy'] is None and subs) or '주당' in r['n']:
                    break
                if r['cy'] is not None:
                    subs.append(r)
            b = next((r for r in rows if r['n'].replace(' ', '').endswith(base) or (base in r['n'] and ROMAN.match(r['label']) and '귀속' not in r['n'])), None)
            if subs and b:
                for per in ('cy', 'py'):
                    self._add_fs(stmt, rows[i]['label'], f'{base} = Σ귀속({len(subs)}개)', per, b[per],
                                 sum(r[per] for r in subs), rows[i]['page'])

    @staticmethod
    def _sce_subtotal_rows(seg):
        """자본변동표 구간에서 '바로 위 연속 k(≥2)개 행의 합'과 모든 열이 같은 행(라벨 없는 소계: '총포괄이익(손실)' 등)의 id 집합"""
        sub = set()
        for i, r in enumerate(seg):
            for k in range(2, i + 1):
                grp = [g for g in seg[i - k:i] if id(g) not in sub]
                if len(grp) < 2:
                    continue
                ok = any(v for v in r['vals'] if v) and all(
                    abs((r['vals'][j] or 0) - sum((g['vals'][j] or 0) for g in grp)) < 0.5 for j in range(len(r['vals'])))
                if ok:
                    sub.add(id(r))
                    break
        return sub

    @staticmethod
    def _collapse_subtotals(det):
        """번호 없는 소계 행 처리: 어떤 행이 바로 아래 연속 k(≥2)개 행의 합과 당기·전기 모두 같으면 소계로 보고
        그 아래 k개 행을 뺀 목록을 돌려준다. (예: '영업으로부터 창출된 현금흐름' = 당기순손실 + 조정 + 순운전자본 변동)"""
        out, i = [], 0
        while i < len(det):
            r = det[i]; out.append(r); hit = 0
            for k in range(2, len(det) - i):
                grp = det[i + 1:i + 1 + k]
                if all(r[p] is not None and abs(r[p] - sum((g[p] or 0) for g in grp)) < 0.5 for p in ('cy', 'py')) and \
                        any(r[p] for p in ('cy', 'py')):
                    hit = k
                    break
            i += 1 + hit
        return out

    @staticmethod
    def _cf_level(label):
        if ROMAN.match(label):
            return 0
        if re.match(r'^\d{1,2}\.\s*\S', label):
            return 1
        if re.match(r'^\(\d{1,2}\)\s*\S', label):
            return 2
        return 3

    def foot_cf(self):
        """현금흐름표 계층 풋팅: I.(로마자) > 1. > (1) > 일반 항목. 각 머리행 = 바로 아래 단계 항목 합계.
        '현금유출액' 아래 항목을 양수로 표시하는 서식은 부호 반전 시 일치하면 '일치(유출액 양수표시)'."""
        rows = self.fs_rows['CF']
        stmt = '현금흐름표'
        lv = [self._cf_level(r['label']) for r in rows]
        romans = [(i, r) for i, r in enumerate(rows) if lv[i] == 0]
        acts = {}
        for i, r in enumerate(rows):
            if r['cy'] is None or lv[i] == 3:
                continue
            # IV.증감 / V.기초 / VI.기말 / 환율변동 행은 하위 합계가 아니므로 Σ하위 검증 대상이 아님 (아래 별도 산식으로 검증)
            if lv[i] == 0 and (any(k in r['n'] for k in ('기초', '기말', '환율')) or ('증가' in r['n'] and '현금' in r['n'])):
                continue
            j = i + 1
            while j < len(rows) and lv[j] > lv[i]:
                j += 1
            rng = [(k, rows[k]) for k in range(i + 1, j) if rows[k]['cy'] is not None]
            if not rng:
                continue
            m = min(lv[k] for k, _ in rng)
            det = [d for k, d in rng if lv[k] == m]
            if lv[i] == 0:
                acts[r['n']] = r
            outflow = '유출' in r['n'] or '지출' in r['n']
            det_c = self._collapse_subtotals(det)
            if len(det_c) < len(det) and \
                    abs(abs(r['cy'] or 0) - abs(sum(d['cy'] or 0 for d in det_c))) < abs(abs(r['cy'] or 0) - abs(sum(d['cy'] or 0 for d in det))):
                det = det_c   # 번호 없는 소계 행과 그 하위 행을 함께 더하던 이중계산 방지
            for per in ('cy', 'py'):
                calc = sum(d[per] or 0 for d in det)
                # '현금유출액' 머리행은 음수(괄호), 하위 항목은 양수로 표시하는 서식: 재계산금액에 '-'를 붙여 차이를 계산
                if outflow and r[per] and calc and (r[per] < 0) != (calc < 0):
                    self._add_fs(stmt, r['label'], f"{r['n']} = -(Σ하위 {len(det)}개) (하위 항목을 양수로 표시 → 부호 반전)",
                                 per, r[per], -calc, r['page'])
                    continue
                if abs((r[per] or 0) - calc) > 0.5 and abs((r[per] or 0) + calc) < 0.5 and r[per]:
                    self.fs_checks.append(dict(구분=stmt, 항목=r['label'], 기간=per,
                                               검증식=f"{r['n']} = Σ하위 {len(det)}개 (하위 항목을 양수로 표시 → 부호 반전 후 일치)",
                                               보고금액=r[per], 계산금액=-calc, 차이=0.0, 결과='일치', 페이지=r['page']))
                    continue
                self._add_fs(stmt, r['label'], f"{r['n']} = Σ하위 {len(det)}개", per, r[per], calc, r['page'])
        inc = next((r for _, r in romans if '증가' in r['n'] and '현금' in r['n']), None)
        beg = next((r for _, r in romans if '기초' in r['n']), None)
        fx = next((r for _, r in romans if '환율' in r['n']), None)
        end = next((r for _, r in romans if '기말' in r['n']), None)
        if inc and len(acts) >= 3:
            for per in ('cy', 'py'):
                self._add_fs(stmt, inc['label'], '현금증감 = 영업 + 투자 + 재무', per, inc[per],
                             sum(a[per] or 0 for a in list(acts.values())[:3]), inc['page'])
        if inc and beg and end:
            # 증감 행과 기말 행 사이의 로마자 행(기초 제외) = 환율변동 효과, 연결범위변동 등 조정 항목 모두 합산
            # ('Ⅳ. 환율변동효과 반영전 … 순증가'처럼 '환율'이 든 증감 행을 환율변동으로 오인하지 않도록 위치 기준)
            ii = next(i for i, r in romans if r is inc); ie = next(i for i, r in romans if r is end)
            adj = [r for i, r in romans if ii < i < ie and r is not beg and r['cy'] is not None]
            label = '기말현금 = 증감 + 기초' + ''.join(' + ' + ROMAN.sub('', r['label'])[:20] for r in adj)
            for per in ('cy', 'py'):
                self._add_fs(stmt, end['label'], label, per, end[per],
                             (inc[per] or 0) + (beg[per] or 0) + sum((r[per] or 0) for r in adj), end['page'])

    @staticmethod
    def _sce_unwrap(lines):
        """자본변동표 줄 전처리 (셀 안 줄바꿈 대응).
        1) 잘린 금액 잇기: '42,864,159,50' + 아랫줄 같은 x1 위치 '0' → '42,864,159,500', '(21,335,775,748' + ')' → 괄호 닫기
        2) 금액만 있는 줄(라벨 없음)은 위아래 10pt 안의 라벨 줄에 합침"""
        part = re.compile(r'^\(?-?\d{1,3}(,\d{3})*,\d{1,2}$')
        openp = re.compile(r'^\(\d{1,3}(,\d{3})+$')
        ls = [(pg, dict(l, toks=[dict(t) for t in l['toks']])) for pg, l in lines]
        for i, (pg, l) in enumerate(ls):
            for tk in l['toks']:
                if not (part.match(tk['t']) or openp.match(tk['t'])):
                    continue
                for pg2, l2 in ls[i + 1:i + 3]:
                    if pg2 != pg or l2['top'] - l['top'] > 22:
                        break
                    hit = next((t for t in l2['toks'] if abs(t['x1'] - tk['x1']) < 7 and re.fullmatch(r'\d{1,2}\)?|\)', t['t'])), None)
                    if hit:
                        if part.match(tk['t']):
                            tk['t'] += hit['t'] if not (tk['t'].startswith('(') and not hit['t'].endswith(')')) else hit['t']
                        else:
                            tk['t'] += ')'
                        l2['toks'].remove(hit)
                        break
        ls = [(pg, l) for pg, l in ls if l['toks']]
        isnum = lambda t: parse_num(t) is not None or t in ('-', ')')
        out = []
        for i, (pg, l) in enumerate(ls):
            if all(isnum(t['t']) for t in l['toks']):
                # 라벨 없는 금액 줄 → 가까운 라벨 줄(같은 페이지, 10pt 이내)에 합침
                cands = [(abs(l2['top'] - l['top']), j) for j, (pg2, l2) in enumerate(ls)
                         if j != i and pg2 == pg and abs(l2['top'] - l['top']) <= 10 and not all(isnum(t['t']) for t in l2['toks'])]
                if cands:
                    j = min(cands)[1]
                    ls[j][1]['toks'] = sorted(ls[j][1]['toks'] + l['toks'], key=lambda t: t['x0'])
                    ls[j][1]['text'] = ' '.join(t['t'] for t in ls[j][1]['toks'])
                    l['toks'] = []
        return [(pg, l) for pg, l in ls if l['toks']]

    def parse_sce(self, lines):
        lines = self._sce_unwrap(lines)
        # 열 위치: 기초/기말 행의 숫자 x1 군집
        xs = []
        _boil = re.compile(r'부터|까지|\(당\)|\(전\)')
        _amt = re.compile(r'^\(?-?\d{1,3}(,\d{3})+\)?$|^-$')
        for pg, l in lines:
            # 표 위 '제 11 (당)기 2025년 1월 1일부터…' 기간 줄의 숫자(11)는 열이 아님 - 금액(콤마)·'-'만 사용.
            # 기초·기말 행뿐 아니라 모든 금액 행을 본다(금액이 줄바꿈된 열도 '-' 위치로 잡히도록)
            if not _boil.search(l['text'].replace(' ', '')):
                xs += [tk['x1'] for tk in l['toks'] if _amt.match(tk['t'])]
        cols = []
        for x in sorted(xs):
            if cols and abs(cols[-1][-1] - x) < 12:
                cols[-1].append(x)
            else:
                cols.append([x])
        cols = [sum(c) / len(c) for c in cols if len(c) >= 3]
        # 헤더 단어 → 열 이름
        # 첫 데이터 행: 콤마 금액이 있는 첫 줄 (표 위 '제 11 (당)기 2025년 1월 1일부터…' 기간 줄은 제외)
        boiler = re.compile(r'부터|까지|현재|주식회사|단위|감사받지|재무제표|\(당\)|\(전\)')
        amt = re.compile(r'^\(?-?\d{1,3}(,\d{1,3})+\)?$')   # 줄바꿈으로 잘린 금액('42,864,159,50')도 데이터로 인식
        di = next((i for i, (pg, l) in enumerate(lines)
                   if not boiler.search(l['text'].replace(' ', '')) and
                   (any(amt.match(tk['t']) for tk in l['toks']) or SCE_DATE.search(l['text']))), None)
        hdr_lines = []
        if di is not None:
            dpg = lines[di][0]
            for pg, l in lines[:di]:
                if pg != dpg:
                    continue
                if boiler.search(l['text'].replace(' ', '')) or any(amt.match(tk['t']) for tk in l['toks']) or SCE_DATE.search(l['text']):
                    hdr_lines = []          # 기간·단위·회사명 줄 아래부터 머리글
                    continue
                hdr_lines.append(l)
        names = [''] * len(cols)
        bounds = [(cols[k - 1] + 5 if k else -1e9, cols[k] + 5) for k in range(len(cols))]
        col_of = lambda x: next((k for k, (a, b) in enumerate(bounds) if a < x <= b), None)
        for l in hdr_lines:
            toks = self._merge_tot(l['toks'])
            # 붙어 있는 단어를 구(phrase)로 묶음 - 여러 열에 걸친 구는 묶음 머리글('지배기업의 소유주 지분')이라 열 이름에서 제외
            phrases, cur = [], []
            for tk in toks:
                if cur and tk['x0'] - cur[-1]['x1'] > 3:   # 같은 구 안 단어 간격 ≈2pt, 이웃 열 머리글은 5pt 이상
                    phrases.append(cur); cur = []
                cur.append(tk)
            if cur:
                phrases.append(cur)
            for ph in phrases:
                text = ''.join(t['t'] for t in ph)
                if text in ('과목', '과', '목', '주석', '구분', '구분주석'):
                    continue
                k0, k1 = col_of(ph[0]['x0'] + 8), col_of(ph[-1]['x1'] - 8)
                if k0 is not None and k1 is not None and k1 > k0:
                    continue
                c = (ph[0]['x0'] + ph[-1]['x1']) / 2
                k = col_of(c)
                # 첫 열 머리글은 그 열 왼쪽으로 한 열 폭 안쪽만 (줄바꿈된 회사명 '…종속기/업' 같은 왼쪽 글자 제외)
                w0 = (cols[1] - cols[0]) if len(cols) > 1 else 140
                if k is not None and (k > 0 or c > cols[0] - w0 - 15):
                    names[k] += text
        rows = []
        for pg, l in lines:
            if re.search(r'부터|까지', l['text'].replace(' ', '')):
                continue   # 표 위 기간 줄은 행이 아님
            vals = [None] * len(cols)
            label_toks = []
            for tk in l['toks']:
                v = parse_num(tk['t'])
                if v is not None and cols:
                    j = min(range(len(cols)), key=lambda k: abs(cols[k] - tk['x1']))
                    if abs(cols[j] - tk['x1']) < 15:
                        vals[j] = v; continue
                label_toks.append(tk['t'])
            label = ' '.join(t for t in label_toks if not re.fullmatch(r'\d+', t))
            if all(v is None for v in vals):
                continue
            rows.append(dict(page=pg, label=label, n=norm(label), vals=vals))
        names = [re.sub(r'^(구분)?(자본(?=자본|지배))?(지배기업의?소유주(에게)?(지분)?)?(귀속되는(자본|지분))?', '', n) or n for n in names]
        self.sce = dict(cols=cols, names=names, rows=rows)

    def foot_sce(self):
        stmt = '자본변동표'
        names, rows = self.sce['names'], self.sce['rows']
        tot_idx = [i for i, nm in enumerate(names) if '합계' in nm or '총계' in nm or '소계' in nm]
        # 가로
        for r in rows:
            prev = None
            for t in tot_idx:
                comp = list(range((prev if prev is not None else -1) + 1, t))
                if prev is not None:
                    comp = [prev] + comp
                calc = sum((r['vals'][k] or 0) for k in comp)
                self._add_fs(stmt, r['label'], f"{names[t]} = Σ" + '+'.join(names[k] for k in comp), '가로', r['vals'][t] or 0,
                             calc, r['page'])
                prev = t
        # 세로 (기초 → 기말)
        start = None
        for i, r in enumerate(rows):
            if '초)' in r['label'] or r['n'].endswith('기초'):
                start = i
            elif ('말)' in r['label']) and start is not None:
                seg = rows[start + 1:i]
                is_sub = lambda rr: bool(re.search(r'소계|합계|^계$', rr['n']))
                is_rom = lambda rr: bool(ROMAN.match(rr['label']))
                # 소계·합계 행, 로마자 구분 행(Ⅱ.총포괄손익 등)은 하위 항목과 이중 계산되므로 후보식 중 최소차이 채택
                variants = [('', seg),
                            (', 소계·합계 행 제외', [rr for rr in seg if not is_sub(rr)]),
                            (', 로마자 구분 행 제외', [rr for rr in seg if not is_rom(rr)]),
                            (', 소계·합계·구분 행 제외', [rr for rr in seg if not is_sub(rr) and not is_rom(rr)])]
                _auto = self._sce_subtotal_rows([rr for rr in seg if not is_sub(rr) and not is_rom(rr)])
                if _auto:
                    variants.append((', 소계 성격 행 제외', [rr for rr in seg if not is_sub(rr) and not is_rom(rr) and id(rr) not in _auto]))
                for j, nm in enumerate(names):
                    rep_v = r['vals'][j] or 0
                    best = min(variants, key=lambda v: abs(rep_v - (rows[start]['vals'][j] or 0) - sum((rr['vals'][j] or 0) for rr in v[1])))
                    calc = (rows[start]['vals'][j] or 0) + sum((rr['vals'][j] or 0) for rr in best[1])
                    self._add_fs(stmt, f"{r['label']} - {nm}", f'기말 = 기초 + Σ변동({len(best[1])}개{best[0]})', '세로',
                                 rep_v, calc, r['page'])
                start = None
        self.sce_names = names

    # ------------------------------------------------------------ cross statements
    def _add_x(self, item, a_desc, a, b_desc, b, per=None, soft=None):
        """per: 'cy'/'py' (없으면 항목명 끝의 '(전기)'/'전기'로 판단).
        soft: 차이가 있어도 오류로 단정할 수 없는 대사(배당 미지급분, 표시 범위 차이 등) - 차이 시 '참고(soft)'."""
        diff = (a or 0) - (b or 0)
        res = status(diff, 0, True)
        if res != OK and a and b and abs(a + b) < 0.5 and LOSS_LABEL.search(item + ' ' + a_desc + ' ' + b_desc):
            res = '일치(부호표시)'   # 당기순손실을 한쪽은 양수, 다른 쪽은 음수로 표시
        if soft and res != OK:
            res = f'참고({soft})'
        if per is None:
            per = 'py' if re.search(r'전기\)?\s*$', item) else 'cy'
        self.cross_checks.append(dict(검증항목=item, 기준=a_desc, 기준금액=a, 대사=b_desc, 대사금액=b, 차이=diff,
                                      결과=res, 기간=per))

    def _cross_more(self, ni, ni_sce, names, tot_col, sce_rows, begs, ends):
        """재무제표 간 같은 숫자가 나오는 추가 항목 대사.
        - 포괄손익계산서 당기순이익 ↔ 현금흐름표 (1) 당기순이익
        - (연결) 당기순이익 귀속 지배/비지배 ↔ 자본변동표 당기순이익 행
        - 포괄손익계산서 총포괄손익 ↔ 자본변동표 총포괄손익 행 (있을 때)
        - 현금흐름표 배당금 지급 / 유상증자 ↔ 자본변동표 배당 / 유상증자 (차이 시 '참고')
        - 현금흐름표 조정 항목 ↔ 포괄손익계산서 동일 계정명 (차이 시 '참고')"""
        is_, cf = self.fs_rows['IS'], self.fs_rows['CF']
        pers = (('py', 0, '전기'), ('cy', 1, '당기'))
        key = lambda s: re.sub(r'\(.*?\)|\s', '', ROMAN.sub('', s))
        # 1) 손익계산서 당기순이익 ↔ 현금흐름표 당기순이익
        cf_ni = next((r for r in cf if self._cf_level(r['label']) >= 1 and r['cy'] is not None and
                      re.search(r'당기순(이익|손실|손익)', r['n'])), None)
        if ni and cf_ni:
            for per, _, pl in pers:
                self._add_x(f'당기순이익: 포괄손익계산서 ↔ 현금흐름표 ({pl})', f"포괄손익계산서 {ni['label']}", ni[per],
                            f"현금흐름표 {cf_ni['label']}", cf_ni[per], per=per)
        # 2) 연결: 당기순이익 귀속 ↔ 자본변동표 당기순이익 행 (비지배지분 열 / 나머지)
        nci_col = next((j for j, nm in enumerate(names) if '비지배' in nm), None)
        i_attr = next((i for i, r in enumerate(is_) if '귀속' in r['n'] and '총포괄' not in r['n'] and r['cy'] is None), None)
        if nci_col is not None and i_attr is not None and len(ni_sce) >= 2:
            attr = []
            for r in is_[i_attr + 1:]:
                if r['cy'] is None:
                    break
                attr.append(r)
            own = next((r for r in attr if '지배' in r['n'] and '비지배' not in r['n']), None)
            nci = next((r for r in attr if '비지배' in r['n']), None)
            for per, k, pl in pers:
                srow = ni_sce[k]['vals']
                if nci:
                    self._add_x(f'당기순이익 귀속(비지배지분): 포괄손익계산서 ↔ 자본변동표 ({pl})', '포괄손익계산서 비지배지분 귀속',
                                nci[per], f'자본변동표 당기순이익 [{names[nci_col]}]', srow[nci_col], per=per)
                if own:
                    self._add_x(f'당기순이익 귀속(지배기업): 포괄손익계산서 ↔ 자본변동표 ({pl})', '포괄손익계산서 지배기업 귀속',
                                own[per], f'자본변동표 당기순이익 [{names[tot_col]}] - [{names[nci_col]}]',
                                (srow[tot_col] or 0) - (srow[nci_col] or 0), per=per)
        # 3) 총포괄손익 (자본변동표에 총포괄손익 행이 따로 있는 서식만)
        tci = next((r for r in is_ if '총포괄' in r['n'] and '귀속' not in r['n'] and r['cy'] is not None), None)
        tci_sce = [r for r in sce_rows if '총포괄' in r['n']]
        if tci and len(tci_sce) >= 2:
            for per, k, pl in pers:
                self._add_x(f'총포괄손익: 포괄손익계산서 ↔ 자본변동표 ({pl})', '포괄손익계산서 총포괄손익', tci[per],
                            f'자본변동표 총포괄손익 [{names[tot_col]}]', tci_sce[k]['vals'][tot_col], per=per)
        # 4) 현금흐름표 배당금 지급 / 유상증자 ↔ 자본변동표 같은 기간 변동 (절댓값 비교)
        if len(begs) >= 2 and len(ends) >= 2:
            for cf_kw, sce_kw, title, soft in (
                    (r'배당금.*지급', '배당', '배당금 지급', '미지급배당·주식배당 등 비현금 배당 여부 확인'),
                    (r'유상증자', '유상증자', '유상증자', '신주발행비·미납입분 등 확인')):
                c = next((r for r in cf if re.search(cf_kw, r['n']) and r['cy'] is not None), None)
                if c is None:
                    continue
                for per, k, pl in pers:
                    i0, i1 = sce_rows.index(begs[k]), sce_rows.index(ends[k])
                    seg = [r for r in sce_rows[i0 + 1:i1] if sce_kw in r['n']]
                    if not seg:
                        continue
                    sv = sum(r['vals'][tot_col] or 0 for r in seg)
                    self._add_x(f'{title}: 현금흐름표 ↔ 자본변동표 ({pl})', f"현금흐름표 {c['label']} (절댓값)", abs(c[per] or 0),
                                f'자본변동표 {seg[0]["label"]} [{names[tot_col]}] (절댓값)', abs(sv), per=per, soft=soft)
        # 5) 현금흐름표 '조정' 항목 ↔ 포괄손익계산서 동일 계정명 (절댓값 비교)
        i_adj = next((i for i, r in enumerate(cf) if r['n'].endswith('조정') and r['cy'] is not None), None)
        if i_adj is not None:
            lv0 = self._cf_level(cf[i_adj]['label'])
            is_map = {key(r['label']): r for r in is_ if r['cy'] is not None}
            for r in cf[i_adj + 1:]:
                if self._cf_level(r['label']) <= lv0:
                    break
                m = is_map.get(key(r['label']))
                if m is None or r['cy'] is None:
                    continue
                for per, _, pl in pers:
                    self._add_x(f"{m['label']}: 포괄손익계산서 ↔ 현금흐름표 조정 ({pl})", f"포괄손익계산서 {m['label']} (절댓값)",
                                abs(m[per] or 0), f"현금흐름표 조정 {r['label']} (절댓값)", abs(r[per] or 0), per=per,
                                soft='손익계산서 금액에 다른 항목 포함 여부 확인')

    def cross_statements(self):
        bs, is_, cf = self.fs_rows['BS'], self.fs_rows['IS'], self.fs_rows['CF']
        f = lambda rows, key: next((r for r in rows if key in r['n']), None)
        cash = f(bs, '현금및현금성자산')
        cf_end = next((r for r in cf if '기말' in r['n'] and '현금' in r['n']), None)
        cf_beg = next((r for r in cf if '기초' in r['n'] and '현금' in r['n']), None)
        if cash and cf_end:
            self._add_x('기말 현금 (당기)', '재무상태표 현금및현금성자산', cash['cy'], '현금흐름표 기말현금', cf_end['cy'])
            self._add_x('기말 현금 (전기)', '재무상태표 현금및현금성자산(전기)', cash['py'], '현금흐름표 기말현금(전기)', cf_end['py'])
        if cash and cf_beg:
            self._add_x('기초 현금 (당기)', '재무상태표 전기말 현금', cash['py'], '현금흐름표 기초현금', cf_beg['cy'])
        rows, names = self.sce['rows'], self.sce_names
        ends = [r for r in rows if '말)' in r['label']]
        begs = [r for r in rows if '초)' in r['label']]
        # 당기순이익 행: 로마자 번호가 있으면 우선, 없는 서식(신한알파 등)은 '당기순이익(손실)' 이름 그대로인 행
        ni = next((r for r in is_ if '당기순이익' in r['n'] and ROMAN.match(r['label']) and r['cy'] is not None), None) or \
            next((r for r in is_ if re.fullmatch(r'(당기순이익|당기순손실|당기순이익\(손실\)|당기순손익)', ROMAN.sub('', r['n']))
                  and r['cy'] is not None), None)
        ni_sce = [r for r in rows if '당기순' in r['n']]
        tot_col = max((i for i, nm in enumerate(names) if '합계' in nm or '총계' in nm), default=len(names) - 1)
        if ni and len(ni_sce) >= 2:
            self._add_x('당기순이익: 포괄손익계산서 ↔ 자본변동표 (전기)', f"포괄손익계산서 {ni['label']}", ni['py'],
                        f'자본변동표 당기순이익 [{names[tot_col]}]', ni_sce[0]['vals'][tot_col])
            self._add_x('당기순이익: 포괄손익계산서 ↔ 자본변동표 (당기)', f"포괄손익계산서 {ni['label']}", ni['cy'],
                        f'자본변동표 당기순이익 [{names[tot_col]}]', ni_sce[1]['vals'][tot_col])
        self._cross_more(ni, ni_sce, names, tot_col, rows, begs, ends)
        if len(ends) >= 2 and len(begs) >= 2:
            for j, nm in enumerate(names):
                self._add_x(f'전기말=당기초 [{nm}]', '자본변동표 전기말', ends[0]['vals'][j], '자본변동표 당기초', begs[1]['vals'][j])
        # [연속성] 현금흐름표 당기 기초현금 = 현금흐름표 전기 기말현금
        if cf_beg and cf_end:
            self._add_x('[연속성] 현금흐름표 기초현금(당기) = 기말현금(전기)', '현금흐름표 당기 기초현금', cf_beg['cy'],
                        '현금흐름표 전기 기말현금', cf_end['py'], per='cy')
        # [연속성] 자본변동표 당기초 = 재무상태표 전기말 자본항목
        keymap0 = [('자본금', '자본금'), ('주식발행초과금', '주식발행초과금'), ('기타자본', '기타자본'),
                   ('결손금', '이익잉여금'), ('이익잉여금', '이익잉여금'), ('비지배', '비지배지분')]
        tot_bs0 = next((r for r in bs if r['n'] == '자본총계'), None)
        if len(begs) >= 2:
            for j, nm in enumerate(names):
                tgt = None
                for k, b in keymap0:
                    if k in nm:
                        tgt = next((r for r in bs if r['n'].startswith(b)), None); break
                if ('합계' in nm or '총계' in nm) and j == tot_col:
                    tgt = tot_bs0
                if tgt is not None:
                    self._add_x(f'[연속성] 자본변동표 당기초 = 재무상태표 전기말 [{nm}]', f'자본변동표 당기초 {nm}', begs[1]['vals'][j],
                                f"재무상태표 전기말 {tgt['label']}", tgt['py'])
        # [연속성] 재무상태표 이익잉여금(결손금): 전기말 + 당기순이익 + 기타 변동(자본변동표) = 당기말
        re_bs = next((r for r in bs if r['n'].startswith('이익잉여금') or r['n'].startswith('결손금')), None)
        re_col = next((j for j, nm in enumerate(names) if '결손금' in nm or '이익잉여금' in nm), None)
        if re_bs and ni and re_col is not None and len(begs) >= 2 and len(ends) >= 2:
            i0 = rows.index(begs[1]); i1 = rows.index(ends[1])
            # 소계·합계 행, 로마자 구분 행(Ⅱ.총포괄손익 등)은 하위 항목과 이중 계산되므로 제외
            seg = [r for r in rows[i0 + 1:i1] if not re.search(r'소계|합계|^계$', r['n']) and not ROMAN.match(r['label'])]
            subs = self._sce_subtotal_rows(seg)
            seg = [r for r in seg if id(r) not in subs]
            others = sum((r['vals'][re_col] or 0) for r in seg if '당기순' not in r['n'])
            # 연결은 이익잉여금에 지배기업 귀속분만 들어가므로 자본변동표 이익잉여금 열의 당기순이익을 사용
            ni_re = next((r['vals'][re_col] for r in seg if '당기순' in r['n'] and r['vals'][re_col] is not None), ni['cy'])
            self._add_x('[연속성] 이익잉여금: 전기말 + 당기순이익 + 기타변동 = 당기말', '재무상태표 이익잉여금(당기말)', re_bs['cy'],
                        f'전기말 {re_bs["py"]:,.0f} + 순이익(이익잉여금 귀속) {ni_re:,.0f} + 기타 {others:,.0f}', re_bs['py'] + ni_re + others)
        # 자본변동표 기말 ↔ 재무상태표 자본항목
        keymap = [('자본금', '자본금'), ('주식발행초과금', '주식발행초과금'), ('기타자본', '기타자본'),
                  ('결손금', '이익잉여금'), ('이익잉여금', '이익잉여금'), ('비지배', '비지배지분')]
        bs_eq = [r for r in bs]
        tot_bs = next((r for r in bs if r['n'] == '자본총계'), None)
        for j, nm in enumerate(names):
            target = None
            for k, b in keymap:
                if k in nm:
                    target = next((r for r in bs_eq if r['n'].startswith(b)), None); break
            if ('합계' in nm or '총계' in nm) and j == tot_col:
                target = tot_bs
            if target is None or len(ends) < 2:
                continue
            self._add_x(f'자본변동표 기말 ↔ 재무상태표 [{nm}] 당기', f'자본변동표 {nm}', ends[1]['vals'][j], f"재무상태표 {target['label']}", target['cy'])
            self._add_x(f'자본변동표 기말 ↔ 재무상태표 [{nm}] 전기', f'자본변동표 {nm}', ends[0]['vals'][j], f"재무상태표 {target['label']}", target['py'])

    # ------------------------------------------------------------ notes
    def parse_notes(self):
        s = self.sections
        note_no, note_title = 0, ''
        sub, subsub = '', ''
        tables = []
        cur = None
        pend_period = None

        def close():
            nonlocal cur
            if cur and any(r['nums'] for r in cur['rows']):
                tables.append(cur)
            cur = None

        self.note_text = {}
        self.note_index = []      # [{'no','title','page'}] - 전기/당기 주석 목록 비교용
        for pg, l in self.lines(s['notes_start'], s['notes_end']):
            text = l['text'].strip()
            self.note_text.setdefault(note_no, []).append((pg, text))
            m = NOTE_HEAD.match(text)
            gap = 3 if not self.pages or self.pages[0].get('src') != 'xbrl' else 99
            if m and note_no <= int(m.group(1)) <= note_no + gap and not text.endswith('다.') and len(text) < 60:
                close(); note_no, note_title = int(m.group(1)), m.group(2).strip(); sub = subsub = ''; pend_period = None
                self.note_index.append({'no': note_no, 'title': note_title, 'page': pg})
                continue
            m = SUB_HEAD.match(text)
            if m and not text.startswith('(*'):
                close(); sub = text[:60]; subsub = ''; pend_period = None; continue
            m = SUBSUB_HEAD.match(text)
            # 표 안의 줄바꿈된 각주 꼬리('(주' + 다음 줄 '2)')는 소제목이 아님 → 표를 닫지 않는다
            if m and len(text) < 40 and not (cur is not None and not m.group(2).strip()) \
                    and not re.search(r'\d{1,3}(,\d{3})+', text):   # '가.현금배당 374,044,720' 처럼 금액이 있으면 표의 행
                close(); subsub = text; continue
            pm = PERIOD_LINE.match(text)
            if pm and '(단위' not in text and len(text) <= 12:
                # '(당기말)' 처럼 기간만 적힌 줄: 다음 표의 기간으로 기억 (단위 줄과 따로 있는 서식)
                pend_period = '전기' if '전' in pm.group(1) else '당기'
                if cur is not None and not any(r['nums'] for r in cur['rows']):
                    cur['uperiod'] = pend_period; pend_period = None
                    continue
                # 이미 금액이 있는 표 안이면 기존처럼 기간 구분 행으로 둔다(한 표 안에 당기·전기를 나눠 적은 서식)
            if '(단위' in text:
                close()
                unit = re.search(r'단위\s*[:：]?\s*([가-힣%]+)', text)
                pm = PERIOD_LINE.match(text)
                up = ('전기' if '전' in pm.group(1) else '당기') if pm else pend_period
                pend_period = None
                cur = dict(note=note_no, note_title=note_title, sub=sub, subsub=subsub,
                           title=(sub + (' / ' + subsub if subsub else '')).strip(),
                           unit=unit.group(1) if unit else '', page=pg, rows=[], header=[], uperiod=up)
                rest = [tk for tk in l['toks'] if '단위' not in tk['t'] and not tk['t'].endswith(')') and tk['t'] not in ('천원', '원', '백만원', '주')]
                if len(rest) >= 2:
                    cur['header'].append(rest)
                continue
            if cur is None:
                continue
            # 각주 줄('(*1) 부동산담보신탁계약…')에서 표가 끝남. 단 '(*1) ㈜KB손해보험 156,000,000 130,000,000'처럼
            # 각주 표시가 붙은 금액 행(셀 안 각주 기호가 줄 앞에 온 경우)은 표의 행으로 둔다
            fn_row = text.startswith(('(*', '*')) and len(re.findall(r'\d{1,3}(?:,\d{3})+', text)) >= 2 \
                and not re.search(r'(니다|습니다)\.?\s*$', text)
            if (text.startswith('(*') or text.startswith('*')) and not fn_row or re.search(r'(니다|습니다)\.?\s*$', text) or text.startswith('(주석'):
                close(); continue
            # row
            toks = l['toks']
            nums, label, pct, pcts = [], [], False, []
            for k, tk in enumerate(toks):
                v = parse_num(tk['t'])
                if is_pct_tok(tk['t']):
                    pct = True
                    pv = parse_num(tk['t'][:-1])
                    if pv is not None:
                        pcts.append((pv / 100.0, tk['x1']))
                    continue
                if v is not None and k > 0 and re.fullmatch(r'\d', tk['t']) and re.sub(r'[()]', '', toks[k - 1]['t']) in ('수준', 'Level', 'level'):
                    v = None   # 머리글 '수준 1 / 수준 2 / 수준 3'의 숫자는 금액이 아님
                    label.append(tk['t']) if not nums else None
                    continue
                if v is not None and not (k == 0 and tk['x0'] < 110 and tk['t'] not in ('-',)) and not (not nums and tk['x0'] < 110):
                    nums.append((v, tk['x1'], tk['t']))
                elif not nums:
                    label.append(tk['t'])
            row = dict(page=pg, label=' '.join(label), n=norm(' '.join(label)), nums=nums, pct=pct, pcts=pcts, toks=toks)
            if nums:
                pend_period = None
            if not nums and not any(x['nums'] for x in cur['rows']):
                cur['header'].append(toks)
            cur['rows'].append(row)
        close()
        for i, t in enumerate(tables):
            t['id'] = i + 1
            xs = sorted(x for r in t['rows'] for _, x, _ in r['nums'])
            cols = []
            for x in xs:
                if cols and x - cols[-1][-1] < 10:
                    cols[-1].append(x)
                else:
                    cols.append([x])
            t['cols'] = [max(c) for c in cols]
            t['colnames'] = self._colnames(t)
        self.note_tables = tables

    def _colnames(self, t):
        names = [''] * len(t['cols'])
        cols = t['cols']
        gap = min((b - a for a, b in zip(cols, cols[1:])), default=80)
        for hl in t['header']:
            mt = self._merge_tot(hl)
            for i, tk in enumerate(mt):
                if parse_num(tk['t']) is not None and not (re.fullmatch(r'\d', tk['t']) and i and mt[i - 1]['t'] in ('수준', 'Level', 'level')):
                    continue
                cand = [j for j, cx in enumerate(cols) if cx >= tk['x1'] - 12]
                # 첫 금액열보다 한 열 폭 이상 왼쪽에 있는 머리글(회사명·소재지·영업활동 등 설명 열)은 금액열 이름이 아님
                if cand and cand[0] == 0 and tk['x1'] < cols[0] - max(gap, 40) * 1.1 \
                        and not re.fullmatch(r'[당전]기(말|초)?', tk['t']):   # 기간 묶음 머리글(당기말)은 비율 열 위에 걸쳐도 유지
                    continue
                if cand and tk['x0'] > 90:
                    j = cand[0]
                    names[j] = (names[j] + ' ' + tk['t']).strip()
        return names

    @staticmethod
    def _merge_tot(toks):
        toks = [dict(tk, t=MARK.sub('', tk['t'])) for tk in toks]
        out, i = [], 0
        while i < len(toks):
            tk = toks[i]
            if tk['t'] in ('합', '총', '소') and i + 1 < len(toks) and toks[i + 1]['t'] == '계':
                out.append({'t': tk['t'] + '계', 'x0': tk['x0'], 'x1': toks[i + 1]['x1']}); i += 2; continue
            # 자간을 띄운 한 글자 단어(예: '채 권', '채 무', '구 분'): 바로 붙은 한 글자들을 한 단어로 합침.
            # 안 합치면 묶음 머리글 '채무'의 '채'가 왼쪽 열(미수수익)에 붙는 오류가 생김
            if len(tk['t']) == 1 and re.match(r'[가-힣]', tk['t']):
                j = i
                while j + 1 < len(toks) and len(toks[j + 1]['t']) == 1 and re.match(r'[가-힣]', toks[j + 1]['t']) \
                        and 0 <= toks[j + 1]['x0'] - toks[j]['x1'] <= 8:
                    j += 1
                if j > i:
                    out.append({'t': ''.join(x['t'] for x in toks[i:j + 1]), 'x0': tk['x0'], 'x1': toks[j]['x1']})
                    i = j + 1; continue
            out.append(tk); i += 1
        return out

    @staticmethod
    def _col_of(t, x):
        j = min(range(len(t['cols'])), key=lambda k: abs(t['cols'][k] - x))
        return j if abs(t['cols'][j] - x) <= 10 else None

    def _rowvec(self, t, r):
        v = {}
        for val, x, _ in r['nums']:
            j = self._col_of(t, x)
            if j is not None:
                v[j] = val
        return v

    TOTAL_EXACT = {'합계', '소계', '계', '총계', '합계금액', '순장부금액', '장부금액', '기말장부금액', '기말', '기말금액',
                   '기말잔액', '순액', '차감계', '기말순장부금액', '장부가액', '기말장부가액'}

    def is_total(self, n):
        return n in self.TOTAL_EXACT or n.endswith('합계') or n.endswith('소계') or n.endswith('총계')

    def _add_note(self, t, kind, row_label, col, reported, calc, ncomp, formula, override=None):
        diff = reported - calc
        unit_exact = t['unit'] in ('원',)
        res = override or status(diff, ncomp, unit_exact)
        self.note_checks.append(dict(주석=t['note'], 주석명=t['note_title'], 표=t['title'], 표ID=t['id'], 페이지=t['page'],
                                     단위=t['unit'], 유형=kind, 행=row_label, 열=col, 검증식=formula, 보고금액=reported,
                                     계산금액=calc, 차이=diff, 결과=res))

    _L1 = {'유동자산', '비유동자산', '유동부채', '비유동부채'}

    def _na_kind(self, r):
        """순자산 구성표 행 분류: 'L1' 유동·비유동 소계, 'A0'/'L0' 자산·부채 합계(…자산의 공정가치 등), 'NET' 순자산, 'NCI', None(세부항목)"""
        n = re.sub(r'\(.*?\)|^(차감|가산|계)[:：]?', '', ROMAN.sub('', r['n']))
        if '순자산' in n:
            return 'NET'
        if '비지배' in n:
            return 'NCI'
        if n in self._L1:
            return 'L1'
        if re.search(r'자산의?(공정가치|장부금액|합계|총계)$|^자산(합계|총계|계)?$|식별가능한자산', n):
            return 'A0'
        if re.search(r'부채의?(공정가치|장부금액|합계|총계)$|^부채(합계|총계|계)?$|식별가능한부채', n):
            return 'L0'
        return None

    def _netasset_hier(self, t, body):
        """유동·비유동 소계 = Σ세부항목, 자산(부채) 합계 = Σ유동·비유동(없으면 Σ세부항목). 자산·부채 합계 행 dict 반환"""
        kinds = [self._na_kind(r) for r in body]
        tops = {}
        for j in sorted({j for r in body for j in self._rowvec(t, r)}):
            col = t['colnames'][j] or f'열{j + 1}'
            val = lambda r: self._rowvec(t, r).get(j)
            for i, (r, k) in enumerate(zip(body, kinds)):
                if k == 'L1':   # 다음 소계/합계/순자산 행 전까지의 세부항목
                    det = []
                    for r2, k2 in zip(body[i + 1:], kinds[i + 1:]):
                        if k2 is not None:
                            break
                        det.append(r2)
                    if det and val(r) is not None:
                        self._add_note(t, '세로합계', r['label'], col, val(r), sum(val(x) or 0 for x in det), len(det),
                                       f"{ROMAN.sub('', r['label']).replace(' ', '')} = Σ세부항목({len(det)}행)")
                elif k in ('A0', 'L0'):
                    l1, det = [], []
                    for r2, k2 in zip(body[i + 1:], kinds[i + 1:]):
                        if k2 in ('A0', 'L0', 'NET', 'NCI'):
                            break
                        (l1 if k2 == 'L1' else det).append(r2)
                    parts = l1 or det
                    if parts and val(r) is not None:
                        nm = '+'.join(ROMAN.sub('', x['label']).replace(' ', '') for x in l1) if l1 else f'Σ세부항목({len(det)}행)'
                        self._add_note(t, '세로합계', r['label'], col, val(r), sum(val(x) or 0 for x in parts), len(parts),
                                       f"{ROMAN.sub('', r['label']).replace(' ', '')} = {nm}")
                    tops.setdefault(j, {})[k] = r
        return tops

    def _netasset_table(self, t) -> bool:
        """사업결합 등 순자산 구성표: 식별가능한 자산·부채의 공정가치 계층 + 순자산 = 자산 - 부채 (- 비지배지분)"""
        rows = [r for r in t['rows'] if r['nums']]
        kinds = [self._na_kind(r) for r in rows]
        if 'NET' not in kinds or not ({'A0', 'L1'} & set(kinds)) or not ({'L0'} & set(kinds) or any(
                k == 'L1' and '부채' in r['n'] for r, k in zip(rows, kinds))):
            return False
        if any(re.search(r'처분(이익|손익|손실)', r['n']) for r in rows):
            return False   # 종속기업 처분 표는 _disposal_table
        i_net = kinds.index('NET'); r_net = rows[i_net]
        body = rows[:i_net]
        tops = self._netasset_hier(t, body)
        for j, rep_v in self._rowvec(t, r_net).items():
            tj = tops.get(j, {})
            col = t['colnames'][j] or f'열{j + 1}'
            val = lambda r: self._rowvec(t, r).get(j) or 0
            if 'A0' in tj and 'L0' in tj:
                a, l = tj['A0'], tj['L0']
                calc = val(a) - abs(val(l)); desc = f"{ROMAN.sub('', a['label']).replace(' ', '')} - {ROMAN.sub('', l['label']).replace(' ', '')}"
            else:   # 합계 행이 없으면 유동·비유동 소계로
                calc, desc = 0, []
                for r, k in zip(body, kinds[:i_net]):
                    if k == 'L1':
                        sgn = -1 if '부채' in r['n'] else 1
                        calc += sgn * abs(val(r)); desc.append(('-' if sgn < 0 else '+') + r['n'])
                desc = ' '.join(desc)
            nci = next((r for r, k in zip(body, kinds) if k == 'NCI'), None)
            if nci:
                calc -= val(nci); desc += f' - 비지배지분({val(nci):,.0f})'
            self._add_note(t, '산식(순자산)', r_net['label'], col, rep_v, calc, 2, f"순자산 = {desc}")
        return True

    def _goodwill_table(self, t) -> bool:
        """사업결합 영업권 표: 영업권(염가매수차익) = 이전대가 ± 조정 행.
        '차감:' 행은 -|금액|, '가산:' 행은 +|금액| (괄호 표시 여부 무관), 그 밖의 행은 표시 금액 그대로. 염가매수차익은 절댓값 비교"""
        rows = [r for r in t['rows'] if r['nums']]
        if len(rows) < 3:
            return False
        last = rows[-1]; first = rows[0]
        if not re.search(r'영업권|염가매수차익', last['n']) or not re.search(r'이전대가|취득대가|대가', first['n']):
            return False
        for j, gv in self._rowvec(t, last).items():
            calc, parts = 0, []
            for r in rows[:-1]:
                v = self._rowvec(t, r).get(j)
                if v is None:
                    continue
                nm = ROMAN.sub('', r['label']).replace(' ', '')
                if r['n'].startswith('차감'):
                    calc -= abs(v); parts.append('-' + nm)
                elif r['n'].startswith('가산'):
                    calc += abs(v); parts.append('+' + nm)
                else:
                    calc += v; parts.append(('+' if parts else '') + nm)
            rep_v = gv
            if '염가매수' in last['n'] and calc < 0 < gv:
                calc = -calc   # 염가매수차익은 양수로 표시
            self._add_note(t, '산식(차감)', last['label'], t['colnames'][j] or f'열{j + 1}', rep_v, calc, len(rows) - 1,
                           f"{ROMAN.sub('', last['label']).replace(' ', '')} = " + ' '.join(parts)[:150])
        return True

    def _disposal_table(self, t) -> bool:
        """종속기업 처분(지배력 상실) 순자산 표:
        처분한 순자산 지배지분 장부금액 = 자산(유동·비유동 소계) - 부채(유동·비유동 소계) - 비지배지분(괄호 음수면 더해짐)
        처분이익(손실) = 이전대가 - 처분한 순자산 지배지분 장부금액. 처리했으면 True (단순 세로합계 대상 아님)"""
        rows = [r for r in t['rows'] if r['nums']]
        r_net = next((r for r in rows if '순자산' in r['n'] and re.search(r'장부금액|합계|지배지분', r['n'])), None)
        r_gain = next((r for r in rows if re.search(r'처분(이익|손익|손실)', r['n'])), None)
        if not r_net or not r_gain:
            return False
        r_cons = next((r for r in rows if re.search(r'이전대가|처분대가|대가', r['n']) and r is not r_gain), None)
        body = rows[:rows.index(r_net)]
        self._netasset_hier(t, body)   # 유동·비유동 소계 = Σ세부항목
        for j, rep_v in self._rowvec(t, r_net).items():
            vals = [self._rowvec(t, r).get(j) for r in body]
            # 소계 행(바로 아래 연속 행들의 합) 아래 세부 행은 제외
            keep, i = [], 0
            while i < len(body):
                keep.append(i); hit = 0
                for k in range(2, len(body) - i):
                    sub = [v or 0 for v in vals[i + 1:i + 1 + k]]
                    if vals[i] and abs(vals[i] - sum(sub)) < 0.5 + k * 0.5 * (t['unit'] != '원'):
                        hit = k; break
                i += 1 + hit
            sect = {'유동자산', '비유동자산', '유동부채', '비유동부채'}
            if any(re.sub(r'\(.*?\)', '', r['n']) in sect for r in body):
                # 유동·비유동 소계 행이 있는 서식: 소계 행과 비지배지분만 사용 (하위 1개짜리 소계도 이중계산 방지)
                keep = [i for i, r in enumerate(body) if re.sub(r'\(.*?\)', '', r['n']) in sect or '비지배' in r['n']]
            calc, sign, parts = 0, 1, []
            for i in keep:
                r, v = body[i], vals[i] or 0
                if '비지배' in r['n']:
                    calc -= v; parts.append(f"-비지배지분({v:,.0f})")
                    continue
                if '부채' in r['n']:
                    sign = -1
                calc += sign * abs(v); parts.append(('+' if sign > 0 else '-') + ROMAN.sub('', r['label']).replace(' ', ''))
            self._add_note(t, '산식(순자산)', r_net['label'], t['colnames'][j] or f'열{j + 1}', rep_v, calc, len(keep),
                           '처분한 순자산 지배지분 = 자산 - 부채 - 비지배지분: ' + ' '.join(parts)[:120])
            if r_cons and j in self._rowvec(t, r_cons) and j in self._rowvec(t, r_gain):
                cons = self._rowvec(t, r_cons)[j]
                self._add_note(t, '산식(차감)', r_gain['label'], t['colnames'][j] or f'열{j + 1}', self._rowvec(t, r_gain)[j],
                               cons - rep_v, 2, f"처분이익(손실) = {ROMAN.sub('', r_cons['label']).replace(' ', '')} - 처분한 순자산 지배지분")
        return True

    def foot_notes(self):
        for t in self.note_tables:
            if not t['cols']:
                continue
            if self._disposal_table(t) or self._netasset_table(t) or self._goodwill_table(t):
                self._continuity_columns(t)
                continue
            self._foot_vertical(t)
            self._foot_horizontal(t)
            self._foot_fv_levels(t)
            self._dup_label(t)
            self._continuity_columns(t)
            self._formula_table(t)
            self._foot_implied(t)
        self._continuity_split_tables()
        self._tax_reconciliation()
        self._eps_check()

    # ---------------------------------------------------- 전기말 → 당기초 연속성
    def _col_idx(self, t, *names):
        for j, nm in enumerate(t['colnames']):
            if nm.replace(' ', '') in names:
                return j
        return None

    def _continuity_columns(self, t):
        """당기/전기 열이 나란한 세로 롤포워드 표: 당기열 '기초' = 전기열 '기말'."""
        jc, jp = self._col_idx(t, '당기'), self._col_idx(t, '전기')
        if jc is None or jp is None:
            return
        beg = next((r for r in t['rows'] if r['nums'] and r['n'].startswith('기초')), None)
        if beg is None or '및' in beg['n']:   # '기초 및 무상할당'처럼 기초에 다른 금액이 합쳐진 행은 제외
            return
        idx = t['rows'].index(beg)
        end = next((r for r in t['rows'][idx + 1:] if r['nums'] and r['n'].startswith('기말')), None)
        if end is None:
            return
        b, e = self._rowvec(t, beg), self._rowvec(t, end)
        if jc in b and jp in e:
            self._add_note(t, '전기말→당기초', f"{beg['label']} vs {end['label']}", '당기 기초 / 전기 기말', b[jc], e[jp], 0,
                           '당기 기초 = 전기 기말 (같은 표의 당기열·전기열)', override=None if abs(b[jc] - e[jp]) > 0 else '일치')

    @staticmethod
    def period_tag(t):
        """'1) 당기' / '(2) 전기' / '1) 당기말' 처럼 표 제목이 기간만 나타내면 '당기'/'전기' 반환."""
        for txt in (t.get('subsub', ''), t.get('sub', '')):
            k = re.sub(r'^(\(?\d+\)|[①-⑳]|[가-하]\.)\s*', '', txt or '').replace(' ', '')
            if k in ('당기', '당기말'):
                return '당기'
            if k in ('전기', '전기말'):
                return '전기'
        return t.get('uperiod')   # 단위 줄/앞 줄의 '(당기말)' · '(전기)' 표시

    def _continuity_split_tables(self):
        """'1) 당기' / '2) 전기'로 나뉜 변동표: 당기표 기초 = 전기표 기말 (세로형은 열별, 가로형은 행 라벨별)."""
        tabs = self.note_tables
        for i, cur in enumerate(tabs):
            if self.period_tag(cur) != '당기':
                continue
            pri = next((t for t in tabs[i + 1:i + 4] if t['note'] == cur['note'] and self.period_tag(t) == '전기'
                        and (t.get('sub') == cur.get('sub') or not cur.get('subsub'))), None)
            if pri is None or not cur['cols'] or not pri['cols']:
                continue
            beg = next((r for r in cur['rows'] if r['nums'] and r['n'].startswith('기초')), None)
            if beg is not None:          # 세로형 (예: 유형자산 변동표)
                end = next((r for r in pri['rows'] if r['nums'] and r['n'].startswith('기말')), None)
                if end is None:
                    continue
                b, e = self._rowvec(cur, beg), self._rowvec(pri, end)
                cn, pn = cur['colnames'], pri['colnames']
                for j, v in b.items():
                    nm = cn[j] if j < len(cn) else ''
                    # 같은 열 이름이 여러 번(유동 복구충당부채 / 비유동 복구충당부채) 나오면 같은 순번끼리 맞춘다
                    occ = cn[:j].count(nm)
                    pidx = [k for k, x in enumerate(pn) if x == nm]
                    if nm and pidx:
                        jp = pidx[occ] if occ < len(pidx) else None
                    else:
                        jp = j if len(pri['cols']) == len(cur['cols']) else None
                    if jp is None or jp not in e:
                        continue
                    self._add_note(cur, '전기말→당기초', beg['label'], nm or f'열{j + 1}', v, e[jp], 0,
                                   f"당기표 '{beg['label']}' = 전기표 '{end['label']}' (p.{self.pg(pri['page'])})")
                continue
            jb = self._col_idx(cur, '기초', '기초잔액', '기초금액', '기초장부금액')
            je = self._col_idx(pri, '기말', '기말잔액', '기말금액', '기말장부금액')
            if jb is None or je is None:
                continue
            # 같은 행 이름이 여러 번(자산 '소계' / 부채 '소계', 회사별 '미지급금') 나오면 같은 순번끼리 맞춘다
            pmap, seen = {}, {}
            for r in pri['rows']:
                if r['nums'] and r['n']:
                    k = (r['n'], seen.get(r['n'], 0)); seen[r['n']] = k[1] + 1
                    pmap[k] = self._rowvec(pri, r)
            seen, made = {}, []
            for r in cur['rows']:
                if not r['nums'] or not r['n']:
                    continue
                k = (r['n'], seen.get(r['n'], 0)); seen[r['n']] = k[1] + 1
                if k not in pmap:
                    continue
                b = self._rowvec(cur, r)
                if jb in b and je in pmap[k]:
                    self._add_note(cur, '전기말→당기초', r['label'], '기초 vs 전기 기말', b[jb], pmap[k][je], 0,
                                   f"당기표 기초 = 전기표 기말 (p.{self.pg(pri['page'])})")
                    made.append((self.note_checks[-1], self.is_total(r['n'])))
            # 합계 행은 이어지는데 개별 행만 다르면 합병·재분류·명칭변경 가능성 → 불일치 대신 확인필요
            tots = [c for c, tot in made if tot]
            if tots and all(c['결과'] in OK_SET or c['결과'] == '단수차이' for c in tots):
                for c, tot in made:
                    if not tot and c['결과'] == '불일치':
                        c['결과'] = '확인필요'
                        c['검증식'] += ' / 합계는 이어짐 → 합병·재분류·명칭변경 여부 확인'

    # ---------------------------------------------------- 산식표 (곱셈/나눗셈)
    _DATE_RX = re.compile(r'(\d{4})\s*(?:[-./]|년)\s*(\d{1,2})\s*(?:[-./]|월)\s*(\d{1,2})\s*일?')

    def _weighted_shares_by_dates(self, t) -> bool:
        """가중평균주식수 산정표 중 '기간' 열에 시작일~종료일이 적힌 표를 날짜 기준으로 검증.
        - 일수 = 종료일 - 시작일 + 1 (보고 일수와 대사)
        - 적수 = 유통주식수 × 재계산 일수
        - 가중평균 = Σ적수 ÷ 대상기간 일수(표의 가장 이른 시작일 ~ 가장 늦은 종료일)
        날짜 범위가 있는 행이 하나도 없으면 False (기존 방식으로 처리)."""
        from datetime import date
        drows, wavg = [], None
        for r in t['rows']:
            text = ' '.join(tk['t'] for tk in r['toks'])
            ds = []
            for m in self._DATE_RX.finditer(text):
                try:
                    ds.append(date(int(m.group(1)), int(m.group(2)), int(m.group(3))))
                except ValueError:
                    pass
            v = [x for x, _, _ in r['nums']]
            if len(ds) >= 2 and ds[1] >= ds[0] and len(v) >= 3:
                drows.append((r, ds[0], ds[1], v[-3:]))
            elif '가중평균' in r['n'] and v:
                wavg = (r, v[-1])
        if not drows:
            return False
        tot_prod = 0
        for r, d0, d1, v in drows:
            days_calc = (d1 - d0).days + 1
            # 마지막 세 숫자 중 적수 = 절댓값 최대, 일수 = 1~366 정수, 나머지 = 주식수 (열 순서가 달라도 대응)
            prod = max(v, key=abs)
            rest = list(v); rest.remove(prod)
            day_rep = next((x for x in rest if 0 < x <= 366 and x == int(x)), None)
            if day_rep is None:
                continue
            rest.remove(day_rep)
            shares = rest[0]
            lbl = r['label'] or '(행)'
            period = f'{d0:%Y-%m-%d}~{d1:%Y-%m-%d}'
            self._add_note(t, '산식(일수)', lbl, '일수', day_rep, days_calc, 1,
                           f'일수 = {period} ({days_calc:,}일, 시작일·종료일 포함)',
                           override='일치' if day_rep == days_calc else '불일치')
            calc = shares * days_calc
            self._add_note(t, '산식(곱셈)', lbl, '적수', prod, calc, 1,
                           f'적수 = 주식수 {shares:,.0f} × 일수 {days_calc:,}일({period})',
                           override='일치' if abs(prod - calc) < 1 else '불일치')
            tot_prod += prod
        if wavg:
            start = min(d0 for _, d0, _, _ in drows)
            end = max(d1 for _, _, d1, _ in drows)
            tot_days = (end - start).days + 1
            r, wv = wavg
            calc = tot_prod / tot_days
            self._add_note(t, '산식(나눗셈)', r['label'], '가중평균주식수', wv, round(calc), 1,
                           f'가중평균 = Σ적수 {tot_prod:,.0f} ÷ 대상기간 {start:%Y-%m-%d}~{end:%Y-%m-%d} {tot_days:,}일',
                           override='일치' if abs(wv - calc) < 1 else '불일치')
        return True

    def _formula_table(self, t):
        hdr = ' '.join(tk['t'] for hl in t['header'] for tk in hl)
        names = [n.replace(' ', '') for n in t['colnames']]
        # (1) 지분법: 순자산(A) × 지분율(B) = 순자산지분금액, 순자산지분금액 + 내부거래 등 = 장부금액
        if '×' in hdr and '지분율' in hdr.replace(' ', ''):
            for r in t['rows']:
                if not r['nums'] or not r['pcts'] or self.is_total(r['n']):
                    continue
                v = self._rowvec(t, r)
                ks = sorted(v)
                if len(ks) < 2:
                    continue
                a, prod = v[ks[0]], v[ks[1]]
                rate = r['pcts'][0][0]
                calc = round(a * rate)
                tol = max(2, abs(a) * 0.00005)   # 지분율 표시 소수 2자리 반올림 허용
                diff = prod - calc
                res = '일치' if abs(diff) <= 1 else ('일치(반올림범위)' if abs(diff) <= tol else '불일치')
                self._add_note(t, '산식(곱셈)', r['label'], '순자산지분금액', prod, calc, 1,
                               f'순자산지분금액 = 기말순자산 {a:,.0f} × 지분율 {rate * 100:.2f}%', override=res)
                if len(ks) >= 4:
                    adj, book = v[ks[2]], v[ks[3]]
                    self._add_note(t, '가로합계', r['label'], '장부금액', book, prod + adj, 2, '장부금액 = 순자산지분금액 + 내부거래 등')
            tot = next((r for r in t['rows'] if self.is_total(r['n']) and r['nums']), None)
            if tot:
                tv = self._rowvec(t, tot)
                for j in tv:
                    body = [r for r in t['rows'] if r['nums'] and not self.is_total(r['n'])]
                    calc, cnt = self._sum_rows(t, body, j)
                    if cnt:
                        self._add_note(t, '세로합계', tot['label'], t['colnames'][j] or f'열{j + 1}', tv[j], calc, len(body),
                                       f'합계 = Σ회사별({len(body)}행)')
        # (1-2) 가중평균주식수 산정표: 적수 = 주식수 × 일수, 가중평균 = Σ적수 ÷ 기간일수
        if '적수' in hdr.replace(' ', '') and '일수' in hdr.replace(' ', '') and self._weighted_shares_by_dates(t):
            pass  # 기간 열(시작일~종료일)이 있는 표는 날짜로 일수를 재계산해 검증 완료
        elif '적수' in hdr.replace(' ', '') and '일수' in hdr.replace(' ', ''):
            days, tot_prod, wavg = [], 0, None
            for r in t['rows']:
                v = [x for x, _, _ in r['nums']]
                if len(v) >= 3 and v[1] and v[1] <= 366:
                    calc = v[0] * v[1]
                    self._add_note(t, '산식(곱셈)', r['label'] or '(행)', '적수', v[2], calc, 1,
                                   f'적수 = 주식수 {v[0]:,.0f} × 일수 {v[1]:,.0f}', override='일치' if abs(v[2] - calc) < 1 else '불일치')
                    days.append(v[1]); tot_prod += v[2]
                elif '가중평균' in r['n'] and len(v) >= 1:
                    wavg = (r, v[-1])
            tot_days = (sum(days) if sum(days) <= 366 else max(days)) if days else 0   # 기간을 나눈 행이면 합, 아니면 최대
            if wavg and tot_days:
                r, wv = wavg
                calc = tot_prod / tot_days
                self._add_note(t, '산식(나눗셈)', r['label'], '가중평균주식수', wv, round(calc), 1,
                               f'가중평균 = Σ적수 {tot_prod:,.0f} ÷ 기간일수 {tot_days:,.0f}일', override='일치' if abs(wv - calc) < 1 else '불일치')
        # (2) 기대손실률 × 총장부금액 = 손실충당금 (손실충당금 내역표)
        rows = t['rows']
        for i, r in enumerate(rows):
            if not (r['pcts'] and '손실률' in r['n']):
                continue
            base = next((x for x in rows[i + 1:i + 3] if x['nums'] and '장부금액' in x['n']), None)
            allw = next((x for x in rows[i + 1:i + 4] if x['nums'] and '충당금' in x['n']), None)
            if not base or not allw:
                continue
            bv, av = self._rowvec(t, base), self._rowvec(t, allw)
            for rate, x in r['pcts']:
                j = self._col_of(t, x)
                if j is None or j not in bv or j not in av:
                    continue
                calc = bv[j] * rate
                tol = max(2, abs(bv[j]) * 0.00005)
                diff = av[j] - calc
                res = '일치' if abs(diff) <= 1 else ('일치(반올림범위)' if abs(diff) <= tol else '불일치')
                period = next((x['label'] for x in reversed(rows[:i]) if not x['nums'] and x['n'] in ('당기말', '전기말', '당기', '전기')), '')
                self._add_note(t, '산식(곱셈)', f"{allw['label']} ({period})" if period else allw['label'],
                               t['colnames'][j] or f'열{j + 1}', av[j], round(calc), 1,
                               f'손실충당금 = 총장부금액 {bv[j]:,.0f} × 기대손실률 {rate * 100:.2f}% (표시율 반올림 허용 ±{tol:,.0f})', override=res)

    def _tax_reconciliation(self):
        """법인세비용과 회계이익의 관계: 법인세비용 = 세율로 계산된 법인세 + Σ법인세효과, 그리고 손익계산서 법인세비용과 대사."""
        is_tax = next((r for r in self.fs_rows.get('IS', []) if ROMAN.sub('', r['label']).replace(' ', '').startswith('법인세비용(')), None)
        for t in self.note_tables:
            names = [r['n'] for r in t['rows'] if r['nums']]
            if not any('세율로계산된' in n for n in names) or not names or not names[-1].startswith('법인세비용'):
                continue
            rows = [r for r in t['rows'] if r['nums']]
            start = next(i for i, r in enumerate(rows) if '세율로계산된' in r['n'])
            last = rows[-1]
            body = rows[start:-1]
            for j, val in self._rowvec(t, last).items():
                calc, cnt = self._sum_rows(t, body, j)
                self._add_note(t, '세로합계', last['label'], t['colnames'][j] or f'열{j + 1}', val, calc, len(body),
                               f'법인세비용 = 세율로 계산된 법인세 + Σ법인세효과({len(body) - 1}행)')
            pre = rows[0] if rows[0]['n'].startswith('법인세비용차감전') else None
            if pre:
                calc_row = rows[start]
                pv, cv = self._rowvec(t, pre), self._rowvec(t, calc_row)
                for j in pv:
                    if j in cv and pv[j]:
                        rate = cv[j] / pv[j]
                        self.special.append(dict(검증항목=f"적용세율 역산 ({t['colnames'][j]})", 기준='세율로 계산된 법인세', 기준금액=cv[j],
                                                 대사='법인세비용차감전순손익', 대사금액=pv[j], 차이=None,
                                                 결과='일치' if 0.09 <= rate <= 0.27 else '확인필요',
                                                 비고=f"역산 세율 {rate * 100:.2f}% (법정세율 구간 9~24%+지방세 확인) 주석{t['note']} p.{self.pg(t['page'])}"))
            if is_tax:
                lv = self._rowvec(t, last)
                for k, (j, per) in enumerate(((0, 'cy'), (1, 'py'))):
                    keys = sorted(lv)
                    if k < len(keys):
                        v = lv[keys[k]]
                        diff = v - round(is_tax[per] / 1000)
                        self.special.append(dict(검증항목=f"법인세비용 주석 ↔ 손익계산서 ({'당기' if per == 'cy' else '전기'})",
                                                 기준='주석 법인세비용(천원)', 기준금액=v, 대사='손익계산서 법인세비용(천원 환산)',
                                                 대사금액=round(is_tax[per] / 1000), 차이=diff, 결과=status(diff, 1),
                                                 비고=f"주석{t['note']} p.{self.pg(t['page'])}"))
            break

    def _eps_check(self):
        """주당손익 = 귀속 당기순손익 ÷ 가중평균유통보통주식수 (원 미만 절사/반올림 허용), 손익계산서 EPS와 대사."""
        is_eps = next((r for r in self.fs_rows.get('IS', []) if r['n'].startswith('기본주당')), None)
        for t in self.note_tables:
            rows = [r for r in t['rows'] if r['nums']]
            eps = next((r for r in reversed(rows) if '주당' in r['n']), None)
            sh = next((r for r in rows if '가중평균' in r['n']), None)
            # 분자: 가중평균주식수 행 바로 위에서 가장 가까운 순이익 행 (우선주배당금 차감 후 금액이 있으면 그것)
            above = rows[:rows.index(sh)] if sh in rows else rows
            ni = next((r for r in reversed(above) if r is not eps and '보통주' in r['n'] and re.search(r'이익|손실|손익', r['n'])
                       and '주당' not in r['n'].replace('주당이익계산', '')), None) or \
                next((r for r in reversed(above) if r is not eps and ('순이익' in r['n'] or '순손실' in r['n'] or '순손익' in r['n'])), None)
            if not (ni and sh and eps) or rows.index(eps) < rows.index(sh):
                continue
            nv, sv, ev = self._rowvec(t, ni), self._rowvec(t, sh), self._rowvec(t, eps)
            for k, j in enumerate(sorted(ev)):
                if j not in nv or j not in sv or not sv[j]:
                    continue
                raw = abs(nv[j]) / sv[j]
                ok = abs(abs(ev[j]) - raw) < 1.0
                self._add_note(t, '산식(나눗셈)', eps['label'], t['colnames'][j] or f'열{j + 1}', abs(ev[j]), round(raw, 2), 1,
                               f'주당손익 = {abs(nv[j]):,.0f} ÷ {sv[j]:,.0f}주 = {raw:,.2f}원', override='일치' if ok else '불일치')
                if is_eps:
                    per = 'cy' if k == 0 else 'py'
                    self.special.append(dict(검증항목=f"주당손익 주석 ↔ 손익계산서 ({'당기' if per == 'cy' else '전기'})",
                                             기준='주석 주당손익', 기준금액=abs(ev[j]), 대사='손익계산서 기본주당손익', 대사금액=abs(is_eps[per]),
                                             차이=abs(ev[j]) - abs(is_eps[per]), 결과=status(abs(ev[j]) - abs(is_eps[per]), 0, True),
                                             비고=f"주석{t['note']} p.{self.pg(t['page'])}"))
            break

    def _dup_label(self, t):
        seen = {}
        for r in t['rows']:
            if not r['nums'] or not r['n'].startswith('기말'):
                continue
            if r['n'] in seen:
                a, b = self._rowvec(t, seen[r['n']]), self._rowvec(t, r)
                for j in set(a) & set(b):
                    self._add_note(t, '동일항목 일관성', r['label'], t['colnames'][j] or f'열{j + 1}', b[j], a[j], 1,
                                   f"'{r['label']}' 행 2회 표시: 변동표 기말 vs 구성내역 기말")
            seen[r['n']] = r

    def _sum_rows(self, t, rows, j):
        s, cnt = 0.0, 0
        for r in rows:
            v = self._rowvec(t, r)
            if j in v:
                s += v[j]; cnt += 1
        return s, cnt

    def _best(self, t, j, val, cands):
        best = None
        for nm, rs in cands:
            if not rs:
                continue
            calc, cnt = self._sum_rows(t, rs, j)
            if cnt == 0:
                continue
            d = abs(val - calc)
            if best is None or d < best[0] - 1e-9:
                best = (d, nm, rs, calc)
        return best

    def _sign_infer(self, vals, target):
        """첫 항목(기초) 제외 부호 반전 조합으로 일치하는지 탐색"""
        import itertools
        n = len(vals)
        if n < 2 or n > 10:
            return None
        nz = [i for i in range(1, n) if vals[i] != 0]
        for k in range(1, len(nz) + 1):
            for combo in itertools.combinations(nz, k):
                s = sum(-v if i in combo else v for i, v in enumerate(vals))
                if abs(s - target) < 1e-6:
                    return combo
        return None

    def _foot_vertical(self, t):
        seg = []           # [{'r':row,'sub':bool,'cov':bool}]
        last_break = 0     # seg index after last subtotal
        last_hdr = 0       # seg index at last section header
        rf = None
        for idx, r in enumerate(t['rows']):
            if not r['nums']:
                if idx > 0 and r['label']:
                    last_hdr = len(seg)
                continue
            n = r['n']
            if n.startswith('기초'):
                rf = [r]; seg, last_break, last_hdr = [], 0, 0; continue
            if rf is not None and not self.is_total(n):
                rf.append(r); continue
            if self.is_total(n):
                vec = self._rowvec(t, r)
                if n.startswith('기말') and rf is not None:
                    for j, val in vec.items():
                        calc, cnt = self._sum_rows(t, rf, j)
                        vals = [self._rowvec(t, x).get(j, 0) for x in rf]
                        kind = '롤포워드(세로)'
                        formula = f'기말 = 기초 + Σ변동({len(rf) - 1}행)'
                        if abs(val - calc) > max(2, len(rf)):
                            combo = self._sign_infer(vals, val)
                            if combo:
                                self._add_note(t, kind, r['label'], t['colnames'][j] or f'열{j + 1}', val, calc, len(rf),
                                               formula + ' / 부호반전 시 일치: ' + ','.join(rf[i]['label'] for i in combo),
                                               override='부호표시 확인')
                                continue
                        self._add_note(t, kind, r['label'], t['colnames'][j] or f'열{j + 1}', val, calc, len(rf), formula)
                    # 기말 행을 소계로 넘겨 둔다: 뒤의 '차감: 유동성대체' → '합계'(비유동) = 기말 + 차감 행 으로 검증
                    rf = None; seg, last_break, last_hdr = [{'r': r, 'sub': True, 'cov': False}], 0, 0
                    continue
                is_sub = n.endswith('소계') or n == '계'
                if seg and all(e['sub'] for e in seg) and not is_sub and len(seg) == 1 and seg[0]['r']['n'] != '소계':
                    # 직전 합계만 남아 있고 그 뒤 세부항목이 없음(예: 자산총계 → 부채총계 나열) → 합계 검증 대상 아님
                    if n in ('자본총계', '순자산') :
                        a_row = next((x for x in t['rows'] if x['n'] == '자산총계'), None)
                        l_row = next((x for x in t['rows'] if x['n'] == '부채총계'), None)
                        if a_row and l_row:
                            av, lv_, ev = self._rowvec(t, a_row), self._rowvec(t, l_row), vec
                            for j, val in ev.items():
                                if j in av and j in lv_:
                                    self._add_note(t, '산식(차감)', r['label'], t['colnames'][j] or f'열{j + 1}', val, av[j] - lv_[j], 2,
                                                   '자본총계 = 자산총계 - 부채총계')
                    seg, last_break, last_hdr = [{'r': r, 'sub': True, 'cov': False}], 1, 1
                    continue
                if is_sub:
                    cands = [('Σ직전 항목', [e['r'] for e in seg[last_break:] if not e['cov']]),
                             ('Σ구분내 항목', [e['r'] for e in seg[last_hdr:] if not e['cov'] and not e['sub']])]
                else:
                    cands = [('기말 + 이후 항목(차감 등)' if seg and seg[0]['r']['n'].startswith('기말') else 'Σ(소계+미포함 항목)',
                              [e['r'] for e in seg if not e['cov']]),
                             ('Σ직전 소계 이후 항목', [e['r'] for e in seg[last_break:]]),
                             ('Σ전체 세부항목', [e['r'] for e in seg if not e['sub']]),
                             ('Σ직전 구분 항목', [e['r'] for e in seg[last_hdr:]])]
                used = None
                for j, val in vec.items():
                    best = self._best(t, j, val, cands)
                    if best is None:
                        continue
                    _, nm, rs, calc = best
                    used = rs if used is None else used
                    self._add_note(t, '세로합계', r['label'], t['colnames'][j] or f'열{j + 1}', val, calc, len(rs),
                                   f'{r["n"]} = {nm}({len(rs)}행)')
                if is_sub:
                    ids = set(id(x) for x in (used or []))
                    for e in seg:
                        if id(e['r']) in ids:
                            e['cov'] = True
                    seg.append({'r': r, 'sub': True, 'cov': False}); last_break = len(seg)
                else:
                    # 합계 → (유동성 대체 등) → 총계 구조를 위해 직전 합계를 다음 총계 후보로 남긴다
                    seg, last_break, last_hdr = [{'r': r, 'sub': True, 'cov': False}], 1, 1
            else:
                seg.append({'r': r, 'sub': False, 'cov': False})
        # 기초로 시작했지만 '기말' 라벨 없이 끝나는 표(예: 기초 발행주식수 → 가중평균유통보통주식수)는 마지막 행을 기말로 본다
        if rf is not None and len(rf) >= 3:
            last = rf[-1]
            body = rf[:-1]
            for j, val in self._rowvec(t, last).items():
                calc, cnt = self._sum_rows(t, body, j)
                self._add_note(t, '롤포워드(세로)', last['label'], t['colnames'][j] or f'열{j + 1}', val, calc, len(body),
                               f"{last['n']}(마지막 행) = 기초 + Σ변동({len(body) - 1}행)")

    # ---------------------------------------------------- 합계 라벨이 없는 표의 산식 (순손익·총보상원가·순현금유입 등)
    _NUMBERED = re.compile(r'^(\d{1,2})\.')

    def _foot_implied(self, t):
        self._formula_bs_cols(t)
        self._formula_ratio_rows(t)
        if any(c['표ID'] == t['id'] for c in self.note_checks):
            return
        if self._foot_appropriation(t):
            return
        rows = [r for r in t['rows'] if r['nums']]
        if len(rows) < 3 or any(ROMAN.match(r['label']) for r in rows):
            return
        last, body = rows[-1], rows[:-1]
        ln = re.sub(r'^\d{1,2}\.', '', last['n'])
        if self.is_total(ln) or any(self.is_total(r['n']) for r in body):
            return   # 합계 라벨 표는 세로합계 로직이 이미 판단함
        m = self._NUMBERED.match(last['n'])
        cands = []
        if m and self._NUMBERED.match(body[0]['n']) and body[0]['n'].startswith('1.'):
            # 번호 항목(1. 2. 3. …) 중 마지막 번호가 결과: 번호 항목 금액 합(금액 없는 번호 항목은 하위 행 합)
            use, parent_has = [], None
            allr = t['rows'][t['rows'].index(body[0]):t['rows'].index(last)]
            for r in allr:
                if self._NUMBERED.match(r['n']):
                    parent_has = bool(r['nums'])
                    if r['nums']:
                        use.append(r)
                elif parent_has is False and r['nums']:
                    use.append(r)
            cands = [('Σ번호 항목', use)]
            kw = True
        else:
            kw = bool(re.match(r'^(순|총)', ln)) or any(re.match(r'^(가산|차감|\(?[+-]\)?)', r['n']) for r in body)
            cands = [('Σ위 항목', body)]
            if re.match(r'^순', ln):
                cands.append(('첫 항목 - 나머지', 'diff'))
        vec = self._rowvec(t, last)
        res = []
        for j, val in vec.items():
            best = None
            for nm, rs in cands:
                if rs == 'diff':
                    vs = [self._rowvec(t, r).get(j) for r in body]
                    if vs[0] is None:
                        continue
                    calc = vs[0] - sum(abs(x) for x in vs[1:] if x is not None)
                    cnt = len(body)
                else:
                    calc, cnt = self._sum_rows(t, rs, j)
                    if not cnt:
                        continue
                if best is None or abs(val - calc) < abs(val - best[1]):
                    best = (nm, calc, cnt)
            if best:
                res.append((j, val) + best)
        if not res:
            return
        oks = [status(v - c, n, t['unit'] == '원') in ('일치', '단수차이') for _, v, _, c, n in res]
        exact = all(oks)
        if not exact and not (kw and any(oks)):
            return   # 금액이 한 열도 맞지 않으면 합계 구조로 단정할 수 없음(법인세 조정표·원가명세 등 오탐 방지)
        if not kw and sum(1 for r in body if any(abs(x) > 0 for x in self._rowvec(t, r).values())) < 2:
            return
        for j, val, nm, calc, cnt in res:
            # 다른 열이 맞아 합계 구조가 확인된 표에서 한 열만 다르면 실제 불일치로 본다
            self._add_note(t, '세로합계(산식)', last['label'], t['colnames'][j] or f'열{j + 1}', val, calc, cnt,
                           f"{last['label']} = {nm}({cnt}행)" + ('' if kw else ' - 합계 라벨 없음, 금액 일치로 합계행 판단'))

    def _foot_appropriation(self, t):
        """이익잉여금처분계산서 / 결손금처리계산서 (로마숫자 구조):
           I(첫 로마 항목) = Σ하위 번호 항목, 중간 로마 항목 = Σ하위 번호 항목, 마지막 로마 항목 = I ± 중간 항목."""
        if not re.search(r'처분계산서|처리계산서', (t['title'] or '') + t['note_title']) and \
                not any(re.search(r'미처분|미처리', r['n']) for r in t['rows']):
            return False
        rows = t['rows']
        if not any(ROMAN.match(r['label']) for r in rows):
            return False
        half = len(t['cols']) / 2.0

        def pv(r, total):
            """행의 기간별 금액 {0: 당기, 1: 전기}. 로마 항목은 오른쪽(합계)열, 하위 항목은 아무 열."""
            out = {}
            for val, x, _ in r['nums']:
                j = self._col_of(t, x)
                if j is None:
                    continue
                per = 0 if j < half else 1
                if total or per not in out:
                    out[per] = val
            return out
        groups = []          # [(roman_row, [child rows])]
        parent_has = None
        for r in rows:
            if ROMAN.match(r['label']):
                groups.append((r, [])); parent_has = None; continue
            if not groups:
                continue
            if self._NUMBERED.match(r['n']):
                parent_has = bool(r['nums'])
                if r['nums']:
                    groups[-1][1].append(r)
            elif r['nums'] and parent_has is False:
                groups[-1][1].append(r)
        if len(groups) < 2:
            return False
        for per, pname in ((0, '당기'), (1, '전기')):
            for g, kids in groups[:-1]:
                gv = pv(g, True).get(per)
                vals = [pv(k, False).get(per) for k in kids]
                if gv is None or not vals or None in vals:
                    continue   # 하위 항목 금액이 줄바꿈 등으로 빠진 기간은 판단하지 않음
                calc = sum(vals)
                if abs(abs(gv) - sum(abs(v) for v in vals)) < abs(gv - calc):
                    calc = sum(abs(v) for v in vals) * (1 if gv >= 0 else -1)
                self._add_note(t, '세로합계(산식)', g['label'], pname, gv, calc, len(vals),
                               f"{ROMAN.sub('', g['label'])} = Σ하위 항목({len(vals)}행)")
            if len(groups) < 3:
                continue   # 마지막(차기이월) 항목까지 읽지 못한 표
            last = groups[-1][0]
            lv = pv(last, True).get(per)
            first = pv(groups[0][0], True).get(per)
            if lv is None or first is None:
                continue
            calc, desc = first, [ROMAN.sub('', groups[0][0]['label'])]
            for g, _ in groups[1:-1]:
                v = pv(g, True).get(per) or 0
                if re.search(r'처분액|처리액', g['n']):
                    calc -= abs(v); desc.append('- ' + ROMAN.sub('', g['label']))
                else:
                    calc += abs(v); desc.append('+ ' + ROMAN.sub('', g['label']))
            self._add_note(t, '세로합계(산식)', last['label'], pname, lv, calc, len(groups),
                           f"{ROMAN.sub('', last['label'])} = " + ' '.join(desc))
        return True

    def _formula_bs_cols(self, t):
        """요약 재무정보 표: 자본(순자산) 열 = 자산 열 - 부채 열."""
        if not re.search(r'종속|관계|공동|요약|재무정보|피투자', t['note_title'] + (t['title'] or '')):
            return
        names = [(n or '').replace(' ', '') for n in t['colnames']]
        ja = next((j for j, n in enumerate(names) if re.fullmatch(r'(자산|자산총계|자산합계)', n)), None)
        jl = next((j for j, n in enumerate(names) if re.fullmatch(r'(부채|부채총계|부채합계)', n)), None)
        je = next((j for j, n in enumerate(names) if re.fullmatch(r'(자본|순자산|자본총계|자본합계)', n)), None)
        if None in (ja, jl, je):
            return
        for r in t['rows']:
            v = self._rowvec(t, r)
            if ja in v and jl in v and je in v:
                self._add_note(t, '산식(차감)', r['label'], t['colnames'][je], v[je], v[ja] - v[jl], 2,
                               f"{t['colnames'][je]} = {t['colnames'][ja]} - {t['colnames'][jl]}")

    def _formula_ratio_rows(self, t):
        """자본위험관리 표: 부채비율 = 부채총계 ÷ 자본총계, 순차입금(순부채)비율 = 순차입금 ÷ 자본총계 (표시 소수자리 반올림 허용)."""
        rows = t['rows']
        find = lambda rx: next((r for r in rows if r['nums'] and re.fullmatch(rx, r['n'])), None)
        eq = find(r'(자본|자기자본)(총계|합계)?')
        for r in rows:
            if not r['pcts'] or '비율' not in r['n']:
                continue
            # 회사마다 '부채비율'을 순부채 기준으로 쓰기도 함 → 후보 중 맞는 분자를 찾는다
            nets = [x for x in (find(r'순(차입금|부채)(총계|합계)?'),) if x]
            if r['n'].startswith('부채비율'):
                nums_ = [x for x in (find(r'부채(총계|합계)?'),) if x] + nets
            elif re.match(r'순(차입금|부채)', r['n']):
                nums_ = nets
            else:
                continue
            if not nums_ or eq is None:
                continue
            ev = self._rowvec(t, eq)
            ptoks = [tk['t'] for tk in r['toks'] if tk['t'].endswith('%')]
            for k, (pv, x) in enumerate(r['pcts']):
                j = self._col_of(t, x)
                if j is None or j not in ev or not ev[j]:
                    continue
                txt = ptoks[k] if k < len(ptoks) else ''
                dec = len(txt.rstrip('%').split('.')[1]) if '.' in txt else 0
                tol = 0.5 * 10 ** -(dec + 2) + 1e-9
                cands = [(n_, self._rowvec(t, n_)[j] / ev[j]) for n_ in nums_ if j in self._rowvec(t, n_)]
                if not cands:
                    continue
                num, calc = min(cands, key=lambda c: abs(pv - c[1]))
                nv = self._rowvec(t, num)
                d = pv - calc
                res = '일치' if abs(d) <= tol else '확인필요'
                self.note_checks.append(dict(주석=t['note'], 주석명=t['note_title'], 표=t['title'], 표ID=t['id'], 페이지=t['page'],
                                             단위='%', 유형='산식(나눗셈)', 행=r['label'], 열=t['colnames'][j] or f'열{j + 1}',
                                             검증식=f"{r['label']} = {num['label']} {nv[j]:,.0f} ÷ {eq['label']} {ev[j]:,.0f} = {calc * 100:.4f}% (표시 {txt})",
                                             보고금액=round(pv * 100, 4), 계산금액=round(calc * 100, 4), 차이=round(d * 100, 4), 결과=res))

    TOT_HDR = {'합계', '총계', '장부금액', '기말', '순장부금액', '기말장부금액', '계', '소계', '기말잔액', '장부가액', '차감후'}

    def _foot_fv_levels(self, t):
        """공정가치 서열 표: '공정가치(또는 합계)' 열 = 수준1 + 수준2 + 수준3 (합계 열이 수준 열보다 앞에 있는 서식 포함)."""
        names = [(n or '').replace(' ', '') for n in t['colnames']]
        lvn = {j: int(re.search(r'(수준|Level)([123])$', n).group(2)) for j, n in enumerate(names) if re.search(r'(수준|Level)[123]$', n)}
        lv = sorted(lvn)
        # 수준 열이 수준1부터 이어져 있어야 함(열 이름 인식이 어긋난 표 제외)
        if len(lv) < 2 or 1 not in lvn.values() or lv != list(range(lv[0], lv[-1] + 1)):
            return False
        # 합계 열 = 수준 열 묶음 바로 앞 또는 바로 뒤의 공정가치/합계 열 (장부금액 쪽 '합계' 열과 구분)
        tot = [j for j in (lv[0] - 1, lv[-1] + 1) if 0 <= j < len(names)
               and re.fullmatch(r'(공정가치|공정가치합계|합계|총계|계|소계)', names[j])]
        if not tot:
            return False
        tc = tot[-1] if tot[-1] == lv[-1] + 1 else tot[0]
        done = {(c['행'], c['열']) for c in self.note_checks if c['표ID'] == t['id'] and c['유형'] == '가로합계'}
        added = 0
        for r in t['rows']:
            if not r['nums']:
                continue
            v = self._rowvec(t, r)
            if tc not in v or not any(j in v for j in lv) or (r['label'], t['colnames'][tc]) in done:
                continue   # 일반 가로합계에서 이미 같은 합계 칸을 검증한 행은 중복하지 않음
            calc = sum(v.get(j, 0) for j in lv)
            self._add_note(t, '가로합계', r['label'], t['colnames'][tc], v[tc], calc, len(lv),
                           f"{t['colnames'][tc]} = " + ' + '.join(t['colnames'][j] for j in lv))
            added += 1
        return added > 0   # 한 행도 검증하지 못했으면 일반 가로합계 로직에 맡김

    def _foot_horizontal(self, t):
        if not t['header']:
            return
        tot_cols = set()
        start_cols = set()
        hdr_words = [tk['t'] for hl in t['header'] for tk in self._merge_tot(hl)]
        strong = {'합계', '총계', '소계'} & set(hdr_words)
        keys = strong if strong else self.TOT_HDR
        for hl in t['header']:
            for tk in self._merge_tot(hl):
                if tk['t'] in keys or tk['t'] == '기초':
                    cand = [j for j, cx in enumerate(t['cols']) if cx >= tk['x1'] - 12]
                    if cand:
                        (start_cols if tk['t'] == '기초' else tot_cols).add(cand[0])
        if any('×' in w or w in ('(A)×(B)',) for w in hdr_words):
            self.skipped.append(dict(주석=t['note'], 표=t['title'], 페이지=t['page'], 사유='산식표 - 단순 가로합계 대신 산식(곱셈) 검증 적용'))
            return
        if not tot_cols:
            return
        tot_cols = sorted(tot_cols)
        for r in t['rows']:
            if not r['nums']:
                continue
            vec = self._rowvec(t, r)
            prev = -1
            for tc in tot_cols:
                comps = list(range(prev + 1, tc))
                sc = [s for s in start_cols if prev < s < tc]
                if sc:
                    comps = list(range(min(sc), tc))
                prev = tc
                if len(comps) < 2 or tc not in vec or not all(c in vec for c in comps):
                    continue
                calc = sum(vec.get(c, 0) for c in comps)
                val = vec[tc]
                formula = f"{t['colnames'][tc] or '합계열'} = Σ" + '+'.join(t['colnames'][c] or f'열{c + 1}' for c in comps)
                kind = '롤포워드(가로)' if sc else '가로합계'
                ov = None
                if abs(val - calc) > max(2, len(comps)):
                    combo = self._sign_infer([vec[c] for c in comps], val)
                    if combo:
                        ov = '부호표시 확인'
                        formula += ' / 부호반전 시 일치: ' + ','.join(t['colnames'][comps[i]] or f'열{comps[i] + 1}' for i in combo)
                self._add_note(t, kind, r['label'], t['colnames'][tc] or f'열{tc + 1}', val, calc, len(comps), formula, override=ov)

    # ------------------------------------------------------------ FS <-> notes
    def fs_vs_notes(self):
        stmap = {'BS': '재무상태표', 'IS': '포괄손익계산서', 'CF': '현금흐름표'}
        by_note = {}
        for t in self.note_tables:
            by_note.setdefault(t['note'], []).append(t)
        for st, rows in self.fs_rows.items():
            if st == 'SCE':
                continue
            for r in rows:
                if not r['notes'] or r['cy'] is None:
                    continue
                refs = [int(x) for x in r['notes'].split(',') if x.strip().isdigit()]
                for per, plabel in (('cy', '당기'), ('py', '전기')):
                    val = r[per]
                    if not val:
                        continue
                    hit = self._find_in_notes(by_note, refs, val)
                    if hit:
                        t, row, tv, d = hit
                        res = '일치' if d == 0 else '단수차이'
                        loc = f"주석{t['note']} {t['title'][:40]} / '{row['label']}' (p.{self.pg(row['page'])})"
                    else:
                        txt = self._find_in_note_text(refs, val)
                        if txt:
                            n, pg, line, tv = txt
                            res, loc = '일치(본문서술)', f"주석{n} 본문 p.{self.pg(pg)}: {line[:60]}"
                        elif not any(by_note.get(n) for n in refs if n not in (4, 5)):
                            res, loc, tv = '참고(주석에 금액 표 없음)', '참조 주석이 서술만 있고 금액 표가 없음', None
                        else:
                            res, loc, tv = '미발견', '', None
                    self.fs_note_checks.append(dict(재무제표=stmap[st], 계정과목=r['label'], 주석번호=r['notes'], 기간=plabel,
                                                    재무제표금액_원=val, 주석금액=tv, 주석위치=loc, 결과=res))

    def fs_note_pair_sums(self):
        """주석에 합산 표시된 경우(예: 단기임대보증금 + 유동성장기임대보증금 = 주석 '유동' 장부가액) 일치 처리."""
        by_note = {}
        for t in self.note_tables:
            by_note.setdefault(t['note'], []).append(t)
        miss = [c for c in self.fs_note_checks if c['결과'] == '미발견' and c['재무제표'] == '재무상태표']
        fs = [r for r in self.fs_rows.get('BS', []) if r['notes'] and r['cy'] is not None]
        for c in miss:
            per = 'cy' if c['기간'] == '당기' else 'py'
            refs = [int(x) for x in c['주석번호'].split(',') if x.strip().isdigit()]
            mine = next((r for r in fs if r['label'] == c['계정과목']), None)
            if not mine:
                continue
            for other in fs:
                if other is mine or not set(refs) & {int(x) for x in other['notes'].split(',') if x.strip().isdigit()}:
                    continue
                total = (mine[per] or 0) + (other[per] or 0)
                hit = self._find_in_notes(by_note, [n for n in refs if n not in (4, 5)], total)
                if hit and hit[3] <= 1:
                    t, row, tv, d = hit
                    c['결과'] = '일치(합산)'
                    c['주석금액'] = tv
                    c['주석위치'] = f"{c['계정과목']} + {other['label']} = 주석{t['note']} '{row['label']}' {tv:,.0f} (p.{self.pg(row['page'])})"
                    break

    def note_rollforward_vs_bs(self):
        """주석 변동표 기말이 재무상태표 당기말과 맞으면, 같은 열/행의 기초가 재무상태표 전기말과 맞는지 확인."""
        bs = [r for r in self.fs_rows.get('BS', []) if r['notes'] and r['cy'] is not None and r['py'] is not None]
        seen = set()
        for t in self.note_tables:
            scale = {'천원': 1000, '백만원': 1e6, '원': 1}.get(t['unit'])
            if not scale or not t['cols']:
                continue
            cands = [r for r in bs if t['note'] in [int(x) for x in r['notes'].split(',') if x.strip().isdigit()]]
            if not cands or self.period_tag(t) == '전기':
                continue   # 전기 변동표는 기말이 당기말과 우연히 같을 수 있어 제외
            pairs = []   # (기초값, 기말값, 위치설명)
            rows = [r for r in t['rows'] if r['nums']]
            beg = next((r for r in rows if r['n'].startswith('기초')), None)
            end = next((r for r in rows[rows.index(beg) + 1:] if r['n'].startswith('기말')), None) if beg else None
            if beg and end:
                b, e = self._rowvec(t, beg), self._rowvec(t, end)
                for j in set(b) & set(e):
                    if '전기' in (t['colnames'][j] or ''):
                        continue
                    pairs.append((b[j], e[j], f"{t['colnames'][j] or f'열{j + 1}'} 열 기초/기말"))
            jb = self._col_idx(t, '기초', '기초잔액', '기초금액', '기초장부금액')
            je = self._col_idx(t, '기말', '기말잔액', '기말금액', '기말장부금액')
            if jb is not None and je is not None:
                for r in rows:
                    v = self._rowvec(t, r)
                    if jb in v and je in v:
                        pairs.append((v[jb], v[je], f"'{r['label']}' 행 기초/기말"))
            for bv, ev, where in pairs:
                for f in cands:
                    if abs(ev - f['cy'] / scale) <= 1 and ev != 0:
                        key = (f['label'], t['id'], where)
                        if key in seen:
                            continue
                        seen.add(key)
                        diff = bv - round(f['py'] / scale)
                        if abs(diff) > 1 and "'" in where:
                            key = where.split("'")[1].replace(' ', '')
                            same = [x for x in cands if key and key in x['n']]
                            tot_py = round(sum(x['py'] for x in same) / scale)
                            if len(same) > 1 and abs(bv - tot_py) <= 1:
                                self.cross_checks.append(dict(
                                    검증항목=f"[연속성] 주석{t['note']} 변동표 기초 = 재무상태표 전기말 [{key}: " + '+'.join(x['label'] for x in same) + ']',
                                    기준=f"주석{t['note']} p.{self.pg(t['page'])} {where} (유동·비유동 재분류 → 합산 비교)", 기준금액=bv,
                                    대사=f"재무상태표 전기말 {'+'.join(x['label'] for x in same)} ({t['unit']} 환산)", 대사금액=tot_py,
                                    차이=bv - tot_py, 결과=status(bv - tot_py, 1)))
                                continue
                        self.cross_checks.append(dict(
                            검증항목=f"[연속성] 주석{t['note']} 변동표 기초 = 재무상태표 전기말 [{f['label']}]",
                            기준=f"주석{t['note']} p.{self.pg(t['page'])} {where} (기말 {ev:,.0f}=당기말 확인)", 기준금액=bv,
                            대사=f"재무상태표 전기말 {f['label']} ({t['unit']} 환산)", 대사금액=round(f['py'] / scale),
                            차이=diff, 결과=status(diff, 1)))

    def _find_in_note_text(self, refs, val):
        """표에서 못 찾은 금액을 참조 주석의 서술문에서 탐색 (예: '자본금은 122,578,871천원입니다').
        기존 프로그램(pdf_note_check)의 '주석 안에 금액이 등장하는가' 방식을 보조 수단으로 결합."""
        rx = re.compile(r'([\d]{1,3}(?:,\d{3})+)\s*(천원|백만원|원)')
        for n in refs:
            for pg, line in getattr(self, 'note_text', {}).get(n, []):
                for m in rx.finditer(line):
                    num = float(m.group(1).replace(',', ''))
                    unit = {'천원': 1e3, '백만원': 1e6, '원': 1}[m.group(2)]
                    if abs(num - abs(val) / unit) < (0.5 + 1e-9 if unit > 1 else 1e-9) or num * unit == abs(val):
                        return n, pg, line, num
        return None

    def _find_in_notes(self, by_note, refs, val):
        prim = [n for n in refs if n not in (4, 5)] + [n for n in refs if n in (4, 5)]
        best = None
        for n in prim:
            for t in by_note.get(n, []):
                scale = {'천원': 1000, '백만원': 1e6, '원': 1}.get(t['unit'], 1000)
                target = val / scale
                for r in t['rows']:
                    for v, x, _ in r['nums']:
                        if v == 0:
                            continue
                        for cand in (v, -v):
                            d = abs(cand - target)
                            if d <= 1.0 or (scale == 1 and d < 1):
                                dd = 0 if abs(cand - round(target)) < 1e-6 or d < 0.5 + 1e-9 else round(d)
                                if best is None or dd < best[3]:
                                    best = (t, r, v, dd)
                if best and best[3] == 0:
                    return best
        return best

    # ------------------------------------------------------------ narrative
    def narrative(self):
        s = self.sections
        cands = []
        for st, rows in self.fs_rows.items():
            for r in rows:
                for per in ('cy', 'py'):
                    if r.get(per):
                        cands.append((f"{st}:{r['label']}({'당기' if per == 'cy' else '전기'})", abs(r[per])))
        bs = self.fs_rows['BS']
        # 금액이 있는 행만 (금액 없는 '유동자산' 제목 행 제외)
        ca = next((r for r in bs if '유동자산' in r['n'] and '비' not in r['n'] and r['cy'] is not None), None)
        cl = next((r for r in bs if '유동부채' in r['n'] and '비' not in r['n'] and r['cy'] is not None), None)
        if ca and cl:
            cands.append(('파생: 유동부채-유동자산(당기)', cl['cy'] - ca['cy']))
        rng = list(range(2, s['fs_start'])) + list(range(s['notes_start'], s['notes_start'] + 3))
        rx = re.compile(r'([\d]{1,3}(?:,\d{3})+|\d+)\s*(백만원|천원|억원)')
        for p in rng:
            for l in self.pages[p - 1]['lines']:
                for m in rx.finditer(l['text']):
                    num = float(m.group(1).replace(',', ''))
                    unit = {'백만원': 1e6, '천원': 1e3, '억원': 1e8}[m.group(2)]
                    if num * unit < 1e8:
                        continue
                    hits = [c for c in cands if abs(c[1] / unit - num) <= 1]
                    exact = [c for c in hits if abs(round(c[1] / unit) - num) < 1e-9]
                    res = '일치' if exact else ('단수차이' if hits else None)
                    who = ', '.join(c[0] for c in (exact or hits)[:3])
                    if res is None:   # 재무제표 계정이 아니라 주석 표 금액(담보 장부가액 등)을 서술한 경우
                        nh = self._narrative_note_hit(num * unit, unit)
                        res, who = ('일치(주석금액)', nh) if nh else ('대응항목 미발견', '')
                    self.text_checks.append(dict(페이지=p, 문장=l['text'][:120], 서술금액=m.group(0), 대응항목=who, 결과=res))

    # ------------------------------------------------------------ special / inter-note
    def _narrative_note_hit(self, amount, unit):
        for t in getattr(self, 'note_tables', []):
            scale = {'천원': 1000, '백만원': 1e6, '원': 1}.get(t['unit'])
            if not scale:
                continue
            for r in t['rows']:
                for v, _, _ in r['nums']:
                    if v and abs(abs(v) * scale - amount) < unit / 2 + scale:
                        return f"주석{t['note']} '{r['label']}' {v:,.0f}{t['unit']} (p.{self.pg(r['page'])})"
        return None

    def fv_levels(self, t):
        """공정가치 서열 표이면 {행이름: {'levels': {1,2,…}, 'label', 'amt'}} 반환, 아니면 None."""
        names = [(n or '').replace(' ', '') for n in t['colnames']]
        lv = {j: int(m.group(2)) for j, n in enumerate(names) for m in [re.search(r'(수준|Level)([123])$', n)] if m}
        if len(lv) < 2:
            return None
        out = {}
        for r in t['rows']:
            if not r['nums'] or not r['n'] or self.is_total(r['n']):
                continue
            v = self._rowvec(t, r)
            levels = {lv[j] for j in lv if abs(v.get(j, 0)) > 0}
            if levels:
                out.setdefault(r['n'], {'levels': levels, 'label': r['label'], 'amt': sum(abs(v.get(j, 0)) for j in lv)})
        return out

    def _fv_level_change(self):
        """공정가치 서열: 같은 항목의 전기말 수준 → 당기말 수준이 바뀌었는지 (수준 간 이동은 주석 공시 확인 대상)."""
        tabs = [t for t in self.note_tables if self.fv_levels(t) is not None]
        for cur in tabs:
            if self.period_tag(cur) != '당기':
                continue
            pri = next((t for t in tabs if t['note'] == cur['note'] and self.period_tag(t) == '전기'
                        and t.get('sub') == cur.get('sub') and t['id'] > cur['id']), None)
            if pri is None:
                continue
            a, b = self.fv_levels(pri), self.fv_levels(cur)
            txt = ' '.join(x for _, x in self.note_text.get(cur['note'], []))
            moved_note = re.search(r'수준\s*간[의\s]*이동|수준\s*\d\s*(으로|에서)', txt)
            for k, cv in b.items():
                if k not in a:
                    continue
                pl, cl = a[k]['levels'], cv['levels']
                fmt = lambda x: ','.join(f'수준{i}' for i in sorted(x))
                same = pl == cl
                self.special.append(dict(검증항목=f"공정가치 수준 변동 - {cv['label']}", 기준=f"전기말 {fmt(pl)}", 기준금액=a[k]['amt'],
                                         대사=f"당기말 {fmt(cl)}", 대사금액=cv['amt'], 차이=None,
                                         결과='일치' if same else '확인필요',
                                         비고=f"주석{cur['note']} p.{self.pg(cur['page'])}" + ('' if same else
                                              ' - 수준 이동: 수준 간 이동 공시(이동 금액·사유) 확인' + (' (주석에 수준 간 이동 정책 서술 있음)' if moved_note else ''))))

    def special_checks(self):
        self._fv_level_change()

        def add(item, a_desc, a, b_desc, b, note=''):
            diff = (a or 0) - (b or 0)
            self.special.append(dict(검증항목=item, 기준=a_desc, 기준금액=a, 대사=b_desc, 대사금액=b, 차이=diff,
                                     결과=status(diff, 0, True) if a is not None and b is not None else '검증불가', 비고=note))
        is_ = self.fs_rows['IS']; bs = self.fs_rows['BS']
        f = lambda rows, key: next((r for r in rows if ROMAN.sub('', r['label']).replace(' ', '').startswith(key)), None)
        cogs, sga = f(is_, '매출원가'), f(is_, '판매비와관리비')
        nat = next((t for t in self.note_tables if '성격별' in t['note_title']), None)
        if cogs and sga and nat:
            tot = next((r for r in nat['rows'] if self.is_total(r['n']) and r['nums']), None)
            scale = {'천원': 1000, '백만원': 1e6, '원': 1}.get(nat['unit'], 1000)
            if tot:
                for k, per in enumerate(('cy', 'py')):
                    if k < len(tot['nums']) and cogs[per] is not None and sga[per] is not None:
                        # 주석 단위대로 환산, 매출원가를 괄호(음수)로 표시하는 서식이 있어 절댓값 비교, 천원 반올림 1단위는 단수차이
                        a_ = abs(tot['nums'][k][0]); b_ = round((abs(cogs[per]) + abs(sga[per])) / scale)
                        item = f"비용의 성격별 분류 합계 ({'당기' if per == 'cy' else '전기'})"
                        self.special.append(dict(검증항목=item, 기준=f"주석 성격별비용 합계({nat['unit']})", 기준금액=a_,
                                                 대사=f"매출원가+판관비({nat['unit']} 환산)", 대사금액=b_, 차이=a_ - b_,
                                                 결과=status(a_ - b_, 2 if scale > 1 else 0, scale == 1),
                                                 비고=f"주석{nat['note']} p.{self.pg(nat['page'])}"))
        # 성격별비용 합계가 일치하면 매출원가/판관비의 FS-주석 대사를 '합산 일치'로 갱신
        if cogs and sga and nat and all(c['결과'] == '일치' for c in self.special if '성격별' in c['검증항목']):
            for c in self.fs_note_checks:
                if c['결과'] == '미발견' and str(nat['note']) in c['주석번호'].split(',') and \
                        any(k in c['계정과목'] for k in ('매출원가', '판매비와관리비')):
                    c['결과'] = '일치(합산)'
                    c['주석위치'] = f"주석{nat['note']} 성격별비용 합계 = 매출원가+판관비 (특수검증 참조)"
        # 자본금 = 발행주식수 × 액면가
        par = None
        for p in self.pages[self.sections['notes_start'] - 1:self.sections['notes_end']]:
            for l in p['lines']:
                m = re.search(r'(?:1주당\s*)?액면(?:금액|가액|가)?\s*(?:은|:)?\s*([\d,]+)\s*원', l['text'])
                if m and par is None:
                    par = float(m.group(1).replace(',', ''))
        # 발행주식수 표: '주' 단위 + 기말 행 + 자본금(자본) 주석의 표만 (다른 주석의 주식수 표를 잡던 오탐 방지)
        sh = next((t for t in self.note_tables if t['unit'] == '주' and any(r['n'].startswith('기말') for r in t['rows'])
                   and re.search(r'자본금|자본', t['note_title'] or '')), None)
        cap = f(bs, '자본금')
        if sh and cap:
            end = next(r for r in sh['rows'] if r['n'].startswith('기말'))
            if not par and end['nums'] and end['nums'][0][0]:
                implied = cap['cy'] / end['nums'][0][0]
                self.special.append(dict(검증항목='자본금 ÷ 기말 발행주식수 (액면가 역산)', 기준='재무상태표 자본금(당기)', 기준금액=cap['cy'],
                                         대사=f"주식수 {end['nums'][0][0]:,.0f}주", 대사금액=end['nums'][0][0], 차이=None,
                                         결과='일치' if abs(implied - round(implied)) < 1e-9 else '확인필요',
                                         비고=f'주당 {implied:,.2f}원 (주석에 액면가 기재 없음 → 정수 여부만 확인)'))
            for k, per in enumerate(('cy', 'py')):
                if k < len(end['nums']) and par:
                    add(f"자본금 = 발행주식수 × 액면가 ({'당기' if per == 'cy' else '전기'})", '재무상태표 자본금', cap[per],
                        f'주식수 {end["nums"][k][0]:,.0f}주 × 액면 {par:,.0f}원', end['nums'][k][0] * par, f"주석{sh['note']} p.{self.pg(sh['page'])}")
            # 주주현황 주식수 합계
            holders = None
            for p in self.pages[self.sections['notes_start'] - 1:self.sections['notes_start'] + 2]:
                for l in p['lines']:
                    if re.match(r'^합\s*계', l['text'].strip()):
                        nums = [parse_num(tk['t']) for tk in l['toks'] if parse_num(tk['t']) is not None]
                        if nums and holders is None:
                            holders = nums[0]
            if holders:
                add('주석1 주주현황 주식수 합계 = 주석 자본금 기말 주식수', '주석1 주주현황 합계', holders, '자본금 주석 기말주식수',
                    end['nums'][0][0])
        # 자본변동표 기간 표기 점검
        rows = self.sce['rows']
        dated = [r for r in rows if SCE_DATE.search(r['label'])]
        if dated:
            # 첫 '…말' 날짜 행까지 = 전기 블록, 그 뒤 = 당기 블록 (재작성 '수정전/재작성' 행, '(보고금액)' 표기 등 행 수가 달라도 대응)
            # 반대 기간어('전기' 블록에 '당기'/'(당', 당기 블록에 '전기'/'(전')가 있을 때만 '표기 확인', 기간어가 없으면 참고
            i_end = next((k for k, r in enumerate(dated) if re.search(r'말\)|기말', r['label'].replace(' ', ''))), None)
            if i_end is not None and i_end < len(dated) - 1:
                for k, r in enumerate(dated):
                    lab = r['label'].replace(' ', '')
                    exp, opp = ('전기', r'당기|\(당') if k <= i_end else ('당기', r'전기|\(전')
                    if re.search(opp, lab):
                        res = '표기 확인'
                    elif exp in lab or exp[0] in re.sub(r'^[^(]*', '', lab)[:3]:
                        res = '일치'
                    else:
                        res = '참고(기간어 없음)'
                    self.special.append(dict(검증항목='자본변동표 기간 표기', 기준=r['label'], 기준금액=None,
                                             대사=f"{'전기' if k <= i_end else '당기'} 블록의 {k + 1}번째 날짜행 → {exp} 표기 기대",
                                             대사금액=None, 차이=None, 결과=res, 비고=f"p.{self.pg(r['page'])}"))

    def _xbrl_soften(self):
        """XBRL로 다시 짠 주석 표는 택소노미 구조(축·구성요소)대로라 감사보고서 표와 행·열 구성이 다르다.
        표 재구성에서 생긴 차이일 수 있으므로 주석 풋팅 불일치는 '확인필요'로 둔다(재무제표 본문 풋팅은 그대로)."""
        if not self.pages or self.pages[0].get('src') != 'xbrl':
            return
        for c in self.note_checks:
            if c['결과'] == '불일치':
                c['결과'] = '확인필요'
                c['검증식'] += ' / XBRL 표 재구성 - 감사보고서(PDF·원문) 표로 확인'

    def _note_refs(self):
        from . import note_refs
        self.ref_checks = note_refs.check(self)

    def run(self):
        self.ref_checks = []
        self.errors = []
        self.special = []
        self.sce = {'cols': [], 'names': [], 'rows': []}
        self.sce_names = []
        self.page_map = {}
        for p in self.pages:
            for l in p['lines'][::-1]:
                mm = re.search(r'Page\s+(\d+)\s*$', l['text'])
                if mm:
                    self.page_map[p['page']] = int(mm.group(1)); break
        self.locate_sections()
        if not self.sections.get('fs_start') or not self.sections.get('notes_start'):
            self.errors.append('재무제표/주석 시작 페이지를 찾지 못해 풋팅을 수행하지 못했습니다.')
            return self
        steps = [('재무제표 파싱', self.parse_statements), ('재무상태표', self.foot_bs), ('손익계산서', self.foot_is),
                 ('현금흐름표', self.foot_cf), ('자본변동표', self.foot_sce), ('재무제표간 대사', self.cross_statements),
                 ('주석 표 파싱', self.parse_notes), ('주석 풋팅', self.foot_notes), ('재무제표-주석 대사', self.fs_vs_notes),
                 ('재무제표-주석 합산 대사', self.fs_note_pair_sums),
                 ('주석 변동표-재무상태표 연속성', self.note_rollforward_vs_bs),
                 ('본문 서술금액', self.narrative), ('특수검증', self.special_checks), ('XBRL 표 판정', self._xbrl_soften),
                 ('주석 번호 참조 대사', self._note_refs)]
        for name, fn in steps:
            try:
                fn()
            except Exception as e:  # noqa: BLE001 - 한 단계 실패가 전체 리뷰를 막지 않도록
                self.errors.append(f'{name} 단계 오류: {type(e).__name__}: {e}')
        return self

    def pg(self, p):
        return getattr(self, 'page_map', {}).get(p, p)




# ======================================================================================
# 기존 프로그램 결과 포맷 어댑터 (render_helpers / report_render 가 그대로 그릴 수 있도록)
# ======================================================================================
STMT_KEY = {'재무상태표': '재무상태표', '포괄손익계산서': '손익계산서', '자본변동표': '자본변동표', '현금흐름표': '현금흐름표'}
PERIOD = {'cy': '당기', 'py': '전기', '가로': '가로', '세로': '세로'}
OK = '일치'
OK_SET = ('일치', '일치(본문서술)', '일치(합산)', '일치(반올림범위)', '일치(주석금액)', '일치(부호표시)')
LOSS_LABEL = re.compile(r'결손금|손실|미처리')   # 양수로 표시해도 차감 성격인 계정


def to_calc_check(rep: Report) -> dict:
    out = {s: {'mismatches': [], 'skipped': [], 'note': None, 'checked': 0} for s in STMT_KEY.values()}
    for c in rep.fs_checks:
        d = out[STMT_KEY.get(c['구분'], c['구분'])]
        d['checked'] += 1
        if c['결과'] != OK:
            d['mismatches'].append({'parent': c['항목'], 'period': PERIOD.get(c['기간'], c['기간']), 'segment': None,
                                    'stated': c['보고금액'] or 0, 'computed': c['계산금액'] or 0, 'diff': c['차이'] or 0,
                                    'children': [c['검증식']], 'page': rep.pg(c['페이지']), 'result': c['결과']})
    for s, d in out.items():
        if d['checked'] == 0:
            d['note'] = '해당 재무제표를 인식하지 못해 검증하지 못했습니다(원문 확인 필요).'
    return out


def to_cross_check_fs(rep: Report) -> list:
    res = []
    for c in rep.cross_checks:
        if c['결과'] != OK:
            res.append({'item': c['검증항목'], 'diff': c['차이'], 'result': c['결과'],
                        'values': [{'source': '기준', 'label': c['기준'], 'value': c['기준금액'] or 0},
                                   {'source': '대사', 'label': c['대사'], 'value': c['대사금액'] or 0}]})
    return res


def to_note_check(rep: Report) -> dict:
    confirmed = sum(1 for c in rep.fs_note_checks if c['결과'] in OK_SET)
    unmatched = [{'stmt': c['재무제표'], 'label': f"{c['계정과목']} ({c['기간']}, {c['결과']})", 'value': c['재무제표금액_원'],
                  'notes': [f"주석 {c['주석번호']}" + (f" → {c['주석위치']}" if c['주석위치'] else '')]}
                 for c in rep.fs_note_checks if c['결과'] not in OK_SET]
    hier = [{'note': f"주석{c['주석']} p.{rep.pg(c['페이지'])}", 'parent': f"{c['행']} / {c['열']} [{c['유형']}·{c['결과']}]",
             'period': c['유형'], 'segment': None, 'stated': c['보고금액'], 'computed': c['계산금액'], 'diff': c['차이'],
             'children': [c['검증식']]} for c in rep.note_checks if c['결과'] not in OK_SET]
    return {'amount_tracing': {'confirmed': confirmed, 'unmatched': unmatched}, 'table_hierarchy': hier,
            'checked_tables': len({c['표ID'] for c in rep.note_checks}), 'total_tables': len(rep.note_tables),
            'checked_cells': len(rep.note_checks)}


def to_sum_check(rep: Report) -> list:
    """기존 '숫자 스크리닝' 탭 포맷 - 정밀 풋팅에서 일치하지 않은 항목만."""
    out = []
    for c in rep.fs_checks:
        if c['결과'] != OK:
            out.append({'page': rep.pg(c['페이지']), 'row_label': f"[{c['구분']}] {c['항목']}", 'column': PERIOD.get(c['기간'], c['기간']),
                        'stated': c['보고금액'] or 0, 'computed': c['계산금액'] or 0, 'diff': c['차이'] or 0, 'n_items': 0})
    for c in rep.note_checks:
        if c['결과'] not in OK_SET:
            out.append({'page': rep.pg(c['페이지']), 'row_label': f"[주석{c['주석']} {c['결과']}] {c['행']} / {c['열']}",
                        'column': c['유형'], 'stated': c['보고금액'], 'computed': c['계산금액'], 'diff': c['차이'], 'n_items': 0})
    return out


def to_variance_tables(rep: Report) -> dict:
    """재무제표 본문 행(헤더 제외)으로 증감분석 - 주석 표가 섞이지 않는다."""
    out = {}
    for code, stmt in (('BS', '재무상태표'), ('IS', '손익계산서'), ('CF', '현금흐름표')):
        rows = []
        for r in rep.fs_rows.get(code, []):
            if r['cy'] is None or r['py'] is None:
                continue
            diff = r['cy'] - r['py']
            rows.append({'label': r['label'], 'segment': None, 'current': r['cy'], 'prior': r['py'], 'diff': diff,
                         'pct': (diff / abs(r['py'])) if r['py'] else None})
        out[stmt] = {'rows': rows, 'note': None if rows else '재무제표를 인식하지 못했습니다.'}
    rows = []
    sce = rep.sce
    ends = [r for r in sce['rows'] if '말)' in r['label']]
    if len(ends) >= 2:
        for j, nm in enumerate(sce['names']):
            cur, pri = ends[-1]['vals'][j] or 0, ends[0]['vals'][j] or 0
            rows.append({'label': f'기말 {nm}', 'segment': None, 'current': cur, 'prior': pri, 'diff': cur - pri,
                         'pct': ((cur - pri) / abs(pri)) if pri else None})
    out['자본변동표'] = {'rows': rows, 'note': None if rows else '자본변동표 기말행을 인식하지 못했습니다.'}
    return out


def summary_counts(rep: Report) -> list:
    areas = [('재무제표 본문 풋팅', rep.fs_checks), ('재무제표 간 대사', rep.cross_checks), ('주석 풋팅', rep.note_checks),
             ('재무제표↔주석 대사', rep.fs_note_checks), ('본문 서술금액 대사', rep.text_checks),
             ('특수/주석간 검증', getattr(rep, 'special', [])),
             ('주석 번호 참조 대사', getattr(rep, 'ref_checks', []))]
    out = []
    for name, lst in areas:
        res = [c['결과'] for c in lst]
        # 주석 참조 대사의 '일치(유사 표현)'·'일치(관련 용어)'도 일치로 센다
        res = ['일치' if x in OK_SET or (name == '주석 번호 참조 대사' and x.startswith('일치')) else x for x in res]
        out.append({'area': name, 'total': len(res), 'ok': res.count('일치'), 'rounding': res.count('단수차이'),
                    'mismatch': res.count('불일치'), 'other': len(res) - res.count('일치') - res.count('단수차이') - res.count('불일치')})
    return out


def exceptions(rep: Report) -> list:
    ex = []
    for c in rep.fs_checks:
        if c['결과'] != OK:
            ex.append(('재무제표풋팅', c['구분'], rep.pg(c['페이지']), c['항목'], c['검증식'], c['보고금액'], c['계산금액'], c['결과']))
    for c in rep.cross_checks:
        if c['결과'] != OK:
            ex.append(('재무제표간대사', '', '-', c['검증항목'], f"{c['기준']} vs {c['대사']}", c['기준금액'], c['대사금액'], c['결과']))
    for c in rep.note_checks:
        if c['결과'] not in OK_SET:
            ex.append(('주석풋팅', f"주석{c['주석']} {c['주석명']}", rep.pg(c['페이지']), f"{c['행']} / {c['열']}",
                       f"[{c['유형']}] {c['검증식']}", c['보고금액'], c['계산금액'], c['결과']))
    for c in rep.fs_note_checks:
        if c['결과'] not in OK_SET:
            ex.append(('재무제표-주석대사', c['재무제표'], '-', f"{c['계정과목']} ({c['기간']})", f"참조주석 {c['주석번호']} {c['주석위치']}".strip(),
                       c['재무제표금액_원'], c['주석금액'], c['결과']))
    for c in rep.text_checks:
        if c['결과'] != OK:
            ex.append(('본문수치대사', '', rep.pg(c['페이지']), c['서술금액'], c['문장'], None, None, c['결과']))
    for c in getattr(rep, 'special', []):
        if c['결과'] != OK:
            ex.append(('특수검증', '', str(c['비고']).replace('p.', ''), c['검증항목'], f"{c['기준']} / {c['대사']}", c['기준금액'], c['대사금액'], c['결과']))
    for c in getattr(rep, 'ref_checks', []):
        if c['결과'] in ('불일치', '확인필요'):
            ex.append(('주석참조대사', c['구분'], c['페이지'], c['항목'], f"{c['참조']} → {c['대상']} : {c['근거']}", None, None, c['결과']))
    order = {'불일치': 0, '부호표시 확인': 1, '표기 확인': 2, '단수차이': 3}
    ex.sort(key=lambda e: order.get(e[7], 4))   # 심각도 순 (불일치 → 부호/표기 → 단수차이 → 미발견 등)
    return ex


def compare_consol_separate_amounts(con: Report, sep: Report) -> list:
    """연결 vs 별도 재무제표 본문 동일 계정 금액 비교 (차이는 오류가 아닌 검토포인트)."""
    def key(lbl):
        return re.sub(r'\s|\(.*?\)', '', ROMAN.sub('', lbl))
    out = []
    for code, stmt in (('BS', '재무상태표'), ('IS', '손익계산서'), ('CF', '현금흐름표')):
        smap = {}
        for r in sep.fs_rows.get(code, []):
            if r['cy'] is not None:
                smap.setdefault(key(r['label']), r)
        seen = set()
        for r in con.fs_rows.get(code, []):
            if r['cy'] is None:
                continue
            k = key(r['label'])
            if k in seen:
                continue
            seen.add(k)
            s = smap.get(k)
            if s is None:
                st = '별도에 없음'
            else:
                cy_same, py_same = r['cy'] == s['cy'], (r['py'] or 0) == (s['py'] or 0)
                st = '동일' if cy_same and py_same else ('당기 동일·전기 차이' if cy_same else ('당기 차이·전기 동일' if py_same else '당기·전기 차이'))
            out.append({'stmt': stmt, 'label': r['label'], 'consol_cy': r['cy'], 'sep_cy': s['cy'] if s else None,
                        'diff_cy': (r['cy'] - s['cy']) if s else None, 'consol_py': r['py'],
                        'sep_py': s['py'] if s else None, 'diff_py': ((r['py'] or 0) - (s['py'] or 0)) if s else None,
                        'status': st})
        ckeys = {key(r['label']) for r in con.fs_rows.get(code, []) if r['cy'] is not None}
        for k, s in smap.items():
            if k not in ckeys:
                out.append({'stmt': stmt, 'label': s['label'], 'consol_cy': None, 'sep_cy': s['cy'], 'diff_cy': None,
                            'consol_py': None, 'sep_py': s['py'], 'diff_py': None, 'status': '연결에 없음'})
    return out


# ------------------------------------------------------------------ Excel 시트
def add_excel_sheets(wb, label: str, rep: Report, prefix: str = '') -> None:
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.formatting.rule import CellIsRule, FormulaRule

    HDR_FILL = PatternFill('solid', start_color='1F3864')
    HDR_FONT = Font(name='Arial', bold=True, color='FFFFFF', size=10)
    BODY = Font(name='Arial', size=9)
    THIN = Side(style='thin', color='BFBFBF')
    BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
    NUMFMT = '#,##0;(#,##0);-'
    RED, YEL, GRN = (PatternFill('solid', start_color=c) for c in ('F8CBAD', 'FFF2CC', 'E2EFDA'))
    pg = rep.pg

    def sheet(name, headers, rows, widths, num_cols=(), diff=None, result_col=None, wrap=()):
        ws = wb.create_sheet((prefix + name)[:31])
        ws.append(headers)
        for c in ws[1]:
            c.font, c.fill, c.border = HDR_FONT, HDR_FILL, BORDER
            c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        for i, r in enumerate(rows, start=2):
            vals = list(r)
            if diff:
                dcol, a, b = diff
                vals[dcol - 1] = f'=IF(OR({a}{i}="",{b}{i}=""),"",{a}{i}-{b}{i})'
            ws.append(vals)
            for j, c in enumerate(ws[i], start=1):
                c.font, c.border = BODY, BORDER
                c.alignment = Alignment(vertical='top', wrap_text=j in wrap)
                if j in num_cols:
                    c.number_format = NUMFMT
        for j, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(j)].width = w
        ws.freeze_panes = 'A2'
        ws.auto_filter.ref = ws.dimensions
        if result_col and rows:
            L = get_column_letter(result_col)
            rng = f'{L}2:{L}{len(rows) + 1}'
            ws.conditional_formatting.add(rng, CellIsRule(operator='equal', formula=['"일치"'], fill=GRN))
            ws.conditional_formatting.add(rng, CellIsRule(operator='equal', formula=['"불일치"'], fill=RED))
            ws.conditional_formatting.add(rng, CellIsRule(operator='equal', formula=['"일치(본문서술)"'], fill=GRN))
            ws.conditional_formatting.add(rng, CellIsRule(operator='equal', formula=['"일치(합산)"'], fill=GRN))
            ws.conditional_formatting.add(rng, CellIsRule(operator='equal', formula=['"일치(반올림범위)"'], fill=GRN))
            # '일치(유사 표현)'·'일치(관련 용어)' 등 일치로 시작하는 판정은 초록 (부호표시 확인 대상인 '일치(부호표시)'는 노랑 유지)
            ws.conditional_formatting.add(rng, FormulaRule(formula=[f'AND(LEFT({L}2,2)="일치",{L}2<>"일치(부호표시)")'], fill=GRN))
            ws.conditional_formatting.add(rng, FormulaRule(formula=[f'AND(OR(LEFT({L}2,2)<>"일치",{L}2="일치(부호표시)"),{L}2<>"불일치")'], fill=YEL))
        return ws

    ws = sheet('풋팅요약', ['검증영역', '검증건수', '일치', '단수차이', '불일치', '기타(확인필요)'],
               [(a['area'], a['total'], a['ok'], a['rounding'], a['mismatch'], a['other']) for a in summary_counts(rep)],
               [26, 12, 10, 10, 10, 14])
    n = ws.max_row
    ws.append(['합계'] + [f'=SUM({get_column_letter(j)}2:{get_column_letter(j)}{n})' for j in range(2, 7)])
    for c in ws[ws.max_row]:
        c.font = Font(name='Arial', bold=True, size=9); c.border = BORDER
    ws.append([])
    ws.append([f'대상: {label}   |   재무제표 p.{pg(rep.sections.get("fs_start"))}~  주석 p.{pg(rep.sections.get("notes_start"))}~p.{pg(rep.sections.get("notes_end"))}   |   추출 주석표 {len(rep.note_tables)}개'])
    for t in ['판정: 일치=차이0 / 단수차이=천원표시 |차이|<=max(2,구성항목수) / 불일치=허용범위 초과 / 부호표시 확인=부호반전 시 일치 / 표기 확인·미발견=참조·표기 점검 대상',
              '원 단위 재무제표 본문은 1원 차이도 불일치. 각 상세시트의 차이 열은 수식(보고-재계산)입니다.'] + [f'[오류] {e}' for e in getattr(rep, 'errors', [])]:
        ws.append([t])
        ws.cell(ws.max_row, 1).font = Font(name='Arial', size=9)

    sheet('풋팅예외', ['검증영역', '재무제표/주석', '페이지', '항목', '검증내용', '보고금액', '비교금액', '결과'], exceptions(rep),
          [16, 26, 7, 34, 60, 16, 16, 13], num_cols=(6, 7), result_col=8, wrap=(2, 4, 5))
    # FS풋팅 시트: 재무제표 본문 풋팅 + 재무제표 간 대사(현금 기초·기말, 당기순이익, 자본 연속성 등)를 함께 출력
    fs_rows_x = [(c['구분'], pg(c['페이지']), c['항목'], PERIOD.get(c['기간'], c['기간']), c['검증식'], c['보고금액'], c['계산금액'], None, c['결과'])
                 for c in rep.fs_checks]
    fs_rows_x += [('재무제표 간 대사', '', c['검증항목'], PERIOD.get(c.get('기간'), c.get('기간') or ''), f"{c['기준']} = {c['대사']}",
                   c['기준금액'], c['대사금액'], None, c['결과']) for c in rep.cross_checks]
    sheet('FS풋팅', ['재무제표', '페이지', '항목', '기간/방향', '검증식', '보고금액(원)', '재계산·대사금액(원)', '차이', '결과'],
          fs_rows_x, [14, 7, 34, 9, 46, 18, 18, 14, 10], num_cols=(6, 7, 8), diff=(8, 'F', 'G'), result_col=9, wrap=(1, 3, 5))
    sheet('FS간대사', ['검증항목', '기준', '기준금액(원)', '대사대상', '대사금액(원)', '차이', '결과'],
          [(c['검증항목'], c['기준'], c['기준금액'], c['대사'], c['대사금액'], None, c['결과']) for c in rep.cross_checks],
          [36, 28, 18, 28, 18, 14, 10], num_cols=(3, 5, 6), diff=(6, 'C', 'E'), result_col=7, wrap=(1, 2, 4))
    sheet('주석풋팅', ['주석', '주석명', '표 제목', '표ID', '페이지', '단위', '검증유형', '행(항목)', '열', '검증식', '보고금액', '재계산금액', '차이', '결과'],
          [(c['주석'], c['주석명'], c['표'], c['표ID'], pg(c['페이지']), c['단위'], c['유형'], c['행'], c['열'], c['검증식'],
            c['보고금액'], c['계산금액'], None, c['결과']) for c in rep.note_checks],
          [6, 22, 40, 6, 7, 6, 13, 24, 18, 44, 15, 15, 12, 11], num_cols=(11, 12, 13), diff=(13, 'K', 'L'), result_col=14, wrap=(2, 3, 10))
    sheet('FS-주석대사', ['재무제표', '계정과목', '참조주석', '기간', '재무제표금액(원)', '주석금액(주석단위)', '주석 내 대응위치', '결과'],
          [(c['재무제표'], c['계정과목'], c['주석번호'], c['기간'], c['재무제표금액_원'], c['주석금액'], c['주석위치'], c['결과'])
           for c in rep.fs_note_checks], [14, 30, 14, 7, 19, 16, 60, 10], num_cols=(5, 6), result_col=8, wrap=(2, 7))
    sheet('본문수치대사', ['페이지', '문장', '서술금액', '대응 재무제표 항목', '결과'],
          [(pg(c['페이지']), c['문장'], c['서술금액'], c['대응항목'], c['결과']) for c in rep.text_checks],
          [7, 70, 16, 50, 14], result_col=5, wrap=(2, 4))
    sp = getattr(rep, 'special', [])
    ws = sheet('특수검증', ['검증항목', '기준', '기준금액', '대사대상', '대사금액', '차이', '결과', '비고'],
               [(c['검증항목'], c['기준'], c['기준금액'], c['대사'], c['대사금액'], '', c['결과'], c['비고']) for c in sp],
               [40, 26, 18, 36, 18, 12, 10, 40], num_cols=(3, 5, 6), result_col=7, wrap=(1, 2, 4, 8))
    for i, c in enumerate(sp, start=2):
        if c['차이'] is not None:
            ws.cell(i, 6).value = f'=C{i}-E{i}'
    sheet('주석참조대사', ['구분', '위치', '페이지', '참조한 곳(계정·문장)', '참조 표기', '대상 주석(항목)', '결과', '근거'],
          [(c['구분'], c['위치'], c['페이지'], c['항목'], c['참조'], c['대상'], c['결과'], c['근거'])
           for c in sorted(getattr(rep, 'ref_checks', []), key=lambda c: (c['결과'] != '불일치', c['결과'] != '확인필요'))],
          [16, 22, 7, 46, 20, 40, 14, 56], result_col=7, wrap=(4, 6, 8))
    chk = {}
    for c in rep.note_checks:
        chk.setdefault(c['표ID'], []).append(c['결과'])
    skipped = {(s['주석'], s['표']) for s in rep.skipped}
    rows = []
    for t in rep.note_tables:
        res = chk.get(t['id'], [])
        st = '검증제외(산식표)' if (t['note'], t['title']) in skipped else ('검증완료' if res else '합계/롤포워드 구조 없음')
        rows.append((t['id'], t['note'], t['note_title'], t['title'], pg(t['page']), t['unit'], len(t['rows']), len(t['cols']),
                     len(res), sum(1 for x in res if x != OK), st))
    sheet('추출표목록', ['표ID', '주석', '주석명', '표 제목', '페이지', '단위', '행수', '열수', '검증건수', '예외건수', '상태'], rows,
          [6, 6, 24, 54, 7, 6, 6, 6, 8, 8, 20], wrap=(3, 4))


def add_consol_sep_sheet(wb, rows: list) -> None:
    from openpyxl.styles import Font, PatternFill
    ws = wb.create_sheet('연결vs별도_금액비교')
    ws.append(['재무제표', '계정과목', '연결 당기', '별도 당기', '차이(당기)', '연결 전기', '별도 전기', '차이(전기)', '상태'])
    for c in ws[1]:
        c.font = Font(name='Arial', bold=True, color='FFFFFF'); c.fill = PatternFill('solid', start_color='1F3864')
    for i, r in enumerate(rows, start=2):
        ws.append([r['stmt'], r['label'], r['consol_cy'], r['sep_cy'], f'=IF(OR(C{i}="",D{i}=""),"",C{i}-D{i})',
                   r['consol_py'], r['sep_py'], f'=IF(OR(F{i}="",G{i}=""),"",F{i}-G{i})', r['status']])
        for j in (3, 4, 5, 6, 7, 8):
            ws.cell(i, j).number_format = '#,##0;(#,##0);-'
        for c in ws[i]:
            c.font = Font(name='Arial', size=9)
    for j, w in enumerate([12, 34, 18, 18, 16, 18, 18, 16, 12], start=1):
        ws.column_dimensions[chr(64 + j)].width = w
    ws.freeze_panes = 'A2'


# ------------------------------------------------------------------ 전기 감사보고서 대사
def compare_prior_fs(cur: Report, prior: Report) -> list:
    """당기 보고서의 '전기' 열 = 전기 보고서의 '당기' 열 (재작성·재분류 탐지).
    같은 이름의 계정이 여러 번 나오면 금액이 같은 행끼리 먼저 짝짓고, 이름이 바뀐 계정은 같은 금액(0 제외)으로 짝짓는다."""
    def key(lbl):
        return re.sub(r'\s|\(.*?\)', '', ROMAN.sub('', lbl))
    out = []
    for code, stmt in (('BS', '재무상태표'), ('IS', '손익계산서'), ('CF', '현금흐름표')):
        prows = [r for r in prior.fs_rows.get(code, []) if r['cy'] is not None]
        crows = [r for r in cur.fs_rows.get(code, []) if r['py'] is not None]
        used, pair = set(), {}
        # 1) 같은 이름 + 같은 금액  2) 같은 이름(순서대로)  3) 이름이 달라도 같은 금액(0 아님) = 계정명 변경
        for stage in (1, 2, 3):
            for ci, r in enumerate(crows):
                if ci in pair:
                    continue
                for pi, p in enumerate(prows):
                    if pi in used:
                        continue
                    same_name = key(p['label']) == key(r['label'])
                    same_val = p['cy'] == r['py']
                    if (stage == 1 and same_name and same_val) or (stage == 2 and same_name) or \
                            (stage == 3 and same_val and r['py'] != 0):
                        pair[ci] = (pi, stage); used.add(pi); break
        for ci, r in enumerate(crows):
            if ci in pair:
                pi, stage = pair[ci]
                p = prows[pi]
                if p['cy'] == r['py']:
                    res = '일치' if stage != 3 else f"일치(계정명 변경: 전기 '{p['label']}')"
                else:
                    res = '불일치(재작성·재분류 확인)'
                out.append({'stmt': stmt, 'label': r['label'], 'cur_prior_col': r['py'], 'prior_report_cy': p['cy'], 'result': res})
            else:
                res = '참고(0원 항목 신규 표시)' if r['py'] == 0 else '전기보고서에 없음(계정 신설·명칭변경·재분류 확인)'
                out.append({'stmt': stmt, 'label': r['label'], 'cur_prior_col': r['py'], 'prior_report_cy': None, 'result': res})
        for pi, p in enumerate(prows):
            if pi not in used:
                res = '참고(0원 항목 표시 생략)' if p['cy'] == 0 else '당기보고서에 없음(계정 통합·명칭변경 확인)'
                out.append({'stmt': stmt, 'label': p['label'], 'cur_prior_col': None, 'prior_report_cy': p['cy'], 'result': res})
        _detect_reclass([o for o in out if o['stmt'] == stmt])
    ce = [r for r in cur.sce['rows'] if '말)' in r['label']]
    pe = [r for r in prior.sce['rows'] if '말)' in r['label']]
    if ce and pe:
        for j, nm in enumerate(cur.sce['names']):
            pj = prior.sce['names'].index(nm) if nm in prior.sce['names'] else None
            pv = pe[-1]['vals'][pj] if pj is not None else None
            cv = ce[0]['vals'][j]
            out.append({'stmt': '자본변동표', 'label': f'전기말 {nm}', 'cur_prior_col': cv, 'prior_report_cy': pv,
                        'result': '일치' if pv is not None and pv == cv else ('전기보고서에 없음' if pv is None else '불일치(재작성 확인)')})
    return out


def _detect_reclass(rows: list) -> None:
    """전기 재무제표 대사에서 '불일치' 차이가 한쪽에만 있는 계정(1~3개) 금액과 원 단위까지 같으면 재분류로 판정.
    - 전기보고서에만 있는 계정(예: 선급금)이 당기보고서 계정(기타유동자산)에 통합: 당기 = 전기 + 통합계정
    - 당기보고서에 새로 분리된 계정(예: 기타유동부채): 당기 = 전기 - 분리계정"""
    from itertools import combinations
    pool = [(o, 1, o['prior_report_cy']) for o in rows if o['result'].startswith('당기보고서에 없음') and o['prior_report_cy']]
    pool += [(o, -1, o['cur_prior_col']) for o in rows if o['result'].startswith('전기보고서에 없음') and o['cur_prior_col']]
    taken = set()
    for m in rows:
        if not m['result'].startswith('불일치') or m['cur_prior_col'] is None or m['prior_report_cy'] is None:
            continue
        d = m['cur_prior_col'] - m['prior_report_cy']
        free = [x for x in pool if id(x[0]) not in taken]
        hit = None
        for n in (1, 2, 3):
            hit = next((c for c in combinations(free, n) if abs(sum(s * v for _, s, v in c) - d) < 0.5), None)
            if hit:
                break
        if not hit:
            continue
        desc = []
        for o, s, v in hit:
            taken.add(id(o))
            if s > 0:
                desc.append(f"전기 '{o['label']}' {v:,.0f} 통합")
                o['result'] = f"재분류(당기보고서 '{m['label']}'에 통합)"
            else:
                desc.append(f"'{o['label']}' {v:,.0f} 분리")
                o['result'] = f"재분류(전기보고서 '{m['label']}'에서 분리)"
        m['result'] = '재분류(' + ', '.join(desc) + ' 시 일치 - 재분류 공시 확인)'


def add_prior_sheet(wb, name: str, rows: list) -> None:
    from openpyxl.styles import Font, PatternFill
    from openpyxl.formatting.rule import CellIsRule, FormulaRule
    ws = wb.create_sheet(name[:31])
    ws.append(['재무제표', '계정과목', '당기보고서 전기열', '전기보고서 당기열', '차이', '결과'])
    for c in ws[1]:
        c.font = Font(name='Arial', bold=True, color='FFFFFF'); c.fill = PatternFill('solid', start_color='1F3864')
    for i, r in enumerate(rows, start=2):
        ws.append([r['stmt'], r['label'], r['cur_prior_col'], r['prior_report_cy'],
                   f'=IF(OR(C{i}="",D{i}=""),"",C{i}-D{i})', r['result']])
        for j in (3, 4, 5):
            ws.cell(i, j).number_format = '#,##0;(#,##0);-'
        for c in ws[i]:
            c.font = Font(name='Arial', size=9)
    for col, w in zip('ABCDEF', (12, 34, 20, 20, 16, 34)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = 'A2'
    if rows:
        rng = f'F2:F{len(rows) + 1}'
        ws.conditional_formatting.add(rng, CellIsRule(operator='equal', formula=['"일치"'], fill=PatternFill('solid', start_color='E2EFDA')))
        ws.conditional_formatting.add(rng, FormulaRule(formula=['F2<>"일치"'], fill=PatternFill('solid', start_color='FFF2CC')))


# ------------------------------------------------------------------ 개요 시트 (요약 시트 대체)
NO_CHANGE_FLAG = {'period', 'report_date'}   # 매년 바뀌는 것이 정상인 항목은 음영 제외


def add_overview_sheet(wb, docs: list, sheet_name: str = '개요') -> None:
    """docs: [(label, overview_items, prior_items|None, prior_file|None)]. 전기≠당기면 연한 노란 음영."""
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    ws = wb.create_sheet(sheet_name, 0)
    LIGHT_YEL = PatternFill('solid', start_color='FFF9C4')
    HDR = PatternFill('solid', start_color='1F3864')
    THIN = Side(style='thin', color='BFBFBF')
    B = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
    ws['A1'] = '감사보고서 개요 - 전기 대비 당기'
    ws['A1'].font = Font(name='Arial', bold=True, size=13)
    ws['A2'] = '연한 노란 음영 = 전기 대비 변동 항목 (회계기간·감사보고서일은 매년 바뀌므로 제외)'
    ws['A2'].font = Font(name='Arial', size=9, color='595959')
    r = 4
    for label, cur, prior, prior_file in docs:
        ws.cell(r, 1, f'[{label}]').font = Font(name='Arial', bold=True, size=11)
        src = f'전기: {prior_file}' if prior_file else '전기 감사보고서 미제공 → 당기 보고서에 함께 기재된 전기값만 표시'
        ws.cell(r, 3, src).font = Font(name='Arial', size=9, color='595959')
        r += 1
        for j, h in enumerate(['항목', '전기', '당기', '전기 대비'], start=1):
            c = ws.cell(r, j, h)
            c.font, c.fill, c.border = Font(name='Arial', bold=True, color='FFFFFF', size=10), HDR, B
            c.alignment = Alignment(horizontal='center')
        r += 1
        pmap = {i['key']: i['value'] for i in (prior or [])}
        for it in cur:
            pv = pmap.get(it['key']) if prior else it.get('prior_in_report')
            if pv is None:
                pv_disp, chg = ('-' if prior else '전기 보고서 미제공'), ''
            else:
                pv_disp = pv
                if it['key'] in NO_CHANGE_FLAG:
                    chg = '기간 경과(정상)'
                elif 'XBRL에 없음' in str(pv) or 'XBRL에 없음' in str(it['value']):
                    chg = '비교불가(XBRL)'
                else:
                    chg = '변동' if str(pv).strip() != str(it['value']).strip() else '동일'
            vals = [it['label'], pv_disp, it['value'], chg]
            for j, v in enumerate(vals, start=1):
                c = ws.cell(r, j, v)
                c.font, c.border = Font(name='Arial', size=10), B
                c.alignment = Alignment(wrap_text=True, vertical='top')
                if chg == '변동' and j >= 2:
                    c.fill = LIGHT_YEL
            r += 1
        r += 1
    for col, w in zip('ABCD', (34, 52, 52, 14)):
        ws.column_dimensions[col].width = w
