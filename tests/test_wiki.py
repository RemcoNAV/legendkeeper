import re

import httpx2
import pytest


def p(words, **more):
    return {"kind": "paragraph", "content": [{"text": words}], **more}


@pytest.fixture
def wiki(lk):
    lk.add("harbour", "Harbour", [
        p("A busy port.", id="intro"),
        {"kind": "secret", "id": "sec", "children": [p("Smugglers rule it.", id="deep")]},
        {"kind": "unsupported", "id": "odd"},
        {"kind": "paragraph", "id": "red", "content": [{"text": "Red", "color": "#ff0000"}]},
    ], tags=["Place"], aliases=["The Docks"],
        properties=[{"kind": "keyValue", "id": "kv", "title": "Facts", "isHidden": True,
                     "rows": [{"key": "Ruler", "content": [{"text": "Vess"}]}]}])
    lk.add("vess", "Vess", [p("A smuggler.")], parentId="harbour", isHidden=True)
    return lk


HARBOUR = {"page_id": "harbour", "tab_id": "doc-harbour", "version": "v1"}


def twice(claude, tool, **arguments):
    preview = claude.use(tool, **arguments)
    assert preview.startswith("PREVIEW. Nothing has been changed.")
    code = re.search(r"preview_code: (\w+)$", preview)[1]
    return preview, claude.use(tool, **arguments, preview_code=code)


READERS = {"check_connection", "search", "list_pages", "read_page"}


def test_writing_is_off_unless_switched_on(connect):
    assert connect(ALLOW_WRITING="false").tools() == READERS
    assert connect().tools() == READERS | {"create_page", "add_to_page", "edit_block"}
    with pytest.raises(ValueError):
        connect(ALLOW_WRITING="yes please")


def test_read_only_refuses_a_write_that_is_tried_anyway(connect, wiki):
    claude = connect(ALLOW_WRITING="false")
    response = claude.post("tools/call", {"name": "create_page", "arguments": {"name": "x", "markdown": "x"}})
    assert "error" in response.text.lower()
    assert not wiki.writes()


def test_reading(claude, wiki):
    assert "Eldertest" in claude.use("check_connection")
    assert "Vess (id: vess)" in claude.use("search", query="vess")
    assert "Nothing found" in claude.use("search", query="zzz")
    outline = claude.use("list_pages")
    assert "- Harbour (id: harbour) tags: Place also called: The Docks\n  - Vess (id: vess) [HIDDEN" in outline
    assert claude.use("list_pages", parent_id="harbour").startswith("- Vess")
    page = claude.use("read_page", page_id="harbour")
    for part in ("version: v1", "{#intro}\nA busy port.", ":::secret\n{#deep}\nSmugglers rule it.\n:::",
                 "**Facts** [HIDDEN FROM PLAYERS]\n- **Ruler:** Vess", "does not show"):
        assert part in page
    vess = claude.use("read_page", page_id="vess")
    assert "# Vess [HIDDEN FROM PLAYERS]" in vess and "inside: Harbour (id: harbour)" in vess
    assert "cannot find" in claude.use("read_page", page_id="nope", fails=True)


def test_large_wiki_and_long_page(claude, lk):
    for number in range(1500):
        lk.add(f"n{number:04}", f"Page {number}", parentId=f"n{number // 100 * 100:04}" if number % 100 else None) \
            if number % 100 else lk.add(f"n{number:04}", f"Page {number}")
    outline = claude.use("list_pages")
    assert outline.count("\n") < 620 and "99 pages below" in outline
    lk.add("long", "Long", [p("x" * 9000, id=f"l{i}") for i in range(12)])
    first = claude.use("read_page", page_id="long")
    go_on = re.search(r"from_block: (\w+)\)", first)[1]
    rest = claude.use("read_page", page_id="long", tab_id="doc-long", from_block=go_on)
    assert set(re.findall(r"\{#(l\d+)\}", first + rest)) == {f"l{i}" for i in range(12)}


def test_new_page_is_previewed_and_hidden(claude, wiki):
    preview, done = twice(claude, "create_page", name="Mira", markdown="A sailor.\n\n:::secret\nA spy.\n:::",
                          parent_id="harbour", tags=["NPC"])
    assert "cannot see it" in preview and "inside Harbour" in preview and "A spy." in preview
    assert "HIDDEN FROM PLAYERS" in done
    page = next(page for page in wiki.pages.values() if page["name"] == "Mira")
    assert page["isHidden"] and page["parentId"] == "harbour" and page["tags"] == ["NPC"]
    assert len(wiki.writes()) == 1


def test_visible_page_and_double_name_are_pointed_out(claude, wiki):
    preview = claude.use("create_page", name="vess", markdown="x", visible_to_players=True)
    assert "CAN SEE" in preview and "already exists (id: vess)" in preview


def test_a_page_that_was_not_hidden_is_reported(claude, wiki):
    wiki.hides = False
    _, done = twice(claude, "create_page", name="Mira", markdown="x")
    assert "did NOT hide" in done


def test_a_code_only_fits_the_change_that_was_previewed(claude, wiki):
    code = claude.use("add_to_page", **HARBOUR, markdown="One.")[-12:]
    again = claude.use("add_to_page", **HARBOUR, markdown="Two.", preview_code=code)
    assert "does not belong" in again
    assert "does not belong" in claude.use("add_to_page", **HARBOUR, markdown="One.", preview_code="yes é")
    assert not wiki.writes()


def test_adding_keeps_order_and_everything_else(claude, wiki):
    preview, done = twice(claude, "add_to_page", **HARBOUR, markdown="## New\n\nOne.\n\n- Two", after_block="intro")
    assert "CAN SEE this" in preview and "after: A busy port." in preview
    blocks = wiki.docs["doc-harbour"]["blocks"]
    assert [b["kind"] for b in blocks] == [
        "paragraph", "heading", "paragraph", "bulletList", "secret", "unsupported", "paragraph"]
    assert blocks[6]["content"][0]["color"] == "#ff0000"
    assert wiki.docs["doc-harbour"]["version"] in done


def test_adding_inside_a_secret_stays_there(claude, wiki):
    preview, _ = twice(claude, "add_to_page", **HARBOUR, markdown="Vess leads them.", after_block="deep")
    assert "hidden from them" in preview
    assert len(wiki.docs["doc-harbour"]["blocks"][1]["children"]) == 2


def test_edit_one_block(claude, wiki):
    preview, _ = twice(claude, "edit_block", **HARBOUR, block_id="intro", markdown="A **quiet** port.")
    assert "BEFORE:\nA busy port." in preview and "AFTER:\nA **quiet** port." in preview
    assert wiki.docs["doc-harbour"]["blocks"][0]["content"][1] == {"text": "quiet", "bold": True}


@pytest.mark.parametrize("block_id, markdown, reason", [
    ("red", "Red", "would lose"),
    ("odd", "x", "would lose"),
    ("sec", "Smugglers rule it.", "show a secret"),
    ("intro", "One.\n\nTwo.", "one block"),
    ("nope", "x", "no block"),
])
def test_edits_that_would_do_damage_are_refused(claude, wiki, block_id, markdown, reason):
    assert reason in claude.use("edit_block", **HARBOUR, block_id=block_id, markdown=markdown, fails=True)
    assert not wiki.writes()


def test_a_change_made_meanwhile_is_never_overwritten(claude, wiki):
    change = {**HARBOUR, "block_id": "intro", "markdown": "New."}
    code = claude.use("edit_block", **change)[-12:]
    wiki.docs["doc-harbour"]["version"] = "v2"
    assert "changed after" in claude.use("edit_block", **change, preview_code=code, fails=True)
    # And in the moment between the check and the write, LegendKeeper itself refuses.
    wiki.docs["doc-harbour"]["version"] = "v1"
    refusal = httpx2.Response(412, json={"message": "x", "code": "VERSION_MISMATCH", "requestId": "r"})
    wiki.failures = [None, None, refusal]
    assert "Nothing was overwritten" in claude.use("edit_block", **change, preview_code=code, fails=True)


def test_a_write_that_stops_halfway_says_so(claude, wiki):
    change = {**HARBOUR, "markdown": "One.\n\nTwo."}
    code = claude.use("add_to_page", **change)[-12:]
    wiki.failures = [None, None, None, httpx2.Response(500, json={"message": "x", "code": "INTERNAL", "requestId": "r"})]
    assert "1 of 2 blocks were added" in claude.use("add_to_page", **change, preview_code=code, fails=True)


def test_a_retry_uses_the_same_key(claude, wiki, lk):
    keys = []
    handle = lk.handle

    def watch(request):
        if request.method == "POST":
            keys.append(request.headers["idempotency-key"])
        return handle(request)

    lk.handle = watch
    code = claude.use("create_page", name="Mira", markdown="x")[-12:]
    lk.failures = [httpx2.ConnectError("gone"), httpx2.Response(429, headers={"retry-after": "1"})]
    assert "Created" in claude.use("create_page", name="Mira", markdown="x", preview_code=code)
    assert len(keys) == 3 and len(set(keys)) == 1


def test_refused_key_is_explained_without_showing_it(claude, wiki):
    wiki.failures = [httpx2.Response(401, json={"message": "bad", "code": "UNAUTHENTICATED", "requestId": "r"})]
    answer = claude.use("list_pages", fails=True)
    assert "revoked or expired" in answer and "lk_test" not in answer


def test_there_is_no_way_to_delete(claude):
    assert not any("delete" in tool or "remove" in tool for tool in claude.tools())
