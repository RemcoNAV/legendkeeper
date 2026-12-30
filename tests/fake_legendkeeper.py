"""A stand-in for LegendKeeper that checks every request against its published API description."""

import itertools
import json
import re
from pathlib import Path

import httpx2
from jsonschema import Draft202012Validator

SPEC = json.loads((Path(__file__).parent / "openapi.json").read_text())
KEY = "lk_test"


def check(schema, value):
    Draft202012Validator({**schema, "components": SPEC["components"]}).validate(value)


class FakeLegendKeeper:
    def __init__(self):
        self.pages, self.docs, self.calls, self.failures = {}, {}, [], []
        self.numbers = itertools.count(1)
        self.hides = True

    def add(self, page_id, name, blocks=(), **fields):
        doc = {"id": f"doc-{page_id}", "name": "Main", "type": "page", "rank": "a", "isHidden": False}
        self.pages[page_id] = {
            "id": page_id, "name": name, "tags": [], "aliases": [], "rank": page_id, "isHidden": False,
            "permissions": {}, "documents": [doc], "properties": [], **fields,
        }
        self.docs[doc["id"]] = {"version": "v1", "blocks": [self._ids(b) for b in blocks]}
        check({"$ref": "#/components/schemas/Resource"}, self.pages[page_id])
        return self.pages[page_id]

    def _ids(self, block):
        block = {**block, "id": block.get("id") or f"b{next(self.numbers)}"}
        if "children" in block:
            block["children"] = [self._ids(child) for child in block["children"]]
        return block

    def writes(self):
        return [call for call in self.calls if call[0] != "GET"]

    def transport(self):
        return httpx2.MockTransport(lambda request: self.handle(request))

    def handle(self, request):
        path = request.url.path
        self.calls.append((request.method, path))
        assert request.headers["authorization"] == f"Bearer {KEY}"
        if self.failures:
            failure = self.failures.pop(0)
            if isinstance(failure, Exception):
                raise failure
            if failure:
                return failure
        for template, operations in SPEC["paths"].items():
            match = re.fullmatch(re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", template), path)
            if match and request.method.lower() in operations:
                break
        else:
            raise AssertionError(f"LegendKeeper has no {request.method} {path}")
        operation = operations[request.method.lower()]
        known = {p["name"] for p in operation.get("parameters", []) if p["in"] == "query"}
        assert set(request.url.params) <= known
        body = json.loads(request.content) if request.content else None
        if body is not None:
            check(operation["requestBody"]["content"]["application/json"]["schema"], body)
        status, answer = getattr(self, operation["operationId"])(match.groupdict(), body, request)
        if status < 300:
            check(operation["responses"][str(status)]["content"]["application/json"]["schema"], answer)
        return httpx2.Response(status, json=answer)

    def _version(self, doc, request):
        if request.headers.get("if-match", doc["version"]) != doc["version"]:
            return 412, {"message": "Version mismatch", "code": "VERSION_MISMATCH", "requestId": "r"}
        doc["version"] = f"v{int(doc['version'][1:]) + 1}"

    def listProjects(self, *_):
        return 200, {"data": [{"id": "proj", "name": "Eldertest", "isPublic": False, "createdAt": "2026-01-01T00:00:00Z",
                               "coverImageUrl": None, "coverGradient": None, "lastActivityAt": None}], "hasMore": False, "nextCursor": None}

    def listResources(self, _path, _body, request):
        start = int(request.url.params.get("cursor", 0))
        size = int(request.url.params["limit"])
        pages = [{**p, "hasChildren": False} for p in self.pages.values()]
        more = start + size < len(pages)
        return 200, {"data": pages[start : start + size], "hasMore": more, "nextCursor": str(start + size) if more else None}

    def search(self, _path, _body, request):
        words = request.url.params["q"].lower()
        return 200, {"data": [
            {"resource": {"id": p["id"], "name": p["name"], "tags": []},
             "document": {"id": p["documents"][0]["id"], "name": "Main", "highlights": [
                 {"segment": "a smuggler\nin", "index": 0, "matchStart": 0, "matchEnd": 1}]}}
            for p in self.pages.values() if words in p["name"].lower()]}

    def getResource(self, path, *_):
        if path["resourceId"] not in self.pages:
            return 404, {"message": "Not found", "code": "NOT_FOUND", "requestId": "r"}
        page = self.pages[path["resourceId"]]
        ancestors, above = [], page
        while above := self.pages.get(above.get("parentId")):
            ancestors.insert(0, {"id": above["id"], "name": above["name"]})
        return 200, {**page, "ancestors": ancestors}

    def createResource(self, _path, body, _request):
        page_id = f"new{next(self.numbers)}"
        fields = {key: value for key, value in body.items() if key not in ("name", "documents")}
        if not self.hides:
            fields["isHidden"] = False
        return 201, self.add(page_id, body["name"], body["documents"][0]["blocks"], **fields)

    def getDocumentBlocks(self, path, *_):
        doc = self.docs[path["documentId"]]
        return 200, {"id": path["documentId"], "schema": 1, "text": "", **doc}

    def _find(self, blocks, block_id):
        for position, block in enumerate(blocks):
            if block["id"] == block_id:
                return blocks, position
            if found := self._find(block.get("children", []), block_id):
                return found

    def insertBlock(self, path, body, request):
        doc = self.docs[path["documentId"]]
        if refused := self._version(doc, request):
            return refused
        block = self._ids(body["block"])
        where, position = doc["blocks"], len(doc["blocks"])
        if "after" in body:
            where, position = self._find(doc["blocks"], body["after"])
            position += 1
        where.insert(position, block)
        return 201, {**block, "version": doc["version"]}

    def replaceBlock(self, path, body, request):
        doc = self.docs[path["documentId"]]
        if refused := self._version(doc, request):
            return refused
        where, position = self._find(doc["blocks"], path["blockId"])
        where[position] = self._ids({**body, "id": path["blockId"]})
        return 200, {**where[position], "version": doc["version"]}
