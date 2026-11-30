from __future__ import annotations

import pytest

from docmd.naming import MAX_NAME_LENGTH, dedupe, safe_output_name


def test_replaces_extension_with_md() -> None:
    assert safe_output_name("report.pdf") == "report.md"
    assert safe_output_name("archive.tar.gz") == "archive.tar.md"


@pytest.mark.parametrize(
    "name", ["CON", "con", "PRN", "AUX", "NUL", "COM1", "COM9", "LPT1", "LPT9"]
)
def test_reserved_names_are_defused(name: str) -> None:
    out = safe_output_name(f"{name}.docx")
    assert out == f"{name}_.md"
    assert out.split(".")[0].upper() not in {"CON", "PRN", "AUX", "NUL", "COM1", "LPT1"}


def test_reserved_name_with_extra_dots() -> None:
    # Windows also rejects "con.tar.md": the part before the first dot is what counts.
    assert safe_output_name("con.tar.gz") == "con_.tar.md"


def test_names_that_only_start_like_reserved_are_untouched() -> None:
    assert safe_output_name("console.docx") == "console.md"
    assert safe_output_name("COM10.docx") == "COM10.md"


def test_forbidden_characters_replaced() -> None:
    assert safe_output_name('a<b>c:d"e|f?g*h.docx') == "a_b_c_d_e_f_g_h.md"
    assert safe_output_name("tab\there\x00nul.docx") == "tab_here_nul.md"


def test_directory_components_dropped() -> None:
    assert safe_output_name("../../etc/passwd.txt") == "passwd.md"
    assert safe_output_name("C:\\Users\\me\\Quarterly.docx") == "Quarterly.md"


@pytest.mark.parametrize("original", ["name..docx", "name . .docx", "name .docx"])
def test_trailing_dots_and_spaces_trimmed(original: str) -> None:
    assert safe_output_name(original) == "name.md"


@pytest.mark.parametrize("original", ["", ".docx", "...", "   .pdf", "???.pdf"])
def test_empty_or_meaningless_stem_gets_fallback(original: str) -> None:
    out = safe_output_name(original)
    assert out.endswith(".md")
    assert out.removesuffix(".md").strip("._ ")


def test_length_capped() -> None:
    out = safe_output_name("x" * 400 + ".docx")
    assert len(out) == MAX_NAME_LENGTH
    assert out.endswith(".md")


def test_length_cap_does_not_leave_trailing_dot() -> None:
    stem = "a" * (MAX_NAME_LENGTH - 4) + "." + "b" * 10
    out = safe_output_name(stem + ".docx")
    assert len(out) <= MAX_NAME_LENGTH
    assert not out.removesuffix(".md").endswith((".", " "))


def test_unicode_preserved_and_normalised() -> None:
    assert safe_output_name("文書-тест.txt") == "文書-тест.md"
    decomposed = "Cafe\u0301.docx"  # e + combining acute
    assert safe_output_name(decomposed) == "Caf\u00e9.md"


def test_dedupe_appends_counter() -> None:
    assert dedupe(["report.md", "report.md", "report.md"]) == [
        "report.md",
        "report (2).md",
        "report (3).md",
    ]


def test_dedupe_is_case_insensitive() -> None:
    assert dedupe(["Report.md", "report.md"]) == ["Report.md", "report (2).md"]


def test_dedupe_avoids_collision_with_existing_counter_name() -> None:
    assert dedupe(["a (2).md", "a.md", "a.md"]) == ["a (2).md", "a.md", "a (3).md"]


def test_dedupe_leaves_unique_names_alone() -> None:
    assert dedupe(["a.md", "b.md"]) == ["a.md", "b.md"]
