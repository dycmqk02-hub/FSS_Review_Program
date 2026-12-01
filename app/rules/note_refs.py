"""주석 번호 참조(Refer) 대사 - 당기 보고서 한 권 안에서.

감사보고서 전체에서 '주석'이 가리키는 번호를 찾아 실제 주석과 맞는지 본다.
  1) 재무제표 → 주석: 재무제표 '주석' 열(23,24,26) 또는 계정명 안 '(주석 4)' → 그 주석에 해당 계정이 나오는지.
  2) 감사보고서 본문(의견·핵심감사사항 등) → 주석: '주석 22의 (6)' → 주석 22에 (6) 항목이 있고 내용이 맞는지.
  3) 주석 → 주석: 주석 2의 '주석 3의 (6) 비금융자산의 손상' → 주석 3 (6)의 제목과 맞는지.

판정
  일치                        : 대상 주석(·항목)이 있고 계정명/제목/금액/용어가 대상에서 확인됨
  일치(유사 표현)              : 계정명 일부(현금및현금성자산 → '현금성자산')나 주석 제목으로 확인
  확인필요                     : 대상은 있으나 내용이 자동으로 확인되지 않음 - 원문으로 확인
  불일치                       : 참조한 주석 번호나 항목 번호가 보고서에 없음
"""
from __future__ import annotations

import re

from .audit_footing import ROMAN

# 주석 22의 (6) / 주석22(2) / 주석 3.(6) / 주석 2.3 / (주석 4, 23 참조) / 주석 4 및 23
REF = re.compile(r'주\s?석\s*(\d{1,2})(?!\d|,\d{3})'
                 r'(?:\s*[.\-]\s*(\d{1,2})(?!\d))?'
                 r'(?:\s*(?:의|번)?\s*[.]?\s*[(（]\s*(\d{1,2})\s*[)）])?'
                 r'(?:\s*의?\s*(\d{1,2})\))?')
MORE = re.compile(r'^\s*(?:,|및|과|와|/|~)\s*(?:주\s?석\s*)?(\d{1,2})(?!\d|,\d{3}|%|\s*(?:개|년|월|일|원|%|억|천|백|\.\d))'
                  r'(?:\s*(?:의|번)?\s*[(（]\s*(\d{1,2})\s*[)）])?')
SUB = re.compile(r'^[(（]\s*(\d{1,2})\s*[)）]\s*(.*)')
SUBSUB = re.compile(r'^(\d{1,2})\)\s*(.*)')
STOP = {'당기', '전기', '연결', '회사', '연결회사', '관련', '내용', '현재', '기술', '다음', '해당', '금액', '항목', '주석',
        '재무제표', '연결재무제표', '사항', '경우', '대한', '따라', '있습니다', '같습니다', '합니다', '참조', '설명',
        '하였습니다', '되어', '있는', '같이', '바와'}


def _n(s: str) -> str:
    return re.sub(r'\s+', '', s or '')


def _label_core(lbl: str) -> str:
    s = ROMAN.sub('', lbl or '')
    s = re.sub(r'^\s*(\(\d+\)|\d+\.|[가-하]\.|[①-⑳])\s*', '', s)
    s = re.sub(r'\(?주\s?석\s*[\d,\s및]+\)?', '', s)
    s = re.sub(r'\(\*\d*\)|\*\d*', '', s)
    s = re.sub(r'\(.*?\)', '', s)
    return _n(s)


def _lcs(a: str, b: str) -> int:
    """a의 부분문자열 중 b에 들어 있는 가장 긴 것의 길이 (짧은 문자열용)."""
    best = 0
    for i in range(len(a)):
        for j in range(i + best + 1, len(a) + 1):
            if a[i:j] in b:
                best = j - i
            else:
                break
    return best


def _words(s: str) -> set:
    return {w for w in re.findall(r'[가-힣A-Za-z]{2,}', s or '') if w not in STOP}


def _amounts(s: str) -> set:
    return {x.replace(',', '') for x in re.findall(r'\d{1,3}(?:,\d{3})+', s or '')}


class NoteIndex:
    """주석 번호 → 제목·본문, (n) 항목 → 제목·본문, 'N.M' 항목."""

    def __init__(self, rep):
        self.title = {d['no']: d['title'] for d in rep.note_index}
        self.page = {d['no']: d['page'] for d in rep.note_index}
        self.text, self.subs = {}, {}
        for no, lines in rep.note_text.items():
            if no == 0:
                continue
            body, subs, cur = [], {}, None
            for pg, ln in lines:
                t = ln.strip()
                body.append(t)
                m = SUB.match(t)
                dm = re.match(rf'^{no}\s*\.\s*(\d{{1,2}})\s+(.+)', t)   # '2.3 중요한 회계정책' 형식
                if m and len(t) < 80 and not re.search(r'\d{1,3}(,\d{3})+', t):
                    k = int(m.group(1))
                    if k not in subs:
                        cur = k
                        subs[k] = {'title': m.group(2).strip(), 'page': pg, 'lines': []}
                elif dm and len(t) < 80:
                    k = int(dm.group(1))
                    if k not in subs:
                        cur = k
                        subs[k] = {'title': dm.group(2).strip(), 'page': pg, 'lines': []}
                if cur is not None:
                    subs[cur]['lines'].append(t)
            self.text[no] = '\n'.join(body)
            self.subs[no] = subs

    def has(self, no):
        return no in self.title or no in self.text

    def name(self, no, sub=None):
        s = f"{no}. {self.title.get(no, '')}".strip()
        if sub is not None and sub in self.subs.get(no, {}):
            s += f" / ({sub}) {self.subs[no][sub]['title']}"
        return s


def _parse_refs(text: str):
    """문장 속 주석 참조 → [(위치, 주석번호, 항목번호|None, 원문 표기)]"""
    out, consumed = [], -1
    for m in REF.finditer(text):
        if m.start() < consumed:
            continue   # '주석 22의 (2), 주석 22의 (6)'의 두 번째는 이어지는 번호로 이미 읽음
        no = int(m.group(1))
        sub = m.group(3) or m.group(2) or m.group(4)
        raw = text[m.start():m.end()].strip()
        # '주석 4.12' / '주석 19. 20'(괄호 없는 마침표 표기)는 항목 번호일 수도, '주석 4와 12'일 수도 있음 → 표시해 두고 판정 때 결정
        dot = bool(m.group(2)) and not m.group(3) and not m.group(4)
        out.append((m.start(), no, int(sub) if sub else None, raw + ('\u2009' if dot else '')))
        rest = text[m.end():]
        while True:   # '주석 4, 23' / '주석 4 및 23' 처럼 이어지는 번호
            mm = MORE.match(rest)
            if not mm:
                break
            no2 = int(mm.group(1))
            if no2 == 0 or no2 > 99:
                break
            out.append((m.start(), no2, int(mm.group(2)) if mm.group(2) else None, mm.group(0).strip(' ,및과와/')))
            rest = rest[mm.end():]
        consumed = len(text) - len(rest)
    return out


def _content_check(idx: NoteIndex, no: int, sub, context: str):
    """참조 문맥(앞뒤 줄)과 대상 주석(항목)의 제목·금액·용어를 비교."""
    tgt_title = idx.subs[no][sub]['title'] if sub is not None else idx.title.get(no, '')
    tgt_text = '\n'.join(idx.subs[no][sub]['lines']) if sub is not None else idx.text.get(no, '')
    ctx, tt = _n(context), _n(tgt_title)
    core = re.sub(r'(의|에대한|에관한|관련|내역|등)$', '', tt)
    if core and (core in ctx or _lcs(core, ctx) >= min(4, len(core))):
        return '일치', f"대상 제목 '{tgt_title}'이(가) 참조 문장에 있음"
    amts = _amounts(context) & _amounts(tgt_text)
    if amts:
        return '일치', f"참조 문장의 금액 {', '.join(sorted(amts)[:3])}이(가) 대상 주석에 있음"
    # 백만원 표기(2,135,283백만원) ↔ 천원 표기(2,135,283,xxx) 앞자리 대조
    mil = [a for a in re.findall(r'(\d{1,3}(?:,\d{3})+)\s*백만원', context)]
    for a in mil:
        if re.search(re.escape(a) + r',\d{3}', tgt_text) or a in tgt_text:
            return '일치', f"참조 문장의 {a}백만원이 대상 주석 금액과 맞음"
    tn = _n(tgt_text)
    cw = {re.sub(r'(으로|에서|에게|과|와|은|는|이|가|을|를|의|에|로|도|만)$', '', w) for w in _words(context)}
    hits = sorted({w for w in cw if len(w) >= 3 and w not in STOP and w in tn})
    if len(hits) >= 2 or (hits and _lcs(tt, ctx) >= 2):
        return '일치(관련 용어)', f"참조 문장의 용어가 대상에 있음: {', '.join(hits[:4])}"
    return '확인필요', f"대상 '{tgt_title}' 내용이 참조 문장과 자동 대조되지 않음 - 원문 확인"


def _account_in_note(idx: NoteIndex, no: int, label: str):
    core = _label_core(label)
    body = _n(idx.text.get(no, ''))
    title = _n(idx.title.get(no, ''))
    if not core:
        return '참고', '계정명 없음'
    if core in body:
        return '일치', f"주석 {no}에 '{core}' 있음"
    parts = [p for p in re.split(r'및|와|과|·|ㆍ|,|/', core) if len(p) >= 2]
    hit = [p for p in parts if p in body and len(p) >= 3]
    if hit:
        return '일치(유사 표현)', f"주석 {no}에 '{hit[0]}' 있음"
    no_cur = re.sub(r'비유동|유동성|유동', '', core)            # 기타유동자산 → 기타자산
    no_term = re.sub(r'^(?:유동성|장기|단기|비유동|유동)+', '', core)  # 유동성장기임대보증금 → 임대보증금
    variants = [no_cur, no_term, re.sub(r'^기타', '', no_cur), re.sub(r'^기타', '', no_term),
                core.replace('부채', '').replace('자산', ''), re.sub(r'(손익|수익|비용|원가)$', '', core)]
    for v in variants:
        if len(v) >= 3 and v != core and v in body:
            return '일치(유사 표현)', f"주석 {no}에 '{v}' 있음"
    if title and (title in core or core in title or (no_cur and (no_cur == title or no_cur in title))
                  or core.replace('순', '') == title.replace('순', '')
                  or _lcs(core, title) >= min(4, len(core))):
        return '일치(유사 표현)', f"주석 제목 '{idx.title.get(no)}'과 계정명 대응"
    # 계정이 주석에서 다른 이름·구성항목으로 나오는 경우(금융수익 → 이자수익, 매출액 → 수익, 자본잉여금 → 주식발행초과금)
    syn = {'금융수익': ('이자수익', '배당금수익', '외환차익'), '금융비용': ('이자비용', '외환차손'),
           '금융원가': ('이자비용', '외환차손'), '기타수익': ('잡이익', '임대료'), '기타비용': ('기부금', '잡손실'),
           '매출액': ('매출', '수익'), '영업수익': ('매출', '수익'), '수익': ('매출',),
           '매출원가': ('매출원가', '원재료', '상품매입', '제조원가'), '판매비와관리비': ('판매비', '관리비', '급여'),
           '자본잉여금': ('주식발행초과금', '자기주식처분이익', '자본잉여금'), '이익잉여금': ('미처분', '이익준비금', '결손금'),
           '결손금': ('결손금', '미처리'), '유동성장기부채': ('차입금', '사채'), '유동성장기차입금': ('차입금',),
           '주당손익': ('주당', '주당이익', '주당손실'), '주당이익': ('주당',), '주당순이익': ('주당',), '주당순손실': ('주당',),
           '법인세비용': ('법인세',), '선급금': ('선급',), '선수금': ('선수', '계약부채')}
    base = re.sub(r'^연결', '', core)
    for k_, alts in syn.items():
        if base.startswith(k_) or base.endswith(k_):
            hit = [a for a in alts if a in body]
            if hit:
                return '일치(유사 표현)', f"주석 {no}에 '{core}' 관련 표현 '{hit[0]}' 있음"
    # 주석 성격상 계정명 대신 범주로 공시하는 주석(금융상품 범주·위험관리·특수관계자·현금흐름·비용의 성격별)
    fin = re.search(r'현금|금융|채권|채무|미수|미지급|차입|사채|리스부채|보증금|매입|매출채권|예금|대여|투자', core)
    if re.search(r'금융상품|공정가치|위험관리|유동성위험|신용위험|시장위험', title) and fin:
        return '참고', f"주석 {no} '{idx.title.get(no)}'은(는) 금융상품 범주로 공시 - 계정명 '{core}' 직접 없음"
    if '특수관계' in title and re.search(r'채권|채무|매출|매입|수익|비용|원가|금융|보증|차입|대여|리스|미수|미지급|선급|선수', core):
        return '참고', f"주석 {no} 특수관계자 거래는 채권·채무·매출·매입 범주로 공시 - 계정명 '{core}' 직접 없음"
    if re.search(r'비용의성격|성격별', title) and re.search(r'원가|비용|판매비|관리비', core):
        return '참고', f"주석 {no} 비용의 성격별 분류 - '{core}'은(는) 합계 구성으로 공시"
    if '현금흐름' in title:
        return '참고', f"주석 {no} 현금흐름 주석(비현금거래·재무활동 부채 변동 등) - 계정명 '{core}' 직접 없음"
    k = _lcs(core, body)
    if k >= max(4, int(len(core) * 0.6)):
        return '일치(유사 표현)', f"계정명 일부({k}자)가 주석 {no}에 있음"
    return '확인필요', f"주석 {no} '{idx.title.get(no, '')}'에서 계정명 '{core}'을(를) 찾지 못함"


def check(rep) -> list:
    """결과 행 리스트: {구분, 위치, 페이지, 항목, 참조, 대상, 결과, 근거}"""
    if not getattr(rep, 'note_index', None) or not getattr(rep, 'note_text', None):
        return []
    idx = NoteIndex(rep)
    if not idx.title:
        return []
    out = []
    stmt_name = {'BS': '재무상태표', 'IS': '손익계산서', 'CF': '현금흐름표'}

    def resolve(no, sub, raw):
        """마침표 표기('주석 4.12')인데 주석 4에 (12) 항목이 없고 주석 12가 있으면 '주석 4, 12' 두 개로 본다."""
        if raw.endswith('\u2009') and sub is not None and sub not in idx.subs.get(no, {}) and idx.has(sub):
            return [(no, None, raw.rstrip('\u2009') + ' → 주석 %d, %d로 해석' % (no, sub)), (sub, None, raw.rstrip('\u2009') + ' → 주석 %d, %d로 해석' % (no, sub))]
        return [(no, sub, raw.rstrip('\u2009'))]

    def target_check(no, sub):
        if not idx.has(no):
            return '불일치', f"보고서에 주석 {no}이(가) 없음 (마지막 주석 {max(idx.title)})"
        if sub is not None and sub not in idx.subs.get(no, {}):
            subs = sorted(idx.subs.get(no, {}))
            return '불일치', f"주석 {no}에 ({sub}) 항목이 없음" + (f" (있는 항목: {', '.join(f'({s})' for s in subs)})" if subs else '')
        return None, ''

    # 1) 재무제표 → 주석
    for code, rows in rep.fs_rows.items():
        for r in rows:
            refs = []
            if r.get('notes') and not re.search(r'\d,\d{3}', r['notes']):   # 금액이 주석 열로 읽힌 경우 제외
                for x in re.findall(r'\d{1,2}', r['notes']):
                    refs.append((int(x), None, f"주석 열 {r['notes']}"))
            for _, no, sub, raw in _parse_refs(r['label']):
                refs += resolve(no, sub, raw)
            for no, sub, raw in refs:
                res, why = target_check(no, sub)
                if res is None:
                    res, why = _account_in_note(idx, no, r['label'])
                out.append({'구분': '재무제표 → 주석', '위치': stmt_name.get(code, code), '페이지': rep.pg(r['page']),
                            '항목': r['label'], '참조': f"주석 {no}" + (f"의 ({sub})" if sub else '') + (f" [{raw}]" if raw.startswith('주석 열') else ''),
                            '대상': idx.name(no, sub) if idx.has(no) else '-', '결과': res, '근거': why})

    # 2) 감사보고서 본문(재무제표 앞) / 재무제표 페이지의 각주 → 주석
    fs_start = rep.sections.get('fs_start') or 0
    notes_start = rep.sections.get('notes_start') or 10 ** 6

    def scan(lines, where_fn):
        texts = [t for _, t in lines]
        for i, (pg, t) in enumerate(lines):
            if '주' not in t or not REF.search(_n(t) if False else t):
                continue
            ctx = ' '.join(texts[max(0, i - 3): i + 2])
            for no, sub, raw in [x for _, n0, s0, r0 in _parse_refs(t) for x in resolve(n0, s0, r0)]:
                res, why = target_check(no, sub)
                if res is None:
                    res, why = _content_check(idx, no, sub, ctx)
                out.append({'구분': where_fn(pg)[0], '위치': where_fn(pg)[1], '페이지': rep.pg(pg), '항목': t.strip()[:120],
                            '참조': raw if raw.startswith('주') else f"주석 {no}" + (f"의 ({sub})" if sub else ''),
                            '대상': idx.name(no, sub) if idx.has(no) else '-', '결과': res, '근거': why})

    pre = []
    for p in rep.pages:
        if p['page'] < notes_start:
            pre += [(p['page'], l['text']) for l in p['lines']]
    fs_label_lines = {(_n(r['label'])) for rows in rep.fs_rows.values() for r in rows}
    pre = [(pg, t) for pg, t in pre if not (pg >= fs_start and (_n(t) in fs_label_lines or
                                                                  re.search(r'\d{1,3}(,\d{3})+', t)))]
    scan(pre, lambda pg: ('감사보고서 본문 → 주석', '감사의견·핵심감사사항 등') if pg < fs_start or not fs_start
         else ('재무제표 각주 → 주석', '재무제표'))
    # 3) 주석 → 주석
    for no, lines in rep.note_text.items():
        if no == 0:
            continue
        scan(lines, lambda pg, no=no: ('주석 → 주석', f"주석 {no}. {idx.title.get(no, '')}"))
    return out


def summary(rows: list) -> dict:
    res = [r['결과'] for r in rows]
    return {'area': '주석 번호 참조 대사', 'total': len(res), 'ok': sum(1 for x in res if x.startswith('일치')),
            'rounding': 0, 'mismatch': res.count('불일치'),
            'other': sum(1 for x in res if not x.startswith('일치') and x != '불일치')}
