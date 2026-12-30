"""A small client for the parts of the LegendKeeper v3 API that this connector uses.

https://www.legendkeeper.com/developers/api/
There is deliberately no way to delete anything here.
"""

import asyncio
import uuid
from urllib.parse import quote

import httpx2

BASE_URL = "https://www.legendkeeper.com/api/v3"
RETRY = {429, 502, 503, 504}
HELP = {
    401: "The LegendKeeper key is missing, revoked or expired. A new one has to be made and stored.",
    402: "LegendKeeper only accepts API keys while the project owner is on a paid plan.",
    403: "The LegendKeeper key is not allowed to do this. Hidden and top-level pages need a key with the Admin role.",
    404: "LegendKeeper cannot find that. It may be deleted, or the id is wrong.",
    412: "The page was changed after it was read. Nothing was overwritten. Read it again and redo the change.",
    429: "LegendKeeper's rate limit is reached. Wait a minute and try again.",
}


class LegendKeeperError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class LegendKeeper:
    def __init__(self, api_key, transport=None, wait=asyncio.sleep):
        self._http = httpx2.AsyncClient(
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=30,
            transport=transport,
        )
        self._wait = wait
        self._project = None

    async def _call(self, method, path, params=None, body=None, version=None):
        headers = {}
        if method == "POST":
            # The same key on every attempt, so a retry cannot create something twice.
            headers["Idempotency-Key"] = str(uuid.uuid4())
        if version:
            headers["If-Match"] = version
        for attempt in range(4):
            try:
                response = await self._http.request(
                    method, BASE_URL + path, params=params, json=body, headers=headers
                )
            except httpx2.HTTPError as error:
                if attempt == 3:
                    raise LegendKeeperError(
                        f"LegendKeeper did not answer ({type(error).__name__}). "
                        "If this was a change, read the page to see whether it was saved."
                    ) from error
                await self._wait(0.5 * 2**attempt)
                continue
            if response.status_code in RETRY and attempt < 3:
                try:
                    delay = float(response.headers.get("retry-after", ""))
                except ValueError:
                    delay = 0.5 * 2**attempt
                if delay <= 8:
                    await self._wait(delay)
                    continue
            break
        if response.is_success:
            return response.json() if response.content else {}
        raise self._error(response)

    @staticmethod
    def _error(response):
        try:
            body = response.json()
        except ValueError:
            body = {}
        text = HELP.get(response.status_code) or body.get("message") or "LegendKeeper refused the request."
        details = "; ".join(
            f"{item.get('path')}: {item.get('message')}" for item in (body.get("errors") or [])[:5]
        )
        if details:
            text += f" Details: {details}"
        code = body.get("code")
        return LegendKeeperError(
            f"{text} (HTTP {response.status_code}{', ' + code if code else ''})", response.status_code
        )

    async def project(self):
        """The one project the key belongs to."""
        if self._project is None:
            projects = (await self._call("GET", "/projects"))["data"]
            if not projects:
                raise LegendKeeperError("The LegendKeeper key gives access to no project.")
            self._project = projects[0]
        return self._project

    async def _path(self, *parts):
        project = await self.project()
        return "/projects/" + "/".join(quote(part, safe="") for part in (project["id"], *parts))

    async def search(self, query, limit):
        path = await self._path("search")
        return (await self._call("GET", path, {"q": query, "limit": limit}))["data"]

    async def all_pages(self, most=5000):
        """Every resource, and whether the list was cut off."""
        path = await self._path("resources")
        found, params = [], {"limit": 100}
        while True:
            answer = await self._call("GET", path, params)
            found += answer["data"]
            if not answer.get("hasMore") or not answer.get("nextCursor"):
                return found, False
            if len(found) >= most:
                return found, True
            params = {"limit": 100, "cursor": answer["nextCursor"]}

    async def page(self, page_id):
        return await self._call("GET", await self._path("resources", page_id))

    async def create_page(self, fields):
        return await self._call("POST", await self._path("resources"), body=fields)

    async def blocks(self, page_id, tab_id):
        return await self._call("GET", await self._path("resources", page_id, "docs", tab_id, "blocks"))

    async def insert_block(self, page_id, tab_id, block, version, **place):
        path = await self._path("resources", page_id, "docs", tab_id, "blocks")
        return await self._call("POST", path, body={"block": block, **place}, version=version)

    async def replace_block(self, page_id, tab_id, block_id, block, version):
        path = await self._path("resources", page_id, "docs", tab_id, "blocks", block_id)
        return await self._call("PUT", path, body=block, version=version)
