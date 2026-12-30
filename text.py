"""Translate between LegendKeeper's blocks and Markdown that Claude can read and write.

Ordinary Markdown, plus:
    {#id}                     the id of the block below it (only when reading)
    :::secret ... :::         hidden from players
    :::note ... :::           a callout: info, note, success, warning or error
    :::expand Title ... :::   a collapsible section
    [text](page:ID)           a link to another wiki page
"""

import json
import re

from markdown_it import MarkdownIt
from mdit_py_plugins.container import container_plugin

TONES = ("info", "note", "success", "warning", "error")
EMPTY = "(empty line)"
# Lines that only exist for reading.
READING_LINE = re.compile(r"^\s*(\{#[^{}]*\}|\(empty line\))\s*$")


class TextError(ValueError):
    """The Markdown holds something this connector cannot write."""


# ---------------------------------------------------------------- reading


def _escape(text):
    text = re.sub(r"([\\`*_\[\]<>~|])", r"\\\1", text)
    text = re.sub(r"&(?=#?\w+;)", r"\\&", text)
    return text


def _escape_start(line):
    """Stop the first characters of a paragraph from turning it into something else."""
    line = re.sub(r"^(\s*)([#+=-]|:::|\{#)", lambda m: m[1] + "\\" + m[2], line)
    return re.sub(r"^(\s*\d+)([.)])", r"\1\\\2", line)


def _run(run):
    if run.get("break"):
        return "\\\n"
    if "mention" in run:
        mention = run["mention"]
        label = mention.get("text")
        # The title says that the text follows the page's name, so writing it back keeps it so.
        title = "" if label else ' "name"'
        return f"[{_escape(label or mention.get('name') or 'page')}](page:{mention['resourceId']}{title})"
    if "icon" in run:
        return ""
    text = run["text"]
    if run.get("code"):
        ticks = "`" * (max(map(len, re.findall("`+", text)), default=0) + 1)
        pad = " " if text.startswith("`") or text.endswith("`") else ""
        return f"{ticks}{pad}{text}{pad}{ticks}"
    core = text.strip()
    if not core:
        return text
    before, after = text[: len(text) - len(text.lstrip())], text[len(text.rstrip()) :]
    core = _escape(core)
    for mark, sign in (("strike", "~~"), ("italic", "*"), ("bold", "**")):
        if run.get(mark):
            core = f"{sign}{core}{sign}"
    if run.get("link"):
        core = f"[{core}](<{run['link']}>)"
    return before + core + after


def inline(content):
    return "".join(map(_run, content or []))


def _indent(text, first, rest):
    lines = text.split("\n")
    return "\n".join([first + lines[0]] + [rest + line if line else "" for line in lines[1:]])


def _fence(info, inner):
    colons = max((len(m) for m in re.findall(r"^:{3,}", inner, re.M)), default=2) + 1
    return f"{':' * colons}{info}\n{inner}\n{':' * colons}"


def _cell(cell):
    return " ".join(plain(cell).split("\n")) if not _simple_cell(cell) else (
        inline(cell["children"][0]["content"]) if cell["children"] else ""
    )


def _simple_cell(cell):
    children = cell["children"]
    return len(children) <= 1 and all(
        child["kind"] == "paragraph" and not any(run.get("break") for run in child["content"])
        for child in children
    )


def _rows(rows):
    return "\n".join(f"- **{_escape(row['key'])}:** {inline(row['content'])}" for row in rows) or "(empty)"


def _pages(items):
    return "\n".join(f"- page:{item['resourceId']}" for item in items or []) or "(chosen by a filter)"


def to_markdown(blocks, ids=True):
    parts = []
    for block in blocks:
        text = _block(block, ids)
        if ids and block.get("id"):
            text = f"{{#{block['id']}}}\n{text}"
        parts.append(text)
    return "\n\n".join(parts)


def _block(block, ids):
    kind = block["kind"]
    children = block.get("children", [])
    if kind == "paragraph":
        return _escape_start(inline(block["content"])) or EMPTY
    if kind == "heading":
        return "#" * block["level"] + " " + inline(block["content"])
    if kind == "quote":
        return _indent(to_markdown(children, False), "> ", "> ").replace("\n\n", "\n>\n")
    if kind == "code":
        ticks = "`" * max(3, max(map(len, re.findall("`+", block["text"])), default=0) + 1)
        return f"{ticks}{block.get('language', '')}\n{block['text']}\n{ticks}"
    if kind == "rule":
        return "---"
    if kind in ("bulletList", "orderedList"):
        items = []
        for number, item in enumerate(children, block.get("start", 1)):
            sign = "- " if kind == "bulletList" else f"{number}. "
            if item["kind"] != "listItem":
                items.append(_indent(_block(item, False), "  ", "  "))
                continue
            inner = "\n".join(_block(child, False) for child in item["children"])
            items.append(_indent(inner, sign, " " * len(sign)))
        return "\n".join(items)
    if kind == "taskList":
        return "\n".join(
            f"- [{'x' if item['checked'] else ' '}] {inline(item['content'])}"
            if item["kind"] == "taskItem"
            else _indent(_block(item, False), "  ", "  ")
            for item in children
        )
    if kind == "table":
        rows = [[_cell(cell) for cell in row["children"]] for row in children]
        width = max(map(len, rows), default=0)
        lines = ["| " + " | ".join(row + [""] * (width - len(row))) + " |" for row in rows]
        return "\n".join(lines[:1] + ["|" + " --- |" * width] + lines[1:])
    if kind == "secret":
        return _fence("secret", to_markdown(children, ids))
    if kind == "callout":
        return _fence(block["tone"], to_markdown(children, ids))
    if kind == "expand":
        return _fence("expand " + block["title"], to_markdown(children, ids))
    if kind in ("layout", "layoutColumn", "textField"):
        name = {"layout": "columns", "layoutColumn": "column"}.get(kind, "text box")
        return f"({name}{_title(block)}, start)\n\n{to_markdown(children, ids)}\n\n({name}, end)"
    if kind == "infobox":
        return "(infobox)\n" + properties_to_markdown(block["rows"])
    if kind == "keyValue":
        return f"(stats{_title(block)})\n{_rows(block['rows'])}"
    if kind == "meter":
        items = [f"- {i.get('name')}: {i.get('current')} of {i.get('max')}" for i in block.get("items", [])]
        return "\n".join([f"(meter{_title(block)})", *items])
    if kind in ("resourceLink", "resourceCollection"):
        name = "links" if kind == "resourceLink" else "page collection"
        return f"({name}{_title(block)})\n{_pages(block.get('items'))}"
    if kind == "unsupported":
        return "(something LegendKeeper does not show to connectors)"
    extra = block.get("alt") or block.get("url") or ""
    return f"({kind}{_title(block)}{': ' + extra if extra else ''})"


def _title(block):
    return f": {block['title']}" if block.get("title") else ""


def properties_to_markdown(properties):
    """The fields in the side bar or in an infobox."""
    parts = []
    for item in properties:
        hidden = " [HIDDEN FROM PLAYERS]" if item.get("isHidden") else ""
        body = {**item, "title": None}
        if item["kind"] == "textField":
            text = to_markdown(item["children"], False)
        elif item["kind"] == "keyValue":
            text = _rows(item["rows"])
        elif item["kind"] in ("resourceLink", "resourceCollection"):
            text = _pages(item.get("items"))
        else:
            text = _block(body, False)
        parts.append(f"**{item.get('title') or item['kind']}**{hidden}\n{text}")
    return "\n\n".join(parts)


def plain(block):
    if "content" in block:
        return "".join(
            run.get("text") or (run.get("mention") or {}).get("text") or (run.get("mention") or {}).get("name") or ""
            for run in block["content"]
        )
    if "text" in block:
        return block["text"]
    return "\n".join(plain(child) for child in block.get("children", []))


# ---------------------------------------------------------------- writing


def _valid_container(params, _markup):
    return bool(params.strip())


_parser = (
    MarkdownIt("commonmark", {"html": False})
    .enable(["table", "strikethrough"])
    .use(container_plugin, "box", validate=_valid_container)
)


def from_markdown(markdown):
    lines, fence = [], None
    for line in markdown.replace("\r\n", "\n").split("\n"):
        mark = re.match(r"\s*(`{3,}|~{3,})", line)
        if mark and fence is None:
            fence = mark[1]
        elif mark and mark[1].startswith(fence) and line.strip() == mark[1]:
            fence = None
        # Ids are for pointing at blocks. Copied back by mistake, they must not end up as text.
        if fence is None and READING_LINE.match(line):
            lines.append("")
        else:
            lines.append(line)
    text = "\n".join(lines)
    boxes = _check_containers(text)
    tokens = _parser.parse(text)
    # Text that looks like a secret but is not read as one would be open to players.
    if sum(token.type == "container_box_open" for token in tokens) != boxes:
        raise TextError("A ::: box is not read as a box here. Put its lines at the start of the line.")
    return _blocks(tokens)


def _check_containers(text):
    """An unclosed :::secret would swallow the rest of the text, or a stray ::: leave it open to players."""
    open_boxes, fence, count = [], None, 0
    for line in text.split("\n"):
        bare = line.strip()
        mark = re.match(r"(`{3,}|~{3,})", bare)
        if mark and fence is None:
            fence = mark[1]
            continue
        if fence:
            if mark and mark[1].startswith(fence) and bare == mark[1]:
                fence = None
            continue
        box = re.match(r"(:{3,})\s*(.*)$", bare)
        if not box:
            continue
        if box[2]:
            open_boxes.append((len(box[1]), box[2]))
            count += 1
        elif open_boxes and len(box[1]) == open_boxes[-1][0]:
            open_boxes.pop()
        else:
            raise TextError(
                "A closing ::: does not match the box it should close. "
                "Close each box with as many colons as it opened with, and give an outer box more colons."
            )
    if open_boxes:
        raise TextError(f"The box :::{open_boxes[-1][1]} is not closed with :::")
    return count


def _until(tokens, start):
    """The position of the token that closes the one at start."""
    depth = 0
    for position in range(start, len(tokens)):
        depth += tokens[position].nesting
        if depth == 0:
            return position
    raise TextError("The text ends in the middle of something.")


def _blocks(tokens):
    result, position = [], 0
    while position < len(tokens):
        token = tokens[position]
        if token.nesting == 1:
            end = _until(tokens, position)
            result.append(_open(token, tokens[position + 1 : end]))
            position = end + 1
            continue
        if token.type in ("fence", "code_block"):
            block = {"kind": "code", "text": token.content.removesuffix("\n")}
            if token.info.strip():
                block["language"] = token.info.strip()
            result.append(block)
        elif token.type == "hr":
            result.append({"kind": "rule"})
        else:
            raise TextError(f"This connector cannot write '{token.type}'.")
        position += 1
    return result


def _open(token, inner):
    kind = token.type
    if kind == "paragraph_open":
        return {"kind": "paragraph", "content": _runs(inner[0].children)}
    if kind == "heading_open":
        return {"kind": "heading", "level": int(token.tag[1]), "content": _runs(inner[0].children)}
    if kind == "table_open":
        return {"kind": "table", "children": list(_table_rows(inner))}
    if kind == "container_box_open":
        return _box(token.info.strip(), _blocks(inner))
    children = _blocks(inner)
    if kind == "blockquote_open":
        return {"kind": "quote", "children": _filled(children)}
    if kind == "bullet_list_open":
        return _task_list(children) or {"kind": "bulletList", "children": children}
    if kind == "ordered_list_open":
        start = int(token.attrGet("start") or 1) if token.attrGet("start") != 0 else 0
        block = {"kind": "orderedList", "children": children}
        return block if start == 1 else {**block, "start": start}
    if kind == "list_item_open":
        children = _filled(children)
        if children[0]["kind"] != "paragraph":
            children = [{"kind": "paragraph", "content": []}, *children]
        return {"kind": "listItem", "children": children}
    raise TextError(f"This connector cannot write '{kind.removesuffix('_open')}'.")


def _filled(children):
    return children or [{"kind": "paragraph", "content": []}]


def _box(info, children):
    name, _, rest = info.partition(" ")
    name = name.lower()
    children = _filled(children)
    if name == "secret":
        return {"kind": "secret", "children": children}
    if name in TONES:
        return {"kind": "callout", "tone": name, "children": children}
    if name == "expand":
        if not rest.strip():
            raise TextError("Give :::expand a title, such as :::expand History")
        return {"kind": "expand", "title": rest.strip(), "children": children}
    raise TextError(f"Unknown box :::{name}. Use secret, expand, {', '.join(TONES)}.")


def _task_list(items):
    tasks = []
    for item in items:
        content = item["children"][0]["content"]
        text = content[0].get("text", "") if content else ""
        mark = re.match(r"\[([ xX])\](?:\s+|$)", text)
        if not mark or len(item["children"]) > 1:
            return None
        first = {**content[0], "text": text[mark.end() :]}
        tasks.append(
            {
                "kind": "taskItem",
                "checked": mark[1] != " ",
                "content": ([first] if first["text"] else []) + content[1:],
            }
        )
    return {"kind": "taskList", "children": tasks}


def _table_rows(tokens):
    row = None
    for position, token in enumerate(tokens):
        if token.type == "tr_open":
            row = {"kind": "tableRow", "children": []}
        elif token.type == "tr_close":
            yield row
        elif token.type in ("th_open", "td_open"):
            cell = {
                "kind": "tableCell",
                "children": [{"kind": "paragraph", "content": _runs(tokens[position + 1].children)}],
            }
            if token.type == "th_open":
                cell["header"] = True
            row["children"].append(cell)


def _runs(tokens):
    runs, marks, mention = [], {}, None
    names = {"strong": "bold", "em": "italic", "s": "strike"}

    def add(text, **extra):
        if mention is not None:
            mention["label"] += text
        elif text:
            runs.append({"text": text, **({} if extra else marks), **extra})

    for token in tokens or []:
        name, _, side = token.type.rpartition("_")
        if token.type in ("text", "text_special"):
            add(token.content)
        elif token.type == "code_inline":
            add(token.content, code=True)
        elif token.type == "softbreak":
            add(" ")
        elif token.type == "hardbreak":
            runs.append({"break": True})
        elif name in names and side == "open":
            marks[names[name]] = True
        elif name in names and side == "close":
            marks.pop(names[name], None)
        elif token.type == "link_open":
            href = token.attrGet("href")
            if href.startswith("page:"):
                mention = {"id": href[5:], "label": "", "by_name": token.attrGet("title") == "name"}
            elif re.match(r"(https?|mailto|lk):", href):
                marks["link"] = href
            else:
                raise TextError(
                    f"The link {href} is not a web address. Link to a wiki page with [text](page:ID)."
                )
        elif token.type == "link_close":
            if mention is not None:
                run = {"resourceId": mention["id"]}
                if mention["label"] and not mention["by_name"]:
                    run["text"] = mention["label"]
                runs.append({"mention": run})
                mention = None
            else:
                marks.pop("link", None)
        elif token.type == "image":
            raise TextError("This connector cannot add images. Add them in LegendKeeper.")
        else:
            raise TextError(f"This connector cannot write '{token.type}'.")
    merged = []
    for run in runs:
        if merged and "text" in run and "text" in merged[-1]:
            if {**run, "text": ""} == {**merged[-1], "text": ""}:
                merged[-1]["text"] += run["text"]
                continue
        merged.append(run)
    return merged


# ---------------------------------------------------------------- comparing


def _normal_runs(content):
    """One entry per character, so it does not matter how the text was cut into runs."""
    result = []
    for run in content:
        if "text" in run:
            marks = {key: value for key, value in run.items() if key != "text" and value}
            for character in run["text"]:
                if character.isspace():
                    character, kept = " ", {}
                else:
                    kept = marks
                result.append((character, json.dumps(kept, sort_keys=True)))
        elif "mention" in run:
            mention = {key: value for key, value in run["mention"].items() if key != "name"}
            result.append(("mention", json.dumps({**run, "mention": mention}, sort_keys=True)))
        else:
            result.append(("other", json.dumps(run, sort_keys=True)))
    while result and result[0][0] == " ":
        result.pop(0)
    while result and result[-1][0] == " ":
        result.pop()
    return result


def _normal(block):
    result = {}
    for key, value in block.items():
        if key == "id" or value is None or (key, value) in (
            ("align", "left"), ("start", 1), ("header", False), ("layout", "default"),
            ("colspan", 1), ("rowspan", 1), ("style", "solid"), ("thickness", 2), ("language", ""),
        ):
            continue
        if key == "content":
            value = _normal_runs(value)
        elif key == "children":
            value = [_normal(child) for child in value]
            value = [child for child in value if child != {"kind": "paragraph", "content": []}]
        result[key] = value
    return result


def survives(block):
    """Whether rewriting this block as Markdown keeps everything that is in it."""
    if block["kind"] == "paragraph" and not block["content"]:
        return True
    try:
        again = from_markdown(to_markdown([block], ids=False))
    except TextError:
        return False
    return len(again) == 1 and _normal(again[0]) == _normal(block)


def find(blocks, block_id, above=()):
    """The block with this id and the blocks around it, or (None, ())."""
    for block in blocks:
        if block.get("id") == block_id:
            return block, above
        found, parents = find(block.get("children", []), block_id, (*above, block))
        if found:
            return found, parents
    return None, ()
