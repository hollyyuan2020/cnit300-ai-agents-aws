"""Tests for the content.md -> docx compiler. Every module must build, and nothing in
content.md may be lost on the way (headings, steps, code lines, links, table cells)."""
import pathlib, re

import pytest
from docx import Document
from docx.oxml.ns import qn
from markdown_it import MarkdownIt
from markdown_it.tree import SyntaxTreeNode

from compiler import build_docx as b

ROOT = pathlib.Path(__file__).resolve().parents[1]
from testkit import FIX                                    # sample modules (fixtures/)
MODULE_DIRS = sorted(p for p in (FIX / "modules").iterdir() if (p / "module.yaml").exists())


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _doc_text(doc) -> str:
    parts = [p.text for p in doc.paragraphs]
    for t in doc.tables:
        for row in t.rows:
            parts += [c.text for c in row.cells]
    return "\n".join(parts)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    out = tmp_path_factory.mktemp("docx")
    return {d.name: b.build(d, out) for d in MODULE_DIRS}


@pytest.mark.parametrize("module_dir", MODULE_DIRS, ids=lambda p: p.name)
def test_builds_and_keeps_all_content(built, module_dir):
    path = built[module_dir.name]
    meta = b.module_meta(module_dir)
    assert path.name == f"{module_dir.name}-v{meta['version']}.docx"
    doc = Document(path)                                   # reopens: the package is well formed
    text = _norm(_doc_text(doc))
    tree = SyntaxTreeNode(MarkdownIt("commonmark").enable("table").parse(
        (module_dir / "content.md").read_text(encoding="utf-8")))

    def check(node):
        if node.type == "fence":
            for line in node.content.splitlines():
                if line.strip():
                    assert _norm(line) in text, f"code line lost: {line!r}"
        elif node.type == "inline":
            def flat(n):                                   # text inside bold/italic/links too
                if n.type in ("text", "code_inline"):
                    return n.content
                if n.type in ("softbreak", "hardbreak"):
                    return " "
                return "".join(flat(c) for c in n.children or [])
            plain = flat(node)
            for piece in re.split(r"\s{2,}", plain):
                if piece.strip():
                    assert _norm(piece)[:40] in text, f"text lost: {piece[:60]!r}"
        for c in node.children or []:
            check(c)
    check(tree)

    # title block, from module.yaml
    styles = [p.style.name for p in doc.paragraphs[:3]]
    assert styles == ["Eyebrow", "Title", "Doc Meta"]
    assert doc.paragraphs[1].text == meta["title"]
    assert f"Version {meta['version']}" in doc.paragraphs[2].text
    # headings use the built-in styles (navigation pane / TOC)
    h2 = [p.text for p in doc.paragraphs if p.style.name == "Heading 2"]
    md_h2 = [_norm("".join(c.content for c in n.children[0].children))
             for n in tree.children if n.type == "heading" and n.tag == "h2"]
    assert h2 == md_h2


def test_each_numbered_list_has_its_own_definition(built):
    """Steps restart at 1 in every list: one abstractNum per ordered list."""
    doc = Document(built["cnit381-w2-docker"])
    numbering = doc.part.numbering_part.element
    abs_by_num = {n.get(qn("w:numId")): n.find(qn("w:abstractNumId")).get(qn("w:val"))
                  for n in numbering.findall(qn("w:num"))}
    used = []
    for p in doc.paragraphs:
        numpr = p._p.pPr.find(qn("w:numPr")) if p._p.pPr is not None else None
        if numpr is not None:
            used.append(numpr.find(qn("w:numId")).get(qn("w:val")))
    ordered_abs = set()
    for a in numbering.findall(qn("w:abstractNum")):
        fmt = a.find(qn("w:lvl")).find(qn("w:numFmt")).get(qn("w:val"))
        if fmt == "decimal":
            ordered_abs.add(a.get(qn("w:abstractNumId")))
    ordered_nums = {n for n in set(used) if abs_by_num[n] in ordered_abs}
    assert len(ordered_nums) >= 8                          # w2 has 8 numbered lists
    assert len({abs_by_num[n] for n in ordered_nums}) == len(ordered_nums)


def test_links_are_real_hyperlinks(built):
    doc = Document(built["cnit381-w2-docker"])
    targets = {r.target_ref for r in doc.part.rels.values() if r.reltype.endswith("/hyperlink")}
    assert "https://www.docker.com/products/docker-desktop/" in targets


def test_code_blocks_use_the_code_style_and_tables_repeat_header(built):
    doc = Document(built["cnit381-w4-cicd"])
    code = [p for p in doc.paragraphs if p.style.name == "Code Block"]
    assert any("git switch -c config-pipeline" in p.text for p in code)
    t = doc.tables[0]
    assert t.rows[0]._tr.trPr.find(qn("w:tblHeader")) is not None
    assert [c.text for c in t.rows[0].cells] == ["File", "Role"]


def test_footer_has_version_and_page_fields(built):
    doc = Document(built["cnit381-w12-ai-agent"])
    footer = doc.sections[0].footer.paragraphs[0]
    assert "v1.0" in footer.text and "Generated from content.md" in footer.text
    instrs = [f.get(qn("w:instr")) for f in footer._p.findall(qn("w:fldSimple"))]
    assert instrs == ["PAGE", "NUMPAGES"]
    assert doc.sections[0].different_first_page_header_footer


def test_all_with_no_modules_builds_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(b, "MODULES", tmp_path)          # a new course: modules/ is empty
    assert b.main(["--all", "--out", str(tmp_path / "out")]) == 0
    assert "nothing to build" in capsys.readouterr().out

