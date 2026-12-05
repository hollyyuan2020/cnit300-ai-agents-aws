"""Compile a module's content.md into a styled Word handout.

    python -m compiler.build_docx modules/cnit381-w2-docker      # one module
    python -m compiler.build_docx --all                          # every module
    python -m compiler.build_docx --all --out build/docx         # output folder (default)

content.md is the source of truth; the .docx is a build output (build/ is gitignored).
The title, course, week, type, and version come from module.yaml.

Design: US Letter, 1-inch margins, Calibri body, Consolas code; slate headings with a gold
accent; numbered steps use real Word numbering, and code blocks sit inside their step;
blockquotes become shaded note boxes; tables get a dark header row and light banding.
Headings use Word's built-in Heading 1-3 styles, so the navigation pane and a TOC work.
"""
from __future__ import annotations

import argparse, pathlib, re, sys

import yaml
from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK, WD_TAB_ALIGNMENT
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor, Emu
from markdown_it import MarkdownIt
from markdown_it.tree import SyntaxTreeNode

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULES = ROOT / "modules"
DEFAULT_OUT = ROOT / "build" / "docx"

# ---------------- design tokens ----------------
BODY_FONT, HEAD_FONT, CODE_FONT = "Calibri", "Calibri", "Consolas"
INK = "1F2937"          # headings, title
TEXT = "262626"         # body
MUTED = "6B7280"        # header, footer, meta line
GOLD = "B4862B"         # rules, bars, eyebrow (a muted gold; readable as text)
GOLD_LIGHT = "FBF5E6"   # note box fill
CODE_FILL = "F5F6F8"
CODE_LINE = "D5D9E0"
INLINE_CODE_FILL = "EEF0F3"
LINK = "1D4ED8"
TABLE_HEAD = "1F2937"
TABLE_BAND = "F6F7F9"
TABLE_LINE = "D5D9E0"

TEXT_WIDTH_TW = 9360    # 6.5 in in twips (Letter minus two 1-in margins)
INDENT_TW = 360         # list indent per level (0.25 in)
CODE_KEEP_LINES = 30    # keep code blocks up to this many lines on one page

# Element order inside w:pPr and w:rPr (the schema enforces it).
PPR_SEQ = ["w:pStyle", "w:keepNext", "w:keepLines", "w:pageBreakBefore", "w:framePr",
           "w:widowControl", "w:numPr", "w:suppressLineNumbers", "w:pBdr", "w:shd", "w:tabs",
           "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap", "w:overflowPunct",
           "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN", "w:bidi", "w:adjustRightInd",
           "w:snapToGrid", "w:spacing", "w:ind", "w:contextualSpacing", "w:mirrorIndents",
           "w:suppressOverlap", "w:jc", "w:textDirection", "w:textAlignment",
           "w:textboxTightWrap", "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr",
           "w:sectPr", "w:pPrChange"]
RPR_SEQ = ["w:rStyle", "w:rFonts", "w:b", "w:bCs", "w:i", "w:iCs", "w:caps", "w:smallCaps",
           "w:strike", "w:dstrike", "w:outline", "w:shadow", "w:emboss", "w:imprint",
           "w:noProof", "w:snapToGrid", "w:vanish", "w:webHidden", "w:color", "w:spacing",
           "w:w", "w:kern", "w:position", "w:sz", "w:szCs", "w:highlight", "w:u", "w:effect",
           "w:bdr", "w:shd", "w:fitText", "w:vertAlign", "w:rtl", "w:cs", "w:em", "w:lang",
           "w:eastAsianLayout", "w:specVanish", "w:oMath"]


# ---------------- low-level XML helpers ----------------
def _set_child(parent, tag: str, seq: list[str], attrs: dict | None = None):
    """Replace (or add) child `tag` of pPr/rPr in schema order, with attributes."""
    for old in parent.findall(qn(tag)):
        parent.remove(old)
    el = OxmlElement(tag)
    for k, v in (attrs or {}).items():
        el.set(qn(k), str(v))
    after = seq[seq.index(tag) + 1:]
    parent.insert_element_before(el, *after)
    return el


def set_fonts(rpr, name: str):
    """Explicit fonts for every script; drop theme fonts, which would otherwise win."""
    _set_child(rpr, "w:rFonts", RPR_SEQ, {"w:ascii": name, "w:hAnsi": name, "w:cs": name,
                                           "w:eastAsia": name})


def shade(ppr_or_rpr, fill: str, seq):
    _set_child(ppr_or_rpr, "w:shd", seq, {"w:val": "clear", "w:color": "auto", "w:fill": fill})


def borders(ppr, sides: dict[str, tuple[int, str, int]]):
    """sides: {'left': (size_eighths_pt, color, space_pt), ...}"""
    pbdr = _set_child(ppr, "w:pBdr", PPR_SEQ)
    for side in ("top", "left", "bottom", "right"):
        if side in sides:
            sz, color, space = sides[side]
            b = OxmlElement(f"w:{side}")
            for k, v in {"w:val": "single", "w:sz": sz, "w:space": space, "w:color": color}.items():
                b.set(qn(k), str(v))
            pbdr.append(b)


def indent(paragraph, left_tw: int, hanging_tw: int = 0, right_tw: int = 0):
    attrs = {"w:left": left_tw, "w:right": right_tw}
    if hanging_tw:
        attrs["w:hanging"] = hanging_tw
    _set_child(paragraph._p.get_or_add_pPr(), "w:ind", PPR_SEQ, attrs)


def add_field(paragraph, instr: str, rpr_from=None):
    """A simple field (PAGE, NUMPAGES) as a run Word updates on open/print."""
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), instr)
    r = OxmlElement("w:r")
    if rpr_from is not None:
        r.append(rpr_from)
    t = OxmlElement("w:t")
    t.text = "1"
    r.append(t)
    fld.append(r)
    paragraph._p.append(fld)


# ---------------- styles ----------------
def _style_font(style, name, size_pt=None, color=None, bold=None, italic=None):
    rpr = style.element.get_or_add_rPr()
    set_fonts(rpr, name)
    if size_pt is not None:
        style.font.size = Pt(size_pt)
    if color is not None:
        style.font.color.rgb = RGBColor.from_string(color)
    if bold is not None:
        style.font.bold = bold
    if italic is not None:
        style.font.italic = italic


def _para_style(doc, name, base="Normal"):
    styles = doc.styles
    if name in [s.name for s in styles]:
        return styles[name]
    st = styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    st.base_style = styles[base]
    st.quick_style = True
    return st


def setup_styles(doc):
    s = doc.styles
    normal = s["Normal"]
    _style_font(normal, BODY_FONT, 11, TEXT)
    pf = normal.paragraph_format
    pf.space_before, pf.space_after, pf.line_spacing = Pt(0), Pt(6), 1.15
    pf.widow_control = True

    for level, size, before, after in ((1, 18, 18, 6), (2, 14.5, 18, 6), (3, 12, 12, 3)):
        h = s[f"Heading {level}"]
        _style_font(h, HEAD_FONT, size, INK, bold=True, italic=False)
        hpf = h.paragraph_format
        hpf.space_before, hpf.space_after, hpf.keep_with_next = Pt(before), Pt(after), True
        hpf.line_spacing = 1.0
        if level == 2:                  # a thin gold rule under section headings
            borders(h.element.get_or_add_pPr(), {"bottom": (6, GOLD, 3)})

    eyebrow = _para_style(doc, "Eyebrow")
    _style_font(eyebrow, HEAD_FONT, 9, GOLD, bold=True)
    _set_child(eyebrow.element.get_or_add_rPr(), "w:spacing", RPR_SEQ, {"w:val": 20})   # letter-spacing 1pt
    eyebrow.paragraph_format.space_after = Pt(2)

    title = s["Title"]
    _style_font(title, HEAD_FONT, 26, INK, bold=True)
    tpf = title.paragraph_format
    tpf.space_before, tpf.space_after, tpf.line_spacing = Pt(0), Pt(4), 1.0
    for old in title.element.get_or_add_pPr().findall(qn("w:pBdr")):     # template's blue rule
        title.element.get_or_add_pPr().remove(old)
    trpr = title.element.get_or_add_rPr()
    for tag in ("w:spacing", "w:kern"):
        for old in trpr.findall(qn(tag)):
            trpr.remove(old)

    meta = _para_style(doc, "Doc Meta")
    _style_font(meta, BODY_FONT, 9.5, MUTED)
    meta.paragraph_format.space_after = Pt(14)
    borders(meta.element.get_or_add_pPr(), {"bottom": (12, GOLD, 8)})

    code = _para_style(doc, "Code Block")
    _style_font(code, CODE_FONT, 9, "1F2328")
    cpf = code.paragraph_format
    cpf.space_before, cpf.space_after, cpf.line_spacing = Pt(0), Pt(0), 1.0
    cppr = code.element.get_or_add_pPr()
    borders(cppr, {side: (4, CODE_LINE, 4) for side in ("top", "left", "bottom", "right")})
    shade(cppr, CODE_FILL, PPR_SEQ)

    note = _para_style(doc, "Note")
    _style_font(note, BODY_FONT, 10.5, TEXT)
    npf = note.paragraph_format
    npf.space_before, npf.space_after = Pt(0), Pt(0)
    nppr = note.element.get_or_add_pPr()
    borders(nppr, {"left": (24, GOLD, 8), "top": (2, GOLD_LIGHT, 4), "bottom": (2, GOLD_LIGHT, 4),
                   "right": (2, GOLD_LIGHT, 4)})
    shade(nppr, GOLD_LIGHT, PPR_SEQ)

    table_text = _para_style(doc, "Table Text")
    _style_font(table_text, BODY_FONT, 10, TEXT)
    ttpf = table_text.paragraph_format
    ttpf.space_before, ttpf.space_after, ttpf.line_spacing = Pt(0), Pt(0), 1.0

    for name in ("Header", "Footer"):          # the template's center/right tabs would catch \t
        st = s[name]
        _style_font(st, BODY_FONT, 8.5, MUTED)
        tabs = st.element.get_or_add_pPr().find(qn("w:tabs"))
        if tabs is not None:
            tabs.getparent().remove(tabs)


# ---------------- numbering ----------------
class Numbering:
    """Bullets share one abstract definition. Every numbered list gets its own abstract
    definition and w:num, so it always starts at its own start value (Word does not reliably
    honor a w:startOverride on a num that shares its abstract definition with other lists)."""

    BULLETS = ["•", "–", "◦"]
    NUM_FMT = [("decimal", "%1."), ("lowerLetter", "%2."), ("lowerRoman", "%3.")]

    def __init__(self, doc):
        self.root = doc.part.numbering_part.element
        ids = [int(n.get(qn("w:abstractNumId"))) for n in self.root.findall(qn("w:abstractNum"))]
        self.next_abs = max(ids + [0]) + 1
        self.bullet_abs = self._add_abstract(bullet=True)
        nums = [int(n.get(qn("w:numId"))) for n in self.root.findall(qn("w:num"))]
        self.next_num = max(nums + [0]) + 1

    def _add_abstract(self, bullet: bool, start: int = 1, start_level: int = 0) -> int:
        abs_id = self.next_abs
        self.next_abs += 1
        a = OxmlElement("w:abstractNum")
        a.set(qn("w:abstractNumId"), str(abs_id))
        mlt = OxmlElement("w:multiLevelType")
        mlt.set(qn("w:val"), "multilevel")
        a.append(mlt)
        for lvl in range(3):
            l = OxmlElement("w:lvl")
            l.set(qn("w:ilvl"), str(lvl))
            fmt, text = (("bullet", self.BULLETS[lvl]) if bullet else self.NUM_FMT[lvl])
            first = str(start if lvl == start_level else 1)
            for tag, val in (("w:start", first), ("w:numFmt", fmt), ("w:lvlText", text), ("w:lvlJc", "left")):
                e = OxmlElement(tag)
                e.set(qn("w:val"), val)
                l.append(e)
            ppr = OxmlElement("w:pPr")
            ind = OxmlElement("w:ind")
            ind.set(qn("w:left"), str(INDENT_TW * (lvl + 1)))
            ind.set(qn("w:hanging"), str(INDENT_TW))
            ppr.append(ind)
            l.append(ppr)
            rpr = OxmlElement("w:rPr")
            if not bullet:
                rpr.append(OxmlElement("w:b"))          # bold step numbers
                c = OxmlElement("w:color")
                c.set(qn("w:val"), INK)
                rpr.append(c)
            l.append(rpr)
            a.append(l)
        # abstractNum elements must precede num elements
        first_num = self.root.find(qn("w:num"))
        if first_num is not None:
            first_num.addprevious(a)
        else:
            self.root.append(a)
        return abs_id

    def new_list(self, ordered: bool, level: int, start: int = 1) -> int:
        num_id = self.next_num
        self.next_num += 1
        n = OxmlElement("w:num")
        n.set(qn("w:numId"), str(num_id))
        a = OxmlElement("w:abstractNumId")
        abs_id = self._add_abstract(bullet=False, start=start, start_level=level) if ordered \
            else self.bullet_abs
        a.set(qn("w:val"), str(abs_id))
        n.append(a)
        self.root.append(n)
        return num_id

    @staticmethod
    def apply(paragraph, num_id: int, level: int):
        ppr = paragraph._p.get_or_add_pPr()
        numpr = _set_child(ppr, "w:numPr", PPR_SEQ)
        il = OxmlElement("w:ilvl")
        il.set(qn("w:val"), str(level))
        ni = OxmlElement("w:numId")
        ni.set(qn("w:val"), str(num_id))
        numpr.append(il)
        numpr.append(ni)


# ---------------- inline rendering ----------------
def _hyperlink(paragraph, url: str):
    r_id = paragraph.part.relate_to(url, RT.HYPERLINK, is_external=True)
    h = OxmlElement("w:hyperlink")
    h.set(qn("r:id"), r_id)
    paragraph._p.append(h)
    return h


def _run(container_el, paragraph, text: str, *, bold=False, italic=False, code=False, link=False):
    run = paragraph.add_run(text)               # created on the paragraph, then moved if in a link
    if bold:
        run.bold = True
    if italic:
        run.italic = True
    rpr = run._r.get_or_add_rPr()
    if code:
        set_fonts(rpr, CODE_FONT)
        _set_child(rpr, "w:sz", RPR_SEQ, {"w:val": 19})          # 9.5 pt
        shade(rpr, INLINE_CODE_FILL, RPR_SEQ)
    if link:
        _set_child(rpr, "w:color", RPR_SEQ, {"w:val": LINK})
        _set_child(rpr, "w:u", RPR_SEQ, {"w:val": "single"})
    if container_el is not None:
        container_el.append(run._r)
    return run


def render_inline(paragraph, inline_node, base_bold=False):
    """Render an `inline` node's children into a paragraph."""
    state = {"bold": base_bold, "italic": False, "link": None}

    def walk(node):
        t = node.type
        if t == "text":
            _run(state["link"], paragraph, node.content, bold=state["bold"], italic=state["italic"],
                 link=state["link"] is not None)
        elif t == "code_inline":
            _run(state["link"], paragraph, node.content, bold=state["bold"], code=True,
                 link=state["link"] is not None)
        elif t == "softbreak":
            _run(state["link"], paragraph, " ")
        elif t == "hardbreak":
            paragraph.add_run().add_break(WD_BREAK.LINE)
        elif t in ("strong", "em"):
            key = "bold" if t == "strong" else "italic"
            old, state[key] = state[key], True
            for c in node.children:
                walk(c)
            state[key] = old
        elif t == "link":
            old = state["link"]
            state["link"] = _hyperlink(paragraph, node.attrs.get("href", ""))
            for c in node.children:
                walk(c)
            state["link"] = old
        elif t == "image":
            _run(None, paragraph, f"[image: {node.content or node.attrs.get('alt', '')}]", italic=True)
        elif t in ("html_inline", "html_block"):
            _run(state["link"], paragraph, node.content)
        else:
            for c in node.children or []:
                walk(c)

    for child in inline_node.children or []:
        walk(child)


# ---------------- block rendering ----------------
class Ctx:
    def __init__(self, depth=0, quote=False):
        self.depth, self.quote = depth, quote

    def deeper(self):
        return Ctx(self.depth + 1, self.quote)

    @property
    def left(self):                              # text indent for content at this list depth
        return INDENT_TW * self.depth


class Renderer:
    def __init__(self, doc):
        self.doc = doc
        self.numbering = Numbering(doc)
        self.title_done = False

    # paragraphs
    def paragraph(self, node, ctx, num=None):
        style = "Note" if ctx.quote else None
        p = self.doc.add_paragraph(style=style)
        if num is not None:
            Numbering.apply(p, *num)
        elif ctx.depth or ctx.quote:
            indent(p, ctx.left + (160 if ctx.quote else 0), right_tw=160 if ctx.quote else 0)
        inline = node.children[0] if node.children else None
        if inline is not None:
            render_inline(p, inline)
        return p

    def heading(self, node, ctx):
        level = int(node.tag[1])
        if level == 1 and not self.title_done:
            self.title_done = True
            return                                      # the title block already shows it
        p = self.doc.add_paragraph(style=f"Heading {min(level, 3)}")
        render_inline(p, node.children[0])

    def fence(self, node, ctx):
        lines = node.content.rstrip("\n").split("\n")
        keep = len(lines) <= CODE_KEEP_LINES
        left = ctx.left + 100
        paras = []
        for line in lines:
            p = self.doc.add_paragraph(style="Code Block")
            p.add_run(line if line else " ")
            indent(p, left, right_tw=100)
            p.paragraph_format.keep_together = True
            if keep:
                p.paragraph_format.keep_with_next = True
            paras.append(p)
        paras[-1].paragraph_format.keep_with_next = False
        # breathing room after the box: an empty 4pt spacer keeps the border group intact
        spacer = self.doc.add_paragraph()
        spacer.paragraph_format.space_after = Pt(0)
        spacer.paragraph_format.line_spacing = Pt(6)

    def blockquote(self, node, ctx):
        q = Ctx(ctx.depth, quote=True)
        for child in node.children:
            self.block(child, q)
        spacer = self.doc.add_paragraph()
        spacer.paragraph_format.space_after = Pt(0)
        spacer.paragraph_format.line_spacing = Pt(6)

    def list(self, node, ctx):
        ordered = node.type == "ordered_list"
        start = int(node.attrs.get("start", 1)) if ordered else 1
        level = min(ctx.depth, 2)
        num_id = self.numbering.new_list(ordered, level, start)
        inner = ctx.deeper()
        for item in node.children:                      # list_item
            first = True
            for child in item.children:
                if first and child.type == "paragraph":
                    p = self.paragraph(child, ctx, num=(num_id, level))
                    if ctx.quote:
                        indent(p, INDENT_TW * (level + 1) + 160, hanging_tw=INDENT_TW, right_tw=160)
                    p.paragraph_format.space_after = Pt(4)
                else:
                    self.block(child, inner)
                first = False

    def table(self, node, ctx):
        rows = []
        for section in node.children:                   # thead, tbody
            for tr in section.children:
                rows.append((section.type == "thead", [cell for cell in tr.children]))
        if not rows:
            return
        ncols = max(len(r[1]) for r in rows)
        # column widths proportional to content length, within limits
        lengths = [1] * ncols
        for _, cells in rows:
            for i, cell in enumerate(cells):
                text = "".join(c.content for c in cell.children[0].children) if cell.children else ""
                lengths[i] = max(lengths[i], min(len(text), 60))
        total_w = TEXT_WIDTH_TW - ctx.left
        weights = [max(l, 12) for l in lengths]
        widths = [int(total_w * w / sum(weights)) for w in weights]
        widths[-1] = total_w - sum(widths[:-1])

        t = self.doc.add_table(rows=len(rows), cols=ncols)
        t.alignment = WD_TABLE_ALIGNMENT.LEFT
        tbl = t._tbl
        tblpr = tbl.tblPr
        for tag in ("w:tblW", "w:tblInd", "w:tblBorders", "w:tblLayout", "w:tblCellMar"):
            for old in tblpr.findall(qn(tag)):
                tblpr.remove(old)
        def el(tag, **attrs):
            e = OxmlElement(tag)
            for k, v in attrs.items():
                e.set(qn(k), str(v))
            return e
        tblpr.append(el("w:tblW", **{"w:w": total_w, "w:type": "dxa"}))
        if ctx.left:
            tblpr.append(el("w:tblInd", **{"w:w": ctx.left, "w:type": "dxa"}))
        bd = el("w:tblBorders")
        for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
            bd.append(el(f"w:{side}", **{"w:val": "single", "w:sz": 4, "w:space": 0, "w:color": TABLE_LINE}))
        tblpr.append(bd)
        tblpr.append(el("w:tblLayout", **{"w:type": "fixed"}))
        mar = el("w:tblCellMar")
        for side, v in (("top", 50), ("left", 100), ("bottom", 50), ("right", 100)):
            mar.append(el(f"w:{side}", **{"w:w": v, "w:type": "dxa"}))
        tblpr.append(mar)
        grid = tbl.tblGrid
        for i, gc in enumerate(grid.findall(qn("w:gridCol"))):
            gc.set(qn("w:w"), str(widths[i]))

        body_row = 0
        for r_i, (is_head, cells) in enumerate(rows):
            row = t.rows[r_i]
            if is_head:                                  # repeat header row on each page
                trpr = row._tr.get_or_add_trPr()
                trpr.append(el("w:tblHeader"))
            for c_i in range(ncols):
                cell = row.cells[c_i]
                tcpr = cell._tc.get_or_add_tcPr()
                for old in tcpr.findall(qn("w:tcW")):
                    tcpr.remove(old)
                tcpr.insert(0, el("w:tcW", **{"w:w": widths[c_i], "w:type": "dxa"}))
                fill = TABLE_HEAD if is_head else (TABLE_BAND if body_row % 2 else None)
                if fill:
                    tcpr.append(el("w:shd", **{"w:val": "clear", "w:color": "auto", "w:fill": fill}))
                p = cell.paragraphs[0]
                p.style = self.doc.styles["Table Text"]
                if c_i < len(cells) and cells[c_i].children:
                    render_inline(p, cells[c_i].children[0], base_bold=is_head)
                if is_head:
                    for run in p.runs:
                        run.font.color.rgb = RGBColor.from_string("FFFFFF")
            if not is_head:
                body_row += 1
        spacer = self.doc.add_paragraph()
        spacer.paragraph_format.space_after = Pt(2)

    def hr(self, node, ctx):
        p = self.doc.add_paragraph()
        borders(p._p.get_or_add_pPr(), {"bottom": (6, CODE_LINE, 1)})

    def block(self, node, ctx):
        t = node.type
        if t == "heading":
            self.heading(node, ctx)
        elif t == "paragraph":
            self.paragraph(node, ctx)
        elif t in ("fence", "code_block"):
            self.fence(node, ctx)
        elif t in ("bullet_list", "ordered_list"):
            self.list(node, ctx)
        elif t == "blockquote":
            self.blockquote(node, ctx)
        elif t == "table":
            self.table(node, ctx)
        elif t == "hr":
            self.hr(node, ctx)
        elif t == "html_block":
            p = self.doc.add_paragraph()
            p.add_run(node.content.strip())
        else:
            for child in node.children or []:
                self.block(child, ctx)


# ---------------- document ----------------
def module_meta(module_dir: pathlib.Path) -> dict:
    m = yaml.safe_load((module_dir / "module.yaml").read_text(encoding="utf-8"))
    course = re.sub(r"([A-Za-z]+)(\d+)", r"\1 \2", str(m.get("course", "")))
    week = re.search(r"\.w(\d+)\.", m["id"])
    m["_course"] = course
    m["_week"] = f"Week {int(week.group(1))}" if week else ""
    m["_type"] = str(m.get("type", "")).replace("-", " ").title()
    return m


def _page_setup(doc):
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Inches(8.5), Inches(11)
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(sec, side, Inches(1))
    sec.header_distance = sec.footer_distance = Inches(0.45)
    sec.different_first_page_header_footer = True
    return sec


def _header_footer(sec, meta):
    title = meta["title"]
    hp = sec.header.paragraphs[0]
    hp.text = ""
    hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    hp.add_run(f"{meta['_course']}  ·  {title}")
    borders(hp._p.get_or_add_pPr(), {"bottom": (4, CODE_LINE, 4)})

    for footer in (sec.footer, sec.first_page_footer):
        fp = footer.paragraphs[0]
        fp.text = ""
        # left text, right-aligned page number via a right tab at the text width
        tabs = fp.paragraph_format.tab_stops
        tabs.add_tab_stop(Emu(TEXT_WIDTH_TW * 635), WD_TAB_ALIGNMENT.RIGHT)
        fp.add_run(f"{meta['id']}  ·  v{meta['version']}  ·  Generated from content.md")
        fp.add_run("\tPage ")
        add_field(fp, "PAGE")
        fp.add_run(" of ")
        add_field(fp, "NUMPAGES")


def _title_block(doc, meta):
    eyebrow = "  ·  ".join(x for x in (meta["_course"], meta["_week"], meta["_type"]) if x).upper()
    doc.add_paragraph(eyebrow, style="Eyebrow")
    doc.add_paragraph(meta["title"], style="Title")
    bits = [f"Version {meta['version']}"]
    if meta.get("duration_min"):
        bits.append(f"About {meta['duration_min']} minutes")
    bits.append(f"Module {meta['id']}")
    doc.add_paragraph("   |   ".join(bits), style="Doc Meta")


def build(module_dir, out_dir=DEFAULT_OUT) -> pathlib.Path:
    module_dir = pathlib.Path(module_dir).resolve()
    meta = module_meta(module_dir)
    source = (module_dir / meta.get("content", "content.md")).read_text(encoding="utf-8")

    doc = Document()
    # python-docx's template starts with one empty paragraph; remove it
    body = doc.element.body
    for p in list(body.findall(qn("w:p"))):
        body.remove(p)
    setup_styles(doc)
    sec = _page_setup(doc)
    _header_footer(sec, meta)

    cp = doc.core_properties
    cp.title, cp.subject = meta["title"], meta["id"]
    cp.keywords = f"{meta['_course']}; {meta['_week']}; v{meta['version']}"
    cp.author = meta["_course"]
    cp.comments = "Generated from content.md by compiler/build_docx.py. Edit the Markdown, not this file."

    _title_block(doc, meta)
    md = MarkdownIt("commonmark").enable("table")
    tree = SyntaxTreeNode(md.parse(source))
    r = Renderer(doc)
    for node in tree.children:
        r.block(node, Ctx())

    out_dir = pathlib.Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{module_dir.name}-v{meta['version']}.docx"
    doc.save(out)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Compile content.md to Word handouts.")
    ap.add_argument("modules", nargs="*", help="module folders, e.g. modules/cnit381-w2-docker")
    ap.add_argument("--all", action="store_true", help="every folder under modules/")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="output folder (default build/docx)")
    args = ap.parse_args(argv)
    dirs = sorted(p for p in MODULES.iterdir() if (p / "module.yaml").exists()) if args.all \
        else [pathlib.Path(m) for m in args.modules]
    if not dirs:
        if args.all:                       # a new course with no modules yet: nothing to build
            print(f"no modules under {MODULES}; nothing to build")
            return 0
        ap.error("give one or more module folders, or --all")
    for d in dirs:
        print(build(d, args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
