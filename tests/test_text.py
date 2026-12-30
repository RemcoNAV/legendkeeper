import pytest
from fake_legendkeeper import check

import text


def p(*runs):
    return {"kind": "paragraph", "content": [{"text": r} if isinstance(r, str) else r for r in runs]}


BLOCK = {"$ref": "#/components/schemas/Block"}

KEPT = [
    p("Plain text."),
    p("A ", {"text": "bold", "bold": True}, " and ", {"text": "both", "bold": True, "italic": True}, "."),
    p({"text": "Trailing space ", "bold": True}, "after"),
    p({"text": "gone", "strike": True}, " ", {"text": "co`de", "code": True}),
    p("See ", {"text": "the map", "link": "https://example.com/a_(b)?x=1&y=2"}, "."),
    p("Ruled by ", {"mention": {"resourceId": "vess", "name": "Vess"}}, "."),
    p("Ruled by ", {"mention": {"resourceId": "vess", "name": "Vess", "text": "the smuggler"}}, "."),
    p("One", {"break": True}, "two"),
    p("# not a heading"), p("- not a list"), p("1. not a list"), p("> not a quote"), p(":::secret"), p("{#x}"),
    p("2 * 3 * 4, snake_case_name, [brackets], <b>, a | b, ~~no~~, &amp; C:\\dir"),
    {"kind": "heading", "level": 3, "content": [{"text": "Harbour"}]},
    {"kind": "rule"},
    {"kind": "code", "text": "a\n```\nb", "language": "txt"},
    {"kind": "quote", "children": [p("One"), p("Two")]},
    {"kind": "bulletList", "children": [
        {"kind": "listItem", "children": [p("One"), {"kind": "orderedList", "children": [
            {"kind": "listItem", "children": [p("Deep")]}]}]},
        {"kind": "listItem", "children": [p("Two")]}]},
    {"kind": "orderedList", "start": 9, "children": [
        {"kind": "listItem", "children": [p("Nine")]},
        {"kind": "listItem", "children": [p("Ten"), {"kind": "bulletList", "children": [
            {"kind": "listItem", "children": [p("Deep")]}]}]}]},
    {"kind": "taskList", "children": [
        {"kind": "taskItem", "checked": True, "content": [{"text": "Done"}]},
        {"kind": "taskItem", "checked": False, "content": [{"text": "Find "}, {"text": "Vess", "bold": True}]}]},
    {"kind": "table", "children": [
        {"kind": "tableRow", "children": [{"kind": "tableCell", "header": True, "children": [p("Name")]},
                                          {"kind": "tableCell", "header": True, "children": [p("AC")]}]},
        {"kind": "tableRow", "children": [{"kind": "tableCell", "children": [p("Vess | captain")]},
                                          {"kind": "tableCell", "children": [p("15")]}]}]},
    {"kind": "secret", "children": [p("She lies."), {"kind": "callout", "tone": "warning", "children": [
        p("Really.")]}, p("")]},
    {"kind": "expand", "title": "History", "children": [p("Old.")]},
]

LOST = [
    p({"text": "red", "color": "#ff0000"}),
    p({"text": "x", "underline": True}),
    p({"icon": {"name": "fas fa-heart"}}),
    {**p("centred"), "align": "center"},
    {"kind": "callout", "tone": "custom", "icon": "dog", "children": [p("x")]},
    {"kind": "secret", "layout": "wrapRight", "width": 40, "children": [p("x")]},
    {"kind": "keyValue", "rows": [{"key": "AC", "content": [{"text": "15"}]}]},
    {"kind": "infobox", "rows": []},
    {"kind": "unsupported", "id": "u"},
    {"kind": "secret", "children": [{"kind": "unsupported", "id": "u"}]},
    {"kind": "layout", "children": [{"kind": "layoutColumn", "children": [p("x")]}]},
]


@pytest.mark.parametrize("block", KEPT, ids=lambda b: text.to_markdown([b])[:25])
def test_what_claude_reads_can_be_written_back_unchanged(block):
    check(BLOCK, block)
    again = text.from_markdown(text.to_markdown([block]))
    assert [text._normal(b) for b in again] == [text._normal(block)]
    for written in again:
        check(BLOCK, written)
    assert text.survives(block)


@pytest.mark.parametrize("block", LOST, ids=lambda b: b["kind"])
def test_what_would_be_lost_is_noticed(block):
    check(BLOCK, block)
    assert text.to_markdown([block])
    assert not text.survives(block)


@pytest.mark.parametrize("markdown", [
    ":::secret\nShe lies.",
    "::::secret\n:::note\nx\n::::",
    ":::secret\nx\n:::\n\nMore.\n:::",
    ":::spoiler\nx\n:::",
    ":::expand\nx\n:::",
    "![x](https://example.com/x.png)",
    "[x](notes.md)",
    ":::secret\n```\n:::\nstill open\n```",
    "Text\n\n    :::secret\n    She lies.\n    :::",
    "> :::secret\n> She lies.\n> :::\n\n:::secret\nx",
])
def test_unclear_text_is_refused(markdown):
    with pytest.raises(text.TextError):
        text.from_markdown(markdown)


def test_secret_stays_one_block_between_open_text():
    kinds = [b["kind"] for b in text.from_markdown("Open.\n:::secret\nHidden.\n\n- also\n:::\nOpen again.")]
    assert kinds == ["paragraph", "secret", "paragraph"]


def test_a_secret_indented_in_a_list_does_not_leak():
    blocks = text.from_markdown("- One\n  :::secret\n  Hidden.\n  :::")
    assert blocks[0]["children"][0]["children"][1]["kind"] == "secret"


def test_ids_that_are_copied_back_do_not_become_text():
    assert text.from_markdown("{#b1}\nHello") == [p("Hello")]


def test_html_is_plain_text():
    assert text.from_markdown("<script>x</script>")[0]["content"] == [{"text": "<script>x</script>"}]
