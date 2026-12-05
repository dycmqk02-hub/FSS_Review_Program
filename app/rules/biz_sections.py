"""사업보고서 목차(I~XII 장, 각 장의 절) 분할.

DART 사업보고서 작성기준의 장·절 제목 순서대로 본문에서 제목 줄을 찾아 구역(줄 범위)을 나눈다.
목차 페이지의 점선 줄(… 7)은 건너뛰고, 같은 번호의 하위 항목('1. 주식의 총수 현황')과 헷갈리지 않도록
절 제목은 이름까지 맞아야 한다(공백 무시, 앞부분 일치).
"""
from __future__ import annotations

import re

ROMAN = ['I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X', 'XI', 'XII']
UROMAN = 'ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩⅪⅫ'

# (장 번호, 장 제목, [절 제목...])
OUTLINE = [
    ('I', '회사의 개요', ['회사의 개요', '회사의 연혁', '자본금 변동사항', '주식의 총수 등', '정관에 관한 사항']),
    ('II', '사업의 내용', ['사업의 개요', '주요 제품 및 서비스', '원재료 및 생산설비', '매출 및 수주상황',
                         '위험관리 및 파생거래', '주요계약 및 연구개발활동', '기타 참고사항']),
    ('III', '재무에 관한 사항', ['요약재무정보', '연결재무제표', '연결재무제표 주석', '재무제표', '재무제표 주석',
                            '배당에 관한 사항', '증권의 발행을 통한 자금조달', '기타 재무에 관한 사항']),
    ('IV', '이사의 경영진단 및 분석의견', ['예측정보에 대한 주의사항', '개요', '재무상태 및 영업실적',
                                   '유동성 및 자금조달과 지출', '부외거래', '그 밖에 투자의사결정에 필요한 사항']),
    ('V', '회계감사인의 감사의견 등', ['외부감사에 관한 사항', '내부통제에 관한 사항']),
    ('VI', '이사회 등 회사의 기관에 관한 사항', ['이사회에 관한 사항', '감사제도에 관한 사항', '주주총회 등에 관한 사항']),
    ('VII', '주주에 관한 사항', []),
    ('VIII', '임원 및 직원 등에 관한 사항', ['임원 및 직원 등의 현황', '임원의 보수 등']),
    ('IX', '계열회사 등에 관한 사항', []),
    ('X', '대주주 등과의 거래내용', []),
    ('XI', '그 밖에 투자자 보호를 위하여 필요한 사항', ['공시내용 진행 및 변경사항', '우발부채 등에 관한 사항',
                                          '제재 등과 관련된 사항', '작성기준일 이후 발생한 주요사항']),
    ('XII', '상세표', ['연결대상 종속회사 현황', '계열회사 현황', '타법인출자 현황', '지적재산권 현황']),
]


def _ns(t: str) -> str:
    return re.sub(r'\s', '', t or '')


def _is_toc(t: str) -> bool:
    return bool(re.search(r'\.{3,}|·{3,}|…', t))


def lines_of(pages) -> list:
    """[(쪽 번호(바닥글 Page N, 없으면 PDF 쪽), 줄 글자, 줄)]"""
    out = []
    for p in pages:
        pn = p['page']
        for l in p['lines'][::-1]:
            m = re.search(r'Page\s+(\d+)\s*$', l['text'])
            if m:
                pn = int(m.group(1)); break
        for l in p['lines']:
            if re.search(r'dart\.fss\.or\.kr', l['text']):
                continue
            out.append((pn, l['text'].strip(), l))
    return out


def _chapter_rx(roman: str, title: str):
    u = UROMAN[ROMAN.index(roman)]
    head = _ns(title)[:5]
    return re.compile(rf'^(?:{roman}|{u})\.\s*' + r'\s*'.join(re.escape(c) for c in head))


def _section_rx(title: str):
    head = _ns(title)[:6]
    return re.compile(r'^\d{1,2}\.\s*' + r'\s*'.join(re.escape(c) for c in head))


def split(pages) -> dict:
    """{'I': (s, e), 'I-1': (s, e), ...} - lines_of(pages) 의 줄 번호 범위(끝 미포함). 'lines' 키에 줄 목록."""
    L = lines_of(pages)
    out = {'lines': L}
    # 장
    pos, chap = 0, []
    for roman, title, _ in OUTLINE:
        rx = _chapter_rx(roman, title)
        k = next((i for i in range(pos, len(L)) if not _is_toc(L[i][1]) and rx.match(L[i][1])), None)
        if k is None:
            continue
        chap.append((roman, k))
        pos = k + 1
    tail = next((i for i in range(pos, len(L)) if re.match(r'^【\s*전문가', L[i][1])), len(L))
    for j, (roman, k) in enumerate(chap):
        e = chap[j + 1][1] if j + 1 < len(chap) else tail
        out[roman] = (k, e)
        secs = next(s for r, _, s in OUTLINE if r == roman)
        p = k + 1
        found = []
        for n, st in enumerate(secs, 1):
            rx = _section_rx(st)
            m = next((i for i in range(p, e) if not _is_toc(L[i][1]) and rx.match(L[i][1])), None)
            if m is None:
                continue
            found.append((f'{roman}-{n}', m))
            p = m + 1
        for q, (key, m) in enumerate(found):
            out[key] = (m, found[q + 1][1] if q + 1 < len(found) else e)
    return out


def text(sec: dict, key: str) -> list:
    """구역의 [(쪽, 줄 글자)]"""
    if key not in sec:
        return []
    s, e = sec[key]
    return [(pg, t) for pg, t, _ in sec['lines'][s:e]]


def sub_split(lines: list, titles: list) -> dict:
    """절 안의 하위 항목('1. 주식의 총수 현황', '가. …') 범위: {제목: [(쪽, 줄)]}"""
    out, idx = {}, []
    for t in titles:
        head = _ns(t)[:6]
        rx = re.compile(r'^(?:\d{1,2}\.|[가-하]\.|\(\d{1,2}\)|\d{1,2}\))\s*' + r'\s*'.join(re.escape(c) for c in head))
        k = next((i for i, (_, x) in enumerate(lines) if rx.match(x)), None)
        if k is not None:
            idx.append((t, k))
    idx.sort(key=lambda x: x[1])
    for j, (t, k) in enumerate(idx):
        out[t] = lines[k:idx[j + 1][1] if j + 1 < len(idx) else len(lines)]
    return out
