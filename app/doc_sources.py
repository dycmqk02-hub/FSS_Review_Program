"""입력 파일 유형(PDF / DART 원문(.dsd·XML) / XBRL ZIP)을 자동 판별하고, PDF가 아닌 파일은
PDF 추출 결과와 같은 '페이지 > 줄 > 토큰(x좌표)' 구조로 바꿔 준다.

풋팅 엔진(audit_footing.Report)은 PDF 글자 좌표로 표의 행·열을 읽도록 만들어져 있으므로,
DART 원문·XBRL은 표의 칸 구조를 그대로 '가상 조판'해서 같은 엔진에 넣는다.
  - 표의 열 경계 = 원문 COL 너비 비율을 PDF 본문 폭(52~543pt)에 맞춰 환산
  - 금액은 오른쪽 정렬, 머리글은 가운데 정렬, 계정명은 왼쪽 정렬(들여쓰기 유지)
  - <PGBRK>(쪽 나눔) = 페이지 경계
이렇게 하면 PDF/원문/XBRL 어느 것을 넣어도 같은 검증 로직·같은 결과 시트가 나온다.
"""
from __future__ import annotations

import os
import re
import zipfile
import xml.etree.ElementTree as ET

LEFT, RIGHT = 52.0, 543.0
LINE_H = 14.0
LINES_PER_PAGE = 60

KIND_LABEL = {'pdf': 'PDF', 'dsd': 'DART 원문', 'xbrl': 'XBRL'}


# ---------------------------------------------------------------- 유형 판별
def detect_kind(path: str) -> str:
    """'pdf' | 'dsd' | 'xbrl' | 'unknown' - 확장자가 아니라 파일 내용으로 판별."""
    try:
        with open(path, 'rb') as f:
            head = f.read(8)
    except OSError:
        return 'unknown'
    if head.startswith(b'%PDF'):
        return 'pdf'
    if head.startswith(b'PK'):
        try:
            names = [n.lower() for n in zipfile.ZipFile(path).namelist()]
        except zipfile.BadZipFile:
            return 'unknown'
        if any(n.endswith('.xbrl') for n in names):
            return 'xbrl'
        if any(n.endswith('contents.xml') for n in names) or any(n.endswith('.xml') and _is_dart_xml_name(n) for n in names):
            return 'dsd'
        if any(n.endswith('.xml') for n in names):
            return 'dsd'
        return 'unknown'
    if head.lstrip().startswith(b'<'):
        try:
            txt = open(path, 'rb').read(4000).decode('utf-8', 'ignore')
        except OSError:
            return 'unknown'
        if '<DOCUMENT' in txt:
            return 'dsd'
        if 'xbrl' in txt.lower():
            return 'xbrl'
    return 'unknown'


def _is_dart_xml_name(n: str) -> bool:
    return not n.endswith(('_pre.xml', '_cal.xml', '_def.xml', '_lab-ko.xml', '_lab-en.xml', 'meta.xml'))


# ---------------------------------------------------------------- 가상 조판
_HANGUL = re.compile(r'[ᄀ-ᇿ㄰-㆏가-힣一-鿿　-〿＀-￯]')


def _tw(s: str) -> float:
    return sum(7.5 if _HANGUL.match(c) else 4.6 for c in s)


class Layout:
    """PDF 추출 결과와 같은 구조의 페이지를 만든다: [{'page', 'lines': [{'top','text','toks'}]}]."""

    def __init__(self):
        self.pages = [{'page': 1, 'lines': []}]
        self.top = 40.0

    def page_break(self):
        if self.pages[-1]['lines']:
            self.pages.append({'page': len(self.pages) + 1, 'lines': []})
            self.top = 40.0

    def _emit(self, toks):
        toks = [t for t in toks if t['t']]
        if not toks:
            return
        if len(self.pages[-1]['lines']) >= LINES_PER_PAGE:
            self.page_break()
        toks.sort(key=lambda t: t['x0'])
        self.pages[-1]['lines'].append({'top': round(self.top, 1), 'text': ' '.join(t['t'] for t in toks), 'toks': toks})
        self.top += LINE_H

    @staticmethod
    def place(text: str, left: float, right: float, align: str) -> list:
        """칸 [left, right] 안에 글자를 정렬해 토큰 좌표를 만든다."""
        raw = text.replace('　', ' ').replace('\xa0', ' ')
        indent = len(raw) - len(raw.lstrip(' '))
        words = raw.split()
        if not words:
            return []
        gap = 3.0
        widths = [_tw(w) for w in words]
        total = sum(widths) + gap * (len(words) - 1)
        avail = max(10.0, right - left - 6)
        k = min(1.0, avail / total) if total else 1.0   # 칸보다 길면 글자 폭을 줄여 칸 안에 넣는다(옆 열 침범 방지)
        widths = [w * k for w in widths]
        total = total * k
        if align == 'RIGHT':
            x = right - 3 - total
        elif align == 'CENTER':
            x = left + (right - left - total) / 2
        else:
            x = left + 3 + min(indent * 3.5 * k, max(0.0, avail - total))
        out = []
        for w, wd in zip(words, widths):
            out.append({'t': w, 'x0': round(x, 1), 'x1': round(x + wd, 1)})
            x += wd + gap * k
        return out

    def text(self, text: str, align: str = 'LEFT'):
        for ln in text.split('\n'):
            if ln.strip():
                self._emit(self.place(ln, LEFT, RIGHT, align))

    def table(self, rows: list, col_widths: list):
        """rows: [[{'text','colspan','rowspan','align','th'}]] (원문 순서), col_widths: 원문 COL 너비."""
        if not rows:
            return
        ncol = max(len(col_widths), max(sum(c['colspan'] for c in r) for r in rows))
        cw = list(col_widths) + [col_widths[-1] if col_widths else 100] * (ncol - len(col_widths))
        cw = cw[:ncol] if len(cw) >= ncol else cw
        tot = float(sum(cw)) or 1.0
        edges = [LEFT]
        for w in cw:
            edges.append(edges[-1] + (RIGHT - LEFT) * w / tot)
        occupied = {}
        for ri, r in enumerate(rows):
            ci = 0
            toks = []
            for c in r:
                while occupied.get((ri, ci)):
                    ci += 1
                cs, rs = max(1, c['colspan']), max(1, c['rowspan'])
                for dr in range(rs):
                    for dc in range(cs):
                        occupied[(ri + dr, ci + dc)] = True
                L, R = edges[min(ci, ncol)], edges[min(ci + cs, ncol)]
                txt = c['text'].replace('\n', ' ')
                align = c['align']
                if not align:
                    if _is_amount(txt):
                        align = 'RIGHT'
                    elif c['th']:
                        align = 'CENTER'
                    else:
                        align = 'LEFT'
                if _is_amount(txt) and align == 'CENTER' and ci > 0:
                    align = 'RIGHT'
                toks += self.place(txt, L, R, align)
                ci += cs
            self._emit(toks)


_AMT = re.compile(r'^[(\-△▲]?\s*[\d,]+(\.\d+)?\s*\)?%?$|^-$')


def _is_amount(s: str) -> bool:
    s = s.strip()
    return bool(s) and bool(_AMT.match(s)) and any(ch.isdigit() for ch in s) or s in ('-', '–', '―')


# ---------------------------------------------------------------- DART 원문(.dsd / XML)
def _read_dart_xml(path: str) -> str:
    if zipfile.is_zipfile(path):
        z = zipfile.ZipFile(path)
        names = z.namelist()
        name = next((n for n in names if n.lower().endswith('contents.xml')), None) or \
            next((n for n in names if n.lower().endswith('.xml') and _is_dart_xml_name(n.lower())), None)
        raw = z.read(name)
    else:
        raw = open(path, 'rb').read()
    for enc in ('utf-8', 'cp949', 'euc-kr'):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode('utf-8', 'ignore')


def _parse_xml(txt: str):
    txt = re.sub(r'^\s*<\?xml[^>]*\?>', '', txt.lstrip('﻿'))
    txt = txt.replace('&cr;', '\n')
    try:
        return ET.fromstring(txt)
    except ET.ParseError:
        # 원문에 HTML 엔티티(&nbsp; 등)나 깨진 태그가 섞인 경우 정리 후 재시도
        import html
        txt2 = re.sub(r'&(?!(amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)(\w+);',
                      lambda m: html.unescape(m.group(0)), txt)
        return ET.fromstring(txt2)


def _text_of(el) -> str:
    s = ''.join(el.itertext())
    return s.replace('&cr;', '\n')


SKIP_TAGS = {'COMMENT', 'LIBRARYLIST', 'WARNING', 'DOCUMENT-HEADER', 'SUMMARY', 'EXTRACTION',
             'IMAGE', 'IMG', 'FILENAME', 'TOC'}
CELL_TAGS = {'TD', 'TH', 'TE', 'TU'}


def dsd_pages(path: str) -> list:
    root = _parse_xml(_read_dart_xml(path))
    lay = Layout()

    def walk(el):
        tag = el.tag
        if tag in SKIP_TAGS:
            return
        if tag == 'PGBRK':
            lay.page_break(); return
        if tag in ('P', 'TITLE', 'COVER-TITLE'):
            align = (el.get('ALIGN') or '').upper() or ('CENTER' if tag == 'COVER-TITLE' else 'LEFT')
            txt = _text_of(el)
            lay.text(txt, align)
            for ch in el:   # P 안에 표가 들어간 드문 서식
                if ch.tag == 'TABLE':
                    walk(ch)
            return
        if tag == 'TABLE':
            cols = [float(c.get('WIDTH') or 0) or 100.0 for c in el.iter('COL')]
            rows = []
            for tr in el.iter('TR'):
                r = []
                for c in tr:
                    if c.tag not in CELL_TAGS:
                        continue
                    r.append({'text': _text_of(c).strip('\n'), 'colspan': int(c.get('COLSPAN') or 1),
                              'rowspan': int(c.get('ROWSPAN') or 1), 'align': (c.get('ALIGN') or '').upper(),
                              'th': c.tag == 'TH'})
                if r:
                    rows.append(r)
            lay.table(rows, cols)
            return
        if el.text and el.text.strip() and tag not in ('BODY', 'DOCUMENT', 'SECTION-1', 'SECTION-2', 'SECTION-3',
                                                       'TABLE-GROUP', 'COVER', 'LIBRARY'):
            lay.text(el.text)
        for ch in el:
            walk(ch)

    body = root.find('BODY')
    walk(body if body is not None else root)
    return [p for p in lay.pages if p['lines']] or lay.pages


def dsd_tables(path: str) -> list:
    """(페이지, [[셀문자열]]) - 기존 표 기반 보조검증용."""
    root = _parse_xml(_read_dart_xml(path))
    out = []
    for i, tb in enumerate(root.iter('TABLE')):
        rows = [[_text_of(c).strip() for c in tr if c.tag in CELL_TAGS] for tr in tb.iter('TR')]
        rows = [r for r in rows if r]
        if rows:
            out.append((0, rows))
    return out


# ---------------------------------------------------------------- 공통 진입점
_CACHE = {}


def layout_pages(path: str) -> list:
    """PDF가 아닌 입력을 PDF 추출 구조로. PDF면 None (기존 pdfplumber 경로 사용)."""
    key = (os.path.abspath(path), os.path.getmtime(path), xbrl_kind_of(path))
    if key in _CACHE:
        return _CACHE[key]
    kind = detect_kind(path)
    if kind == 'dsd':
        pages = dsd_pages(path)
    elif kind == 'xbrl':
        from . import xbrl_render
        pages = xbrl_render.pages_from_zip(path, xbrl_kind_of(path))
    else:
        return None
    _CACHE[key] = pages
    return pages


class Source(str):
    """파일 경로 + XBRL에서 꺼낼 재무제표 종류(연결/별도). XBRL ZIP 하나에 연결·별도가 함께 들어 있어서 필요."""
    def __new__(cls, path, xbrl_kind=None):
        o = super().__new__(cls, path)
        o.xbrl_kind = xbrl_kind
        return o


def with_kind(path, kind: str):
    """kind: '연결'/'별도'/'consolidated'/'separate'"""
    if not path:
        return path
    k = {'연결': 'consolidated', '별도': 'separate', '개별': 'separate'}.get(kind, kind)
    return Source(str(path), k if k in ('consolidated', 'separate') else None)


def xbrl_kind_of(path) -> str:
    k = getattr(path, 'xbrl_kind', None)
    return k or 'consolidated'


def page_texts(pages: list) -> list:
    return ['\n'.join(l['text'] for l in p['lines']) for p in pages]
