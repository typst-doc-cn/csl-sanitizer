"""CSL normalization routines."""

import xml.etree.ElementTree as ET
from collections.abc import Generator
from enum import StrEnum

from .csl import CslStyle
from .util import Message, ns


class Kind(StrEnum):
    """Kinds of normalization."""

    # The following should be synced with indexing.css
    Follow_CSL_spec = "[Follow CSL spec]"
    Discard_CSL_M = "[Discard CSL-M extension]"
    Fix_CSL_M_deprecated = "[Fix CSL-M deprecated extension]"
    Discard_citeproc_js = "[Discard citeproc-js extension]"
    Discard_zotero_chinese = "[Discard zotero-chinese convention]"
    Discard_unknown = "[Discard unknown extension]"


def normalize_csl(style: CslStyle) -> Generator[Message, None, None]:
    """Normalize `<style>` in a CSL in place."""
    # From parsing to validity, from common to uncommon

    # Fix "data did not match any variant of untagged enum Term" and subsequent "unknown variant `…`, expected one of `et al`, `et-al`, `and others`, `and-others`"
    yield from remove_citation_range_delimiter_terms(style)
    yield from remove_large_long_ordinal_terms(style)

    # Fix "unknown variant `institution`, expected one of `name`, `et-al`, `label`, `substitute`"
    yield from remove_institution_in_names(style)

    # Fix "unknown variant ``, expected one of `lowercase`, `uppercase`, `capitalize-first`, `capitalize-all`, `sentence`, `title`"
    yield from drop_empty_text_case_attrs(style)
    # Fix "data did not match any variant of untagged enum TextTarget"
    yield from fix_deprecated_term_unpublished(style)
    # Fix "invalid locator"
    yield from lowercase_locator_attrs(style)

    # Fix "data did not match any variant of untagged enum Variable" and "data did not match any variant of untagged enum TextTarget"
    yield from replace_nonstandard_original_variables(style)
    yield from remove_nonstandard_variables(style)

    # Fix "data did not match any variant of untagged enum Term" and "unknown variant `…`, expected one of `author`, `chair`, `collection-editor`, `compiler`, `composer`, `container-author`, `contributor`, `curator`, `director`, `editor`, `editorial-director`, `editor-translator`, `editortranslator`, `executive-producer`, `guest`, `host`, `illustrator`, `interviewer`, `narrator`, `organizer`, `original-author`, `performer`, `producer`, `recipient`, `reviewed-author`, `script-writer`, `series-creator`, `translator`"
    yield from remove_nonstandard_name_variables(style)

    # Fix "missing field `$value`"
    yield from drop_empty_else_branches(style)
    yield from drop_empty_groups(style)
    yield from fill_empty_layouts(style)

    # Fix "duplicate field `layout`"
    yield from remove_duplicate_layouts(style)


def remove_duplicate_layouts(style: CslStyle) -> Generator[Message, None, None]:
    """Remove additional `<layout>` elements in `<bibliography>` and `<citation>`.

    They are specified in the CSL-M extension.
    https://citeproc-js.readthedocs.io/en/latest/csl-m/index.html#cs-layout-extension
    """
    for tag in ["bibliography", "citation"]:
        elem = style.find(f"cs:{tag}", ns)
        if elem is None:
            # <citation> must appear, but <bibliography> is optional.
            assert tag != "citation"
            continue

        for layout in elem.findall("cs:layout", ns):
            if (lang := layout.get("locale")) is not None:
                elem.remove(layout)
                yield f"Removed the localized ({lang}) layout for {tag}. {Kind.Discard_CSL_M}"
        assert len(elem.findall("cs:layout", ns)) == 1


def remove_citation_range_delimiter_terms(
    style: CslStyle,
) -> Generator[Message, None, None]:
    """Remove `<term name="citation-range-delimiter">`.

    This is an undocumented feature of citeproc-js.
    https://github.com/zotero-chinese/styles/discussions/439
    https://github.com/zotero-chinese/csl-m-schema-rng/blob/31461c910231fc0749044bae9780e5a69f734558/patches/csl-schema.patch#L23-L26
    """
    for locale in style.findall(
        ".//cs:term[@name='citation-range-delimiter']/../..", ns
    ):
        terms = locale.find("cs:terms", ns)
        assert terms is not None
        # There is at most one such `<term>`, so we use `find` instead of `findall`.
        term = terms.find("cs:term[@name='citation-range-delimiter']", ns)
        assert term is not None

        terms.remove(term)
        if len(terms) == 0:
            locale.remove(terms)
            # For simplicity, keep the `<locale>` even if it might become empty now.
            yield f"Removed the term citation-range-delimiter ({term.text}) and its wrapping tag. {Kind.Discard_citeproc_js}"
        else:
            yield f"Removed the term citation-range-delimiter ({term.text}). {Kind.Discard_citeproc_js}"


def remove_large_long_ordinal_terms(
    style: CslStyle,
) -> Generator[Message, None, None]:
    """Remove `<term name="long-ordinal-{n}">` where n > 10.

    This might be an undocumented feature of citeproc-js.
    https://docs.citationstyles.org/en/stable/specification.html#long-ordinals
    """
    for locale in style.findall(".//cs:term[@name]/../..", ns):
        terms = locale.find("cs:terms", ns)
        assert terms is not None

        for term in terms.findall("./cs:term[@name]", ns):
            if (name := term.get("name")) in ["long-ordinal-11", "long-ordinal-12"]:
                terms.remove(term)
                if len(terms) == 0:
                    locale.remove(terms)
                    # For simplicity, keep the `<locale>` even if it might become empty now.
                    yield f"Removed the term {name} ({term.text}) and its wrapping tag. {Kind.Discard_unknown}"
                else:
                    yield f"Removed the term {name} ({term.text}). {Kind.Discard_unknown}"


def remove_institution_in_names(
    style: CslStyle,
) -> Generator[Message, None, None]:
    """Remove `<institution>` in `<names>`.

    This is specified in the CSL-M extension.
    https://citeproc-js.readthedocs.io/en/latest/csl-m/index.html#cs-institution-and-friends-extension
    """
    for macro in style.findall("cs:macro", ns):
        for names in macro.findall(".//cs:institution/..", ns):
            institution = names.find("./cs:institution", ns)
            assert institution is not None

            names.remove(institution)
            yield f"Removed the institution in names of a macro ({macro.get('name')}). {Kind.Discard_CSL_M}"


def replace_nonstandard_original_variables(
    style: CslStyle,
) -> Generator[Message, None, None]:
    """Replace non-standard `original-*` variables like `original-container-title` with un-original ones.

    They are zotero-chinese conventions.
    https://github.com/zotero-chinese/styles/pull/518
    https://github.com/zotero-chinese/csl-m-schema-rng/blob/31461c910231fc0749044bae9780e5a69f734558/patches/csl-schema.patch#L39-L42
    https://github.com/zotero-chinese/csl-m-schema-rng/blob/31461c910231fc0749044bae9780e5a69f734558/patches/csl-schema.patch#L53-L58
    """
    for macro in style.findall("cs:macro", ns):
        for ref in macro.findall(".//*[@variable]", ns):
            raw = ref.get("variable")
            assert raw is not None

            # `<if variable="…" match="…">` might contain multiple variables
            variables = raw.split()
            for i in range(len(variables)):
                v = variables[i]
                if v in [
                    # “中文 style 仓库规定此变量以实现中英同时输出”
                    "original-container-title",
                    "original-container-title-short",
                    "original-event-title",
                    # “中文文献对应的英文翻译”
                    "original-event-place",  # 会议地点
                    "original-genre",  # 学位论文类型
                    "original-issue",  # 增刊
                    "original-jurisdiction",  # 专利国别
                    "original-status",  # 出版状态（如“in press”）
                ]:
                    repl = v.removeprefix("original-")
                    variables[i] = repl
                    yield f"Replaced the variable `{v}` with `{repl}` in a macro ({macro.get('name')}). {Kind.Discard_zotero_chinese}"
            ref.set("variable", " ".join(variables))


def remove_nonstandard_variables(
    style: CslStyle,
) -> Generator[Message, None, None]:
    """Remove non-standard variables like `nationality`.

    Date and name variables are not covered here.

    They are zotero-chinese conventions.
    - `dynasty` and `nationality`
      https://github.com/zotero-chinese/csl-m-schema-rng/blob/31461c910231fc0749044bae9780e5a69f734558/patches/csl-schema.patch#L50-L52
    - `CSTR`
      https://github.com/zotero-chinese/csl-m-schema-rng/blob/4e791b375fd39bc5fea42b0e108c4458c53642d3/patches/csl-schema.patch#L50
      [GB/T 32843—2016《科技资源标识》](https://std.samr.gov.cn/gb/search/gbDetailed?id=71F772D81092D3A7E05397BE0A0AB82A)
    """
    for macro in style.findall("cs:macro", ns):
        for var in ["dynasty", "nationality"]:
            for parent in macro.findall(f".//*[@variable='{var}']/..", ns):
                text = parent.find(f"./*[@variable='{var}']", ns)
                assert text is not None

                parent.remove(text)
                yield f"Removed a reference to the variable `{var}` in a macro ({macro.get('name')}). {Kind.Discard_zotero_chinese}"

        for choose in macro.findall(".//cs:else-if[@variable='CSTR']/..", ns):
            branch = choose.find("./*[@variable='CSTR']", ns)
            assert branch is not None

            choose.remove(branch)
            yield f"Removed a reference to the variable `CSTR` in a macro ({macro.get('name')}). {Kind.Discard_zotero_chinese}"

        for branch in macro.findall(".//cs:else-if[@variable='CSTR DOI URL']", ns):
            branch.set("variable", "DOI URL")
            yield f"Removed a reference to the variable `CSTR` in a macro ({macro.get('name')}). {Kind.Discard_zotero_chinese}"

        for group in macro.findall(".//cs:if[@variable='CSTR']/../..", ns):
            choose = group.find("./cs:choose/cs:if[@variable='CSTR']/..", ns)
            assert choose is not None

            not_implemented = NotImplementedError(
                f"Cannot handle complex `<choose>` structures in the macro {macro.get('name')} yet."
            )

            if choose and choose[0].tag is ET.Comment:
                # Remove the comment for the `<if>`.
                assert choose[0].text and choose[0].text.strip() == "扩展：CSTR"
                choose.remove(choose[0])

            match len(choose):
                case 2:
                    # For `<choose>` with only `<if>` and `<else>`, move the `<else>` branch up.
                    else_branch = choose.find("cs:else", ns)
                    assert else_branch is not None
                    assert len(else_branch) > 0

                    if len(else_branch) > 1:
                        raise not_implemented

                    index = list(group).index(choose)
                    group.remove(choose)
                    group.insert(index, else_branch[0])
                    yield f"Removed a reference to the variable `CSTR` and its wrapping tags in a macro ({macro.get('name')}). {Kind.Discard_zotero_chinese}"
                case _:
                    raise not_implemented


def remove_nonstandard_name_variables(
    style: CslStyle,
) -> Generator[Message, None, None]:
    """Remove the non-standard name variable `commenter` and the corresponding `<term>`.

    This is specified in the CSL-M extension.
    https://citeproc-js.readthedocs.io/en/latest/csl-m/index.html#commenter-extension
    """
    var = "commenter"

    # Remove `<term name="commenter">`.
    for terms in style.findall(".//cs:term[@name='commenter']/..", ns):
        term = terms.find("cs:term[@name='commenter']", ns)
        assert term is not None

        terms.remove(term)
        yield f"Removed the term {var} ({term.text}). {Kind.Discard_CSL_M}"

    # Remove it from `<names>`.
    for macro in style.findall("cs:macro", ns):
        for names in macro.findall(
            f".//cs:names[@variable='original-author compiler {var}']", ns
        ):
            raw = names.get("variable")
            assert raw is not None

            rest_vars = " ".join(v for v in raw.split() if v != var)
            assert rest_vars
            names.set("variable", rest_vars)
            yield f"Removed a reference to the name variable `{var}` in a macro ({macro.get('name')}). {Kind.Discard_CSL_M}"


def fix_deprecated_term_unpublished(
    style: CslStyle,
) -> Generator[Message, None, None]:
    """Fix the deprecated term `unpublished` with the value `Unpublished`.

    This is specified in the CSL-M extension, but deprecated.
    https://citeproc-js.readthedocs.io/en/latest/csl-m/index.html#unpublished-extension
    """
    for macro in style.findall("cs:macro", ns):
        for text in macro.findall(".//cs:text[@term='unpublished']", ns):
            del text.attrib["term"]
            text.set("value", "Unpublished")

            yield f"Fix the deprecated term `unpublished` with the value `Unpublished` in a macro ({macro.get('name')}). {Kind.Fix_CSL_M_deprecated}"


def drop_empty_text_case_attrs(
    style: CslStyle,
) -> Generator[Message, None, None]:
    """Drop empty `text-case` attributes.

    Follow the CSL specification strictly.
    https://docs.citationstyles.org/en/stable/specification.html#text-case
    """
    for macro in style.findall("cs:macro", ns):
        for elem in macro.findall(".//*[@text-case='']", ns):
            del elem.attrib["text-case"]

            yield f"Dropped the empty text-case attribute in a macro ({macro.get('name')}). {Kind.Follow_CSL_spec}"


def drop_empty_else_branches(
    style: CslStyle,
) -> Generator[Message, None, None]:
    """Drop empty `<else>` branches.

    Follow the CSL specification strictly.
    > As an empty `cs:else` element would be superfluous, `cs:else` must contain at least one rendering element.
    https://docs.citationstyles.org/en/stable/specification.html#choose
    """
    for macro in style.findall("cs:macro", ns):
        for choose in macro.findall(".//cs:else/..", ns):
            for else_branch in choose.findall("cs:else", ns):
                if all(child.tag is ET.Comment for child in else_branch):
                    # If it has no child or has only comments
                    choose.remove(else_branch)
                    yield f"Dropped the empty `<else>` branch in a macro ({macro.get('name')}). {Kind.Follow_CSL_spec}"


def drop_empty_groups(
    style: CslStyle,
) -> Generator[Message, None, None]:
    """Drop empty `<group>` elements.

    Follow the CSL specification strictly.
    > The `cs:group` rendering element must contain one or more rendering elements (with the exception of `cs:layout`).
    https://docs.citationstyles.org/en/stable/specification.html#choose
    """
    for macro in style.findall("cs:macro", ns):
        for parent in macro.findall(".//cs:group/..", ns):
            for group in parent.findall("cs:group", ns):
                if all(child.tag is ET.Comment for child in group):
                    # If it has no child or has only comments
                    parent.remove(group)
                    yield f"Dropped an empty `<group>` in a macro ({macro.get('name')}). {Kind.Follow_CSL_spec}"


def fill_empty_layouts(
    style: CslStyle,
) -> Generator[Message, None, None]:
    """Fill empty `<layout>` elements with empty `<text>` elements.

    Follow the CSL specification strictly.
    > The `cs:layout` rendering element is a required child element of `cs:citation` and `cs:bibliography`.
    > It must contain one or more of the other rendering elements described below…
    https://docs.citationstyles.org/en/stable/specification.html#layout-1
    """
    for tag in ["bibliography", "citation"]:
        elem = style.find(f"cs:{tag}", ns)
        if elem is None:
            # <citation> must appear, but <bibliography> is optional.
            assert tag != "citation"
            continue

        for layout in elem.findall("cs:layout", ns):
            if len(layout) == 0:
                ET.SubElement(layout, "text", {"value": ""})
                yield f"Fill the empty `<layout>` with an empty `<text>` for {tag}. {Kind.Follow_CSL_spec}"


def lowercase_locator_attrs(
    style: CslStyle,
) -> Generator[Message, None, None]:
    """Convert locator attributes to lowercase.

    Follow the CSL specification strictly.
    https://docs.citationstyles.org/en/stable/specification.html#locators
    """
    for macro in style.findall("cs:macro", ns):
        for elem in macro.findall(".//*[@locator]", ns):
            if (locator := elem.get("locator")) and locator != locator.lower():
                elem.set("locator", locator.lower())

                yield f"Lowercased the locator attribute ({locator} → {locator.lower()}) in a macro ({macro.get('name')}). {Kind.Follow_CSL_spec}"
