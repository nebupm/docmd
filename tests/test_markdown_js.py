"""static/markdown.js: the parser behind the formatted "Preview" in the UI.

The parser is a pure function (text in, object tree out), so it runs here under Node without a
browser. What matters most is safety: a document's text can be anything, so the tree may only
hold a fixed set of node types, never raw HTML, and a link survives only if it is a web or
mail address. The DOM building in app.js is covered by the static checks in test_ui.py.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

import docmd

MD_JS = Path(docmd.__file__).parent / "static" / "markdown.js"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

SCRIPT = (
    "const md = require(process.argv[1]);"
    "const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));"
    "process.stdout.write(JSON.stringify(input.map((s) => md.parse(s))));"
)

BLOCKS = {"heading", "paragraph", "list", "code", "quote", "hr", "table"}
INLINES = {"text", "code", "strong", "em", "link", "image"}


def parse_all(*documents: str) -> list[list[dict[str, Any]]]:
    done = subprocess.run(
        ["node", "-e", SCRIPT, str(MD_JS)],
        input=json.dumps(list(documents)),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def parse(document: str) -> list[dict[str, Any]]:
    return parse_all(document)[0]


def inline_text(nodes: list[dict[str, Any]]) -> str:
    return "".join(n.get("v") or inline_text(n.get("c", [])) or n.get("alt", "") for n in nodes)


def walk(blocks: list[dict[str, Any]]):
    """Every block and inline node in a tree."""
    for block in blocks:
        yield "block", block
        for node in block.get("inline", []):
            yield from walk_inline(node)
        for item in block.get("items", []):
            yield from walk(item["blocks"])
        yield from walk(block.get("blocks", []))
        for cell in block.get("head", []):
            for node in cell:
                yield from walk_inline(node)
        for row in block.get("rows", []):
            for cell in row:
                for node in cell:
                    yield from walk_inline(node)


def walk_inline(node: dict[str, Any]):
    yield "inline", node
    for child in node.get("c", []):
        yield from walk_inline(child)


# --- blocks --------------------------------------------------------------------------------


def test_headings_have_levels_and_content() -> None:
    blocks = parse("# One\n\n### Three ###\n\n####### not a heading")
    assert [(b["type"], b.get("level")) for b in blocks] == [
        ("heading", 1),
        ("heading", 3),
        ("paragraph", None),
    ]
    assert inline_text(blocks[1]["inline"]) == "Three"


def test_wrapped_lines_join_into_one_paragraph_and_blank_lines_split_them() -> None:
    blocks = parse("first line\nsecond line\n\nnext paragraph")
    assert [inline_text(b["inline"]) for b in blocks] == [
        "first line second line",
        "next paragraph",
    ]


def test_crlf_and_empty_input() -> None:
    assert parse("") == [] and parse("\n  \n") == []
    assert [b["type"] for b in parse("# A\r\n\r\ntext")] == ["heading", "paragraph"]


def test_lists_nest_and_keep_wrapped_lines_with_their_item() -> None:
    (lst,) = parse("- a\n  wrapped\n  - b\n  - c\n- d")
    assert lst["type"] == "list" and not lst["ordered"] and len(lst["items"]) == 2
    first = lst["items"][0]["blocks"]
    assert inline_text(first[0]["inline"]) == "a wrapped"
    assert first[1]["type"] == "list" and len(first[1]["items"]) == 2


def test_ordered_lists_and_a_change_of_kind_starts_a_new_list() -> None:
    blocks = parse("1. one\n2. two\n\n- bullet")
    assert [(b["type"], b["ordered"]) for b in blocks] == [("list", True), ("list", False)]
    assert len(blocks[0]["items"]) == 2


def test_a_wrapped_line_starting_with_a_year_does_not_start_a_list() -> None:
    (paragraph,) = parse("prices were revised in\n2024. The new rates apply")
    assert paragraph["type"] == "paragraph"
    assert parse("intro\n1. first\n2. second")[1]["type"] == "list"  # a real list interrupts


def test_tables_have_header_alignment_and_padded_rows() -> None:
    (table,) = parse("| Name | Qty | Note |\n|:--|--:|:-:|\n| a \\| b | 3 |\n| c | 4 | x | extra |")
    assert table["type"] == "table"
    assert table["align"] == ["left", "right", "center"]
    assert [inline_text(c) for c in table["head"]] == ["Name", "Qty", "Note"]
    assert [inline_text(c) for c in table["rows"][0]] == ["a | b", "3", ""]  # padded
    assert len(table["rows"][1]) == 3  # a long row is cut to the header


def test_a_pipe_line_without_a_separator_row_is_just_text() -> None:
    (block,) = parse("| not | a table |\n| still | text |")
    assert block["type"] == "paragraph"


def test_fenced_code_is_kept_literally() -> None:
    (code,) = parse("```py\n# not a heading\n<script>alert(1)</script>\n**no bold**\n```")
    assert code == {
        "type": "code",
        "lang": "py",
        "text": "# not a heading\n<script>alert(1)</script>\n**no bold**",
    }
    assert parse("~~~\nx\n~~~")[0]["text"] == "x"
    assert parse("```\nnever closed\nstill code")[0]["text"] == "never closed\nstill code"


def test_quotes_and_rules() -> None:
    blocks = parse("> quoted **text**\n> more\n\n---\n\n* * *\n\n___")
    assert blocks[0]["type"] == "quote"
    assert [b["type"] for b in blocks[1:]] == ["hr", "hr", "hr"]
    assert blocks[0]["blocks"][0]["type"] == "paragraph"


# --- inline --------------------------------------------------------------------------------


def test_bold_italic_and_code() -> None:
    (p,) = parse("a **bold** and *it* and _it2_ and `code <b>` end")
    kinds = [n["t"] for n in p["inline"]]
    assert kinds == ["text", "strong", "text", "em", "text", "em", "text", "code", "text"]
    assert p["inline"][7]["v"] == "code <b>"


def test_escapes_unescape_and_snake_case_is_not_emphasis() -> None:
    (p,) = parse("keep \\_this\\_ and \\*that\\* and snake_case_name")
    assert inline_text(p["inline"]) == "keep _this_ and *that* and snake_case_name"
    assert all(n["t"] == "text" for n in p["inline"])


def test_unmatched_markers_stay_as_text() -> None:
    (p,) = parse("5 * 3 and **open only and a * b")
    assert inline_text(p["inline"]) == "5 * 3 and **open only and a * b"


def test_html_is_text_never_markup() -> None:
    (p,) = parse('<b>bold</b> <img src=x onerror="alert(1)"> <script>alert(1)</script>')
    assert [n["t"] for n in p["inline"]] == ["text"]
    assert (
        inline_text(p["inline"])
        == '<b>bold</b> <img src=x onerror="alert(1)"> <script>alert(1)</script>'
    )
    heading = parse("# <script>x</script>")[0]
    assert inline_text(heading["inline"]) == "<script>x</script>"


def test_only_web_and_mail_links_survive() -> None:
    (p,) = parse(
        "[web](https://example.org/a_(b)) [mail](mailto:a@b.co) [js](javascript:alert(1)) "
        "[JS](JAVASCRIPT:x) [data](data:text/html,x) [rel](../up) [file](file:///etc/passwd)"
    )
    links = [n for n in p["inline"] if n["t"] == "link"]
    assert [n["href"] for n in links] == ["https://example.org/a_(b)", "mailto:a@b.co"]
    text = inline_text(p["inline"])
    for label in ("js", "JS", "data", "rel", "file"):
        assert label in text  # the words stay, the unsafe address goes
    assert "javascript" not in json.dumps(p).lower() and "etc/passwd" not in json.dumps(p)


def test_images_become_a_placeholder_with_their_alt_text() -> None:
    (p,) = parse("see ![a chart](https://example.org/x.png) here")
    image = next(n for n in p["inline"] if n["t"] == "image")
    assert image == {"t": "image", "alt": "a chart"}
    assert "example.org" not in json.dumps(p)  # the address is never kept


# --- safety across everything --------------------------------------------------------------


HOSTILE = "\n".join(
    [
        "# <img src=x onerror=alert(1)>",
        "| <b>a</b> | [x](javascript:1) |",
        "|--|--|",
        "| `<i>` | ![<s>](data:x) |",
        "- <iframe src=//evil.example></iframe>",
        "> <svg onload=alert(1)>",
        "[<script>](javascript:alert(1))",
        "`unclosed <b>",
        "**<u>",
    ]
)


def test_the_tree_only_ever_holds_the_known_node_types() -> None:
    sample = (
        "# T\n\ntext **b** *i* `c` [l](https://example.org) ![i](x)\n\n"
        "- a\n  1. b\n\n| h |\n|--|\n| c |\n\n> q\n\n```\ncode\n```\n\n---\n\n" + HOSTILE
    )
    blocks = parse(sample)
    seen = {(kind, node.get("type") or node["t"]) for kind, node in walk(blocks)}
    assert {name for kind, name in seen if kind == "block"} <= BLOCKS
    assert {name for kind, name in seen if kind == "inline"} <= INLINES
    assert {"table", "list", "quote", "code", "hr", "heading", "paragraph"} <= {n for _, n in seen}


def test_hostile_text_never_becomes_a_link_or_a_node_with_markup() -> None:
    dumped = json.dumps(parse(HOSTILE))
    assert '"href"' not in dumped  # no link at all survives in this document
    for _, node in walk(parse(HOSTILE)):
        assert set(node) <= {
            "type",
            "t",
            "v",
            "c",
            "alt",
            "href",
            "level",
            "inline",
            "ordered",
            "items",
            "blocks",
            "lang",
            "text",
            "align",
            "head",
            "rows",
        }


def test_every_link_href_in_any_tree_is_safe() -> None:
    blocks = parse("[a](https://example.org) [b](http://example.org) [c](mailto:x@y.zz) [d](x:y)")
    hrefs = [n["href"] for kind, n in walk(blocks) if kind == "inline" and n["t"] == "link"]
    assert hrefs == ["https://example.org", "http://example.org", "mailto:x@y.zz"]


# --- what the engines actually write -------------------------------------------------------


def test_docling_style_output_with_a_wide_table_and_escaped_underscores() -> None:
    text = (
        "## 1. Specs & Range Comparison\n\n"
        "| Bike                | Price (UK)  | Range |\n"
        "|---------------------|-------------|-------|\n"
        "| Raleigh Motus Tour  | £2,499-2,599 | ~35-45mi |\n"
        "| Cube\\_Kathmandu     | £3,499      | ~55-70mi |\n\n"
        "<!-- image -->\n"
    )
    heading, table, note = parse(text)
    assert inline_text(heading["inline"]) == "1. Specs & Range Comparison"
    assert len(table["rows"]) == 2 and inline_text(table["rows"][1][0]) == "Cube_Kathmandu"
    assert inline_text(note["inline"]) == "<!-- image -->"  # shown as text, never dropped


def test_a_large_table_parses_quickly_enough() -> None:
    rows = "\n".join(f"| row {i} | value **{i}** | `x{i}` |" for i in range(5000))
    (table,) = parse(f"| a | b | c |\n|---|---|---|\n{rows}")
    assert len(table["rows"]) == 5000
