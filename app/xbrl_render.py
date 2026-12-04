"""DART 원문 XBRL(zip) → 감사보고서 PDF와 같은 모양의 '가상 페이지'.

XBRL 인스턴스 값 + 표시 링크베이스(pre, 항목 순서·들여쓰기·표시 라벨) + 한글 라벨로
  - 재무상태표 / 포괄손익계산서 / 자본변동표 / 현금흐름표 (연결 또는 별도)
  - 주석 표 (D8xxxxx 역할: 축의 구성요소 × 기간 = 열, 항목 = 행)
을 표로 재구성하고, doc_sources.Layout 으로 조판해 풋팅 엔진에 그대로 넣는다.
XBRL에는 감사보고서 본문(의견 문단·KAM)과 주석 서술문이 없으므로, 의견·감사인은
dart-gcd 일반정보(감사의견·감사인명)에서 표지 문구만 만들어 준다.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import date, timedelta

from .rules.xbrl_loader import resolve_xbrl_source

XL = '{http://www.w3.org/1999/xlink}'
LINK = '{http://www.xbrl.org/2003/linkbase}'
XBRLI = '{http://www.xbrl.org/2003/instance}'
XBRLDI = '{http://xbrl.org/2006/xbrldi}'
KIND_AXIS = 'ifrs-full_ConsolidatedAndSeparateFinancialStatementsAxis'
KIND_MEMBER = {'consolidated': 'ifrs-full_ConsolidatedMember', 'separate': 'ifrs-full_SeparateMember'}
EQUITY_AXIS = 'ifrs-full_ComponentsOfEquityAxis'
NEG_ROLES = ('negated',)


def _cid(href: str) -> str:
    return href.split('#', 1)[-1]


def _qid(qname: str) -> str:
    return qname.replace(':', '_', 1)


class XbrlDoc:
    def __init__(self, path: str):
        f = resolve_xbrl_source(path)
        self.files = f
        self.labels = self._labels(f['label_ko'])
        self.roles = self._role_defs(f['schema'])
        self.pre = self._presentation(f['presentation'])
        self.ctx = self._contexts(f['instance'])
        self.facts, self.text_facts = self._facts(f['instance'])

    # -------------------------------------------------------------- linkbases
    @staticmethod
    def _labels(path):
        root = ET.parse(path).getroot()
        out = defaultdict(dict)
        for lk in root.iter(LINK + 'labelLink'):
            locs = {l.get(XL + 'label'): _cid(l.get(XL + 'href')) for l in lk.iter(LINK + 'loc')}
            res = {r.get(XL + 'label'): (r.get(XL + 'role'), (r.text or '').strip()) for r in lk.iter(LINK + 'label')}
            for a in lk.iter(LINK + 'labelArc'):
                c = locs.get(a.get(XL + 'from'))
                r = res.get(a.get(XL + 'to'))
                if c and r:
                    out[c][r[0].rsplit('/', 1)[-1]] = r[1]
        return out

    @staticmethod
    def _role_defs(path):
        txt = open(path, encoding='utf-8').read()
        return {m.group(1): m.group(2).strip() for m in
                re.finditer(r'roleURI="([^"]+)"[^>]*>\s*<link:definition>([^<]*)</link:definition>', txt)}

    @staticmethod
    def _presentation(path):
        root = ET.parse(path).getroot()
        out = {}
        for pl in root.iter(LINK + 'presentationLink'):
            role = pl.get(XL + 'role')
            locs = {l.get(XL + 'label'): _cid(l.get(XL + 'href')) for l in pl.iter(LINK + 'loc')}
            ch = defaultdict(list)
            kids = set()
            for a in pl.iter(LINK + 'presentationArc'):
                p, c = locs.get(a.get(XL + 'from')), locs.get(a.get(XL + 'to'))
                if not p or not c:
                    continue
                ch[p].append((float(a.get('order') or 0), c, (a.get('preferredLabel') or '').rsplit('/', 1)[-1]))
                kids.add(c)
            for k in ch:
                ch[k].sort()
            roots = [p for p in ch if p not in kids]
            out[role] = (roots, ch)
        return out

    @staticmethod
    def _contexts(path):
        out = {}
        for ev, el in ET.iterparse(path, events=('end',)):
            if el.tag != XBRLI + 'context':
                continue
            per = el.find(XBRLI + 'period')
            inst = per.findtext(XBRLI + 'instant')
            st, en = per.findtext(XBRLI + 'startDate'), per.findtext(XBRLI + 'endDate')
            dims = {}
            for m in el.iter(XBRLDI + 'explicitMember'):
                dims[_qid(m.get('dimension'))] = _qid((m.text or '').strip())
            for m in el.iter(XBRLDI + 'typedMember'):
                dims[_qid(m.get('dimension'))] = 'typed:' + ''.join(m.itertext()).strip()
            out[el.get('id')] = {'instant': inst, 'start': st, 'end': en, 'dims': dims}
            el.clear()
        return out

    @staticmethod
    def _facts(path):
        """숫자 값(unitRef 있음)과 문자 값을 나눠 {태그: {context: 값}}."""
        num, txt = defaultdict(dict), defaultdict(dict)
        for ev, el in ET.iterparse(path, events=('end',)):
            c = el.get('contextRef')
            if c:
                (num if el.get('unitRef') is not None else txt)[el.tag][c] = (el.text or '').strip()
            if el.tag in (XBRLI + 'context', XBRLI + 'unit') or c:
                el.clear()
        return num, txt

    # -------------------------------------------------------------- helpers
    def label(self, cid, pref=''):
        lb = self.labels.get(cid, {})
        s = lb.get(pref) or lb.get('label') or cid.split('_', 1)[-1]
        return re.sub(r'\s*\[(abstract|개요|구성요소|member|축|axis|table|표|line items|항목)\]\s*$', '', s, flags=re.I).strip()


def _bind_prefixes(doc: XbrlDoc):
    """iterparse 결과의 '{ns}Local' 태그를 'prefix_Local'(라벨·표시 링크베이스의 id 형식)로 바꾼다."""
    txt = open(doc.files['instance'], encoding='utf-8').read(20000)
    nsmap = {ns: p for p, ns in re.findall(r'xmlns:([\w\-]+)="([^"]+)"', txt)}
    for store in (doc.facts, doc.text_facts):
        new = {}
        for tag, vals in store.items():
            if tag.startswith('{'):
                ns, local = tag[1:].split('}')
                p = nsmap.get(ns)
                if p:
                    new[f'{p}_{local}'] = vals
                    continue
            new[tag] = vals
        store.clear(); store.update(new)


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _d(s):
    return date.fromisoformat(s)


def _fmt(v, scale=1):
    if v is None:
        return ''
    x = v / scale
    if scale > 1:
        x = round(x)        # 천원 표시: 원 단위 정밀값(재무제표 연결 값)도 반올림해 표시 (PDF 주석과 같은 방식)
    if abs(x - round(x)) > 1e-6:
        s = f'{abs(x):,.2f}'
    else:
        s = f'{abs(round(x)):,.0f}'
    if round(x) == 0 and abs(x) < 0.5:
        return '-'
    return f'({s})' if x < 0 else s


class Renderer:
    def __init__(self, path: str, kind: str):
        self.doc = XbrlDoc(path)
        _bind_prefixes(self.doc)
        self.kind = kind
        self.member = KIND_MEMBER[kind]
        self._periods()
        self.note_refs = self._note_refs()

    # -------------------------------------------------------------- 기간
    def _periods(self):
        ends = [c['instant'] or c['end'] for c in self.doc.ctx.values() if c['instant'] or c['end']]
        self.cur_end = max(ends)
        durs = [(c['start'], c['end']) for c in self.doc.ctx.values() if c['start'] and c['end'] == self.cur_end]
        # 당기 = 당기말로 끝나는 기간 중 가장 긴 것(누적), 전기 = 당기 시작 전날로 끝나는 같은 길이 기간
        self.cur_start = min(s for s, _ in durs) if durs else None
        self.prior_end = (_d(self.cur_start) - timedelta(days=1)).isoformat() if self.cur_start else None
        pd = [(c['start'], c['end']) for c in self.doc.ctx.values() if c['start'] and c['end'] == self.prior_end]
        self.prior_start = min(s for s, _ in pd) if pd else None
        self.pp_end = (_d(self.prior_start) - timedelta(days=1)).isoformat() if self.prior_start else None
        ords = sorted({int(float(v)) for v in self.doc.facts.get('dart-gcd_DocumentOrdinalYearNumberofFiscalYear', {}).values()
                       if _num(v)}, reverse=True)
        self.term = ords[0] if ords else None

    def _val(self, cid, period, dims=None):
        """period: ('i', date) 시점 / ('d', start, end) 기간. dims: 연결·별도 축 외 추가 차원."""
        want = {KIND_AXIS: self.member}
        want.update(dims or {})
        for ctxid, v in self.doc.facts.get(cid, {}).items():
            c = self.doc.ctx.get(ctxid)
            if not c:
                continue
            if period[0] == 'i' and c['instant'] != period[1]:
                continue
            if period[0] == 'd' and (c['start'], c['end']) != (period[1], period[2]):
                continue
            d = dict(c['dims'])
            if KIND_AXIS not in d:   # 연결·별도 축이 없는 값(별도만 공시하는 회사 등)
                d[KIND_AXIS] = self.member
            if d == want:
                return _num(v)
        return None

    # -------------------------------------------------------------- 역할
    def roles(self):
        """(코드, 정의, roleURI) - 이 보고서 종류(연결/별도)에 해당하는 역할만, 코드 순."""
        out = []
        for uri in self.doc.pre:
            m = re.search(r'role-(D\d{6})', uri)
            if not m:
                continue
            code = m.group(1)
            dfn = self.doc.roles.get(uri, '')
            is_sep = code.endswith('5')   # DART 역할코드: 끝자리 0 = 연결, 5 = 별도
            if (self.kind == 'separate') != is_sep:
                continue
            out.append((code, dfn, uri))
        return sorted(out)

    def _walk(self, ch, node, depth, out, pref=''):
        out.append((node, depth, pref))
        for _, c, pl in ch.get(node, []):
            self._walk(ch, c, depth + 1, out, pl)

    @staticmethod
    def _struct(cid):
        return bool(re.search(r'(Abstract|Table|Axis|Member|Domain|LineItems)$', cid))

    # -------------------------------------------------------------- 재무제표
    def statement_tables(self, lay):
        roles = self.roles()
        pre = '연결' if self.kind == 'consolidated' else ''
        T = self.term
        hdr_c = f'제 {T} (당) 기' if T else '당기'
        hdr_p = f'제 {T - 1} (전) 기' if T else '전기'
        for code, dfn, uri in roles:
            n = int(code[1])
            if n == 2:
                title, inst = f'{pre}재무상태표', True
            elif n in (3, 4):
                title, inst = f'{pre}포괄손익계산서', False
            elif n == 5:
                title, inst = f'{pre}현금흐름표', False
            elif n == 6:
                lay.page_break()
                lay.text(' '.join(f'{pre}자본변동표'), 'CENTER')
                self._sce(lay, uri)
                continue
            else:
                continue
            roots, ch = self.doc.pre[uri]
            seq = []
            for r in roots:
                self._walk(ch, r, 0, seq)
            lay.page_break()
            lay.text(' '.join(title), 'CENTER')
            lay.text('(단위: 원)', 'RIGHT')
            rows = [[_c('과 목', th=True), _c('주석', th=True), _c(hdr_c + ('말' if inst else ''), th=True),
                     _c(hdr_p + ('말' if inst else ''), th=True)]]
            numbering = self._cf_numbering(seq) if n == 5 else {}
            pc = ('i', self.cur_end) if inst else ('d', self.cur_start, self.cur_end)
            pp = ('i', self.prior_end) if inst else ('d', self.prior_start, self.prior_end)
            for cid, depth, pl in seq:
                if self._struct(cid) and not cid.endswith('Abstract'):
                    continue
                vc, vp = self._val(cid, pc), self._val(cid, pp)
                if n == 5 and pl.startswith('periodStart'):
                    vc, vp = self._val(cid, ('i', self.prior_end)), self._val(cid, ('i', self.pp_end))
                elif n == 5 and pl.startswith('periodEnd'):
                    vc, vp = self._val(cid, ('i', self.cur_end)), self._val(cid, ('i', self.prior_end))
                if cid.endswith('Abstract'):
                    if depth < 1:
                        continue
                    lab = self.doc.label(cid, pl)
                    rows.append([_c('  ' * max(0, depth - 2) + lab), _c(''), _c(''), _c('')])
                    continue
                if vc is None and vp is None:
                    continue
                if 'negated' in pl:
                    vc = -vc if vc is not None else None
                    vp = -vp if vp is not None else None
                lab = numbering.get(cid, '') + self.doc.label(cid, _plain_role(pl))
                rows.append([_c('  ' * max(0, depth - 2) + lab), _c(self.note_refs.get(cid, ''), 'CENTER'),
                             _c(_fmt(vc), 'RIGHT'), _c(_fmt(vp), 'RIGHT')])
            lay.table(rows, [300, 70, 160, 160])

    def _post_members(self, ch, axis):
        """축의 구성요소를 '하위 먼저, 상위(소계) 나중' 순서로 (자본금·…·지배지분 합계·비지배·총계)."""
        out = []

        def post(n):
            for _, c, _pl in ch.get(n, []):
                post(c)
            if n != axis:
                out.append(n)
        post(axis)
        return out

    ROMANS = ['I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X', 'XI', 'XII']

    def _cf_numbering(self, seq):
        """현금흐름표: PDF처럼 최상위 항목 I./II./…, 그 아래 항목 1./2./… 번호를 붙인다(풋팅 엔진의 계층 인식용)."""
        out, r, k = {}, 0, 0
        for cid, depth, pl in seq:
            if self._struct(cid):
                continue
            if depth == 1:
                out[cid] = f'{self.ROMANS[min(r, 11)]}. '; r += 1; k = 0
            elif depth == 2:
                k += 1; out[cid] = f'{k}. '
        return out

    def _note_refs(self):
        """재무제표 계정 → 그 계정이 나오는 주석 번호들 (PDF '주석' 열 대용)."""
        refs = defaultdict(set)
        for code, dfn, uri in self.roles():
            if not code.startswith('D8'):
                continue
            ko = re.sub(r'^\[D\d+\]\s*', '', (dfn.split('|')[0] if dfn else '')).strip()
            m = re.match(r'^(\d+)', ko)
            if not m:
                continue
            roots, ch = self.doc.pre[uri]
            seq = []
            for x in roots:
                self._walk(ch, x, 0, seq)
            for cid, _d2, _pl in seq:
                if not self._struct(cid):
                    refs[cid].add(int(m.group(1)))
        return {c: ','.join(str(x) for x in sorted(v)) for c, v in refs.items()}

    def _sce(self, lay, uri):
        roots, ch = self.doc.pre[uri]
        seq = []
        for r in roots:
            self._walk(ch, r, 0, seq)
        members = self._post_members(ch, EQUITY_AXIS) if EQUITY_AXIS in ch else []
        items = [(cid, pl) for cid, depth, pl in seq if not self._struct(cid)]

        def mdims(m):
            return {} if m.endswith('Domain') else {EQUITY_AXIS: m}   # 도메인(총계) 값은 축 없이 태깅

        def val(cid, per, m):
            return self._val(cid, per, mdims(m))
        cols = [m for m in members if any(val(cid, ('d', self.cur_start, self.cur_end), m) is not None or
                                          val(cid, ('i', self.cur_end), m) is not None for cid, _ in items)]
        if not cols:
            return
        lay.text('(단위: 원)', 'RIGHT')
        hdr = [_c('구 분', th=True)]
        for m in cols:
            if m.endswith('Domain'):
                nm = '총 계'
            elif any(c.endswith('Member') for _, c, _pl in ch.get(m, [])):
                nm = '소 계'      # 하위 구성요소가 있는 구성요소(지배기업 소유주지분) = 소계 열
            else:
                nm = self.doc.label(m)
            hdr.append(_c(nm, th=True))
        rows = [hdr]
        eq = next((cid for cid, pl in items if pl.startswith('periodEnd')), 'ifrs-full_Equity')
        opening = next((cid for cid, pl in items if cid.endswith('EquityAtBeginningOfPeriod')), None)
        for (s_, e_, t0, t1, base) in ((self.prior_start, self.prior_end, '전기초', '전기말', self.pp_end),
                                       (self.cur_start, self.cur_end, '당기초', '당기말', self.prior_end)):
            vals = [val(eq, ('i', base), m) for m in cols]
            if opening and all(v is None for v in vals):
                vals = [val(opening, ('d', s_, e_), m) for m in cols]
            rows.append([_c(f"{_d(s_):%Y.%m.%d} ({t0})")] + [_c(_fmt(v), 'RIGHT') for v in vals])
            for cid, pl in items:
                if pl.startswith('period') or cid == opening or cid == eq:
                    continue
                vs = [val(cid, ('d', s_, e_), m) for m in cols]
                if all(v is None for v in vs):
                    continue
                sg = -1 if 'negated' in pl else 1
                rows.append([_c(self.doc.label(cid, _plain_role(pl)))] +
                            [_c(_fmt(sg * v) if v is not None else '', 'RIGHT') for v in vs])
            vals = [val(eq, ('i', e_), m) for m in cols]
            rows.append([_c(f"{_d(e_):%Y.%m.%d} ({t1})")] + [_c(_fmt(v), 'RIGHT') for v in vals])
        lay.table(rows, [260] + [110] * len(cols))

    # -------------------------------------------------------------- 주석
    def note_tables(self, lay):
        lay.page_break()
        lay.text('주석')
        notes = []
        for code, dfn, uri in self.roles():
            if not code.startswith('D8'):
                continue
            ko = re.sub(r'^\[D\d+\]\s*', '', (dfn.split('|')[0] if dfn else '')).strip()
            ko = re.sub(r'\s*-\s*(연결|별도)\s*$', '', ko)
            m = re.match(r'^(\d+)(?:-(\d+))?\.\s*(.*)$', ko)
            if m:
                notes.append(((int(m.group(1)), int(m.group(2) or 0)), m.group(3), uri))
            else:
                roots, _ = self.doc.pre[uri]
                notes.append(((900 + len(notes), 0), ko or (self.doc.label(roots[0]) if roots else code), uri))
        notes.sort()
        last_no, sub_k = None, 0
        for (no, sub), title, uri in notes:
            roots, ch = self.doc.pre[uri]
            tabs = []
            for r in roots:
                self._collect_tables(ch, r, tabs)
            rendered = [t for t in (self._note_table(tb) for tb in tabs) if t]
            if not rendered:
                continue
            if no != last_no:
                lay.text(f'{no}. {title}' if no < 900 else f'{title}')
                last_no, sub_k = no, 0
            for ttl, unit, rows, widths in rendered:
                sub_k += 1
                lay.text(f'({sub_k}) {title if sub else ttl}')
                lay.text(f'(단위: {unit})', 'RIGHT')
                lay.table(rows, widths)

    def _collect_tables(self, ch, node, out):
        """[표(Table) 축 + 항목(LineItems)] 묶음 찾기. DART는 Table과 LineItems가 같은 Abstract 아래 형제로 오기도 한다."""
        kids = [c for _, c, _pl in ch.get(node, [])]
        tables = [c for c in kids if c.endswith('Table')]
        lis = [c for c in kids if c.endswith('LineItems')]
        if node.endswith('Table'):
            lis += [c for c in kids if c.endswith('LineItems')]
            tables = [node]
        if lis:
            axes = []
            for t in tables:
                for _, c, _pl in ch.get(t, []):
                    if c.endswith('Axis') and c != KIND_AXIS and c not in [a for a, _ in axes]:
                        seq = []
                        self._walk(ch, c, 0, seq)
                        axes.append((c, [m for m, d, _ in seq[1:] if m.endswith('Member') or m.endswith('Domain')]))
            for li in lis:
                seq = []
                self._walk(ch, li, 0, seq)
                out.append((li, axes, [(m, d, pl) for m, d, pl in seq[1:]]))
            return
        for c in kids:
            if not c.endswith('Table'):
                self._collect_tables(ch, c, out)

    def _note_table(self, tb):
        """주석 표 1개: 기간 × 축 구성요소 = 열, 항목 = 행. 구성요소가 많고 항목이 적으면(차입처·건물·특수관계자 별)
        PDF처럼 구성요소를 행으로 돌린다."""
        node, axes, items = tb
        axes = [(a, m) for a, m in axes if a != KIND_AXIS]
        # 같은 계정이 '기초'와 '기말' 두 행에 쓰이므로(preferredLabel만 다름) 값은 계정이 아니라 '행' 단위로 모은다
        items = [(i, c, d, pl) for i, (c, d, pl) in enumerate(items)]
        rowsrc = [(i, c, pl) for i, c, d, pl in items if not self._struct(c)]
        if not rowsrc:
            return None
        axis_ids = {a for a, _ in axes}
        cells = defaultdict(dict)
        rollf = any(pl.startswith(('periodStart', 'periodEnd')) for _, _, pl in rowsrc)
        for i, c, pl in rowsrc:
            for ctxid, v in self.doc.facts.get(c, {}).items():
                x = self.doc.ctx.get(ctxid)
                val = _num(v)
                if not x or val is None:
                    continue
                d = dict(x['dims'])
                if d.pop(KIND_AXIS, self.member) != self.member or set(d) - axis_ids:
                    continue
                per = ('i', x['instant']) if x['instant'] else ('d', x['start'], x['end'])
                if rollf and per[0] == 'i' and pl.startswith(('periodStart', 'periodEnd')):
                    # 변동표의 기초·기말 행: 시점 값을 해당 기간 열(당기/전기)에 놓는다
                    st = pl.startswith('periodStart')
                    pname = {(True, self.prior_end): '당기', (True, self.pp_end): '전기',
                             (False, self.cur_end): '당기', (False, self.prior_end): '전기'}.get((st, per[1]))
                elif rollf and per[0] == 'i':
                    pname = {self.cur_end: '당기', self.prior_end: '전기'}.get(per[1])   # 변동표 열은 기간(당기/전기) 기준
                else:
                    pname = self._pname(per)
                if pname is None or pname == '전전기말':
                    continue
                # '공시금액(ReportedAmount)' 구성요소는 기본값(축 없음)과 같은 열로 본다
                mem = tuple('' if (d.get(a, '') or '').endswith('ReportedAmountMember') else d.get(a, '') for a, _ in axes)
                cells[i].setdefault((pname, mem), val)
        if not cells:
            return None
        # 구성요소가 하나뿐인 축은 기본(축 없음) 열과 합친다 (값이 겹치면 같을 때만) → PDF처럼 기간당 한 열
        for ai, (a, _ms) in enumerate(axes):
            present = {k[1][ai] for c in cells for k in cells[c] if k[1][ai]}
            if len(present) != 1:
                continue
            ok = True
            merged = {}
            for c, vals in cells.items():
                nv = {}
                for (p_, mm), v in vals.items():
                    nk = (p_, mm[:ai] + ('',) + mm[ai + 1:])
                    if nk in nv and abs(nv[nk] - v) > 0.5:
                        ok = False
                    nv[nk] = v
                merged[c] = nv
            if ok:
                cells = defaultdict(dict, merged)
        # 축이 있는 표에서 '축 없음' 값이 구성요소들과 규모가 전혀 다르면 다른 표(재무상태표 총계 등)의 값이 섞인 것 → 제외
        if axes:
            for i, vals in cells.items():
                for p_ in {k[0] for k in vals}:
                    dflt = (p_, tuple('' for _ in axes))
                    mems = [v for (pp, mm), v in vals.items() if pp == p_ and any(mm)]
                    # 구성요소 합보다 훨씬 큰 '축 없음' 값(예: 수준3 변동표에 섞인 부채총계)만 제외
                    if dflt in vals and mems and abs(vals[dflt]) > 5 * sum(abs(v) for v in mems):
                        del vals[dflt]
        order_m = {a: {m: i for i, m in enumerate(ms)} for a, ms in axes}
        pord = {'당기말': 0, '당기': 0, '전기말': 1, '전기': 1}
        mem_keys = sorted({k[1] for c in cells for k in cells[c]},
                          key=lambda mm: tuple(order_m[a].get(m, 999) if m else -1 for (a, _), m in zip(axes, mm)))
        periods = sorted({k[0] for c in cells for k in cells[c]}, key=lambda p: pord.get(p, 9))
        # 단위: 항목 대부분이 천원 단위(decimals=-3, 1,000 배수)면 천원
        allv = [v for c in cells for v in cells[c].values() if abs(v) >= 1000]
        k1000 = sum(1 for v in allv if abs(v) % 1000 == 0)
        scale = 1000 if allv and k1000 >= len(allv) * 0.6 else 1
        unit = '천원' if scale == 1000 else '원'
        memname = lambda mm: ' '.join(self.doc.label(m) for m in mm if m)
        used = [(i, c, depth, pl) for i, c, depth, pl in items if not self._struct(c) and cells.get(i)]
        transpose = len([m for m in mem_keys if any(m)]) > 3 and len(used) <= 4
        rows = []
        if transpose:
            keys = [(p, i) for p in periods for i, _, _, _ in used]
            rows.append([_c('구 분', th=True)] + [_c(f"{p} {self.doc.label(c, _plain_role(pl))}", th=True)
                                                  for p in periods for _, c, _, pl in used])
            for mm in mem_keys:
                vals = []
                for p, i in keys:
                    v = cells[i].get((p, mm))
                    sg = -1 if 'negated' in next(pl for ii, _, _, pl in used if ii == i) else 1
                    vals.append(_c(_fmt(sg * v, scale) if v is not None else '', 'RIGHT'))
                if not any(x['text'] for x in vals):
                    continue
                rows.append([_c(memname(mm) or '합계')] + vals)
            ncol = len(keys)
        else:
            keys = [(p, mm) for p in periods for mm in mem_keys if any((p, mm) in cells[c] for c in cells)]
            if len(keys) > 16:
                keys = keys[:16]
            rows.append([_c('구 분', th=True)] + [_c(' '.join(x for x in (p, memname(mm)) if x), th=True) for p, mm in keys])
            for i, c, depth, pl in items:
                if self._struct(c):
                    if c.endswith('Abstract') and depth > 1:
                        rows.append([_c('  ' * (depth - 1) + self.doc.label(c))] + [_c('')] * len(keys))
                    continue
                vals = cells.get(i, {})
                if not vals:
                    continue
                sg = -1 if 'negated' in pl else 1
                rows.append([_c('  ' * max(0, depth - 1) + self.doc.label(c, _plain_role(pl)))] +
                            [_c(_fmt(sg * vals[k], scale) if k in vals else '', 'RIGHT') for k in keys])
            ncol = len(keys)
        if len(rows) <= 1:
            return None
        title = self.doc.label(node).replace('항목', '').strip()
        return title, unit, rows, [240] + [100] * ncol

    def _pname(self, per):
        if per[0] == 'i':
            return {self.cur_end: '당기말', self.prior_end: '전기말', self.pp_end: '전전기말'}.get(per[1])
        if (per[1], per[2]) == (self.cur_start, self.cur_end):
            return '당기'
        if (per[1], per[2]) == (self.prior_start, self.prior_end):
            return '전기'
        return None

    # -------------------------------------------------------------- 표지(감사의견 등 일반정보)
    def general_info(self) -> dict:
        """DART 일반정보(dart-gcd)에서 당기 보고서의 회사명·감사인·감사의견·감사보고서일."""
        key = 'Consolidated' if self.kind == 'consolidated' else 'Separated'
        g = self.doc.text_facts

        def cur(k):
            vals = g.get(f'dart-gcd_{k}', {})
            items = sorted(vals.items(), key=lambda cv: (not re.search(r'[가-힣]', cv[1] or '')))   # 한글 값 우선
            for cid, v in items:
                if 'Current' in cid:
                    return v
            return items[0][1] if items else ''
        name = cur('EntityRegistrantName')
        return {'entity': (name + ('와 그 종속기업' if self.kind == 'consolidated' and name else '')) or '',
                'auditor': cur(f'{key}AuditorName'), 'opinion': cur(f'{key}AuditOpinion'),
                'report_date': cur(f'{key}AuditReportDate'), 'audit_type': cur(f'{key}AuditType')}

    def cover(self, lay):
        g = self.doc.text_facts
        pick = lambda k: next(iter(g.get(f'dart-gcd_{k}', {}).values()), '')
        key = 'Consolidated' if self.kind == 'consolidated' else 'Separated'
        lay.text(('연 결 ' if self.kind == 'consolidated' else '') + '재 무 제 표 에 대 한 감 사 보 고 서 (XBRL)', 'CENTER')
        if self.term and self.cur_start:
            s, e = _d(self.cur_start), _d(self.cur_end)
            ps, pe = _d(self.prior_start), _d(self.prior_end)
            lay.text(f'제 {self.term} (당) 기 {s.year}년 {s.month:02d}월 {s.day:02d}일 부터 {e.year}년 {e.month:02d}월 {e.day:02d}일 까지')
            lay.text(f'제 {self.term - 1} (전) 기 {ps.year}년 {ps.month:02d}월 {ps.day:02d}일 부터 {pe.year}년 {pe.month:02d}월 {pe.day:02d}일 까지')
        aud = self._gcd_text(f'{key}AuditorName')
        op = self._gcd_text(f'{key}AuditOpinion')
        if aud:
            lay.text(f'감사인: {aud}')
        if op:
            lay.text(f'감사의견: {op}')

    def _gcd_text(self, k):
        vals = self.doc.text_facts.get(f'dart-gcd_{k}', {})
        for cid, v in vals.items():
            c = self.doc.ctx.get(cid, {})
            if v and re.search(r'[가-힣]', v):
                return v
        return next(iter(vals.values()), '')


def _plain_role(pl: str) -> str:
    """'negatedTotalLabel' → 'totalLabel' 처럼 부호 표시 라벨 역할을 원래 라벨 역할로."""
    if not pl:
        return ''
    p = pl.replace('negated', '')
    return p[0].lower() + p[1:] if p else ''


def _c(text, align='', th=False, colspan=1):
    return {'text': text, 'colspan': colspan, 'rowspan': 1, 'align': align, 'th': th}


def pages_from_zip(path: str, kind: str = 'consolidated') -> list:
    from .doc_sources import Layout
    r = Renderer(path, kind)
    lay = Layout()
    r.cover(lay)
    lay.page_break()
    r.statement_tables(lay)
    r.note_tables(lay)
    pages = [p for p in lay.pages if p['lines']]
    for p in pages:
        p['src'] = 'xbrl'     # 주석 번호가 1번부터 연속되지 않아도(XBRL에 태깅된 주석만 있음) 주석 제목으로 인정
    return pages
