#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""A load balancer that keeps a client on the server that answered it last, by a cookie: a cloud's, as far as the tests go.

What the three clouds' have in common (section 13.1 of `docs/design/server.md`): the cookie is set with every answer,
it is read as a connection is opened and not after, and a server that is gone, or that says it is not ready, is passed
over for another, whose cookie then takes the first one's place.
"""

import asyncio
import contextlib

import aiohttp
from aiohttp import web

COOKIE = "TESTLB"


class Balancer:
    def __init__(self, members):
        # Where each server is, by the name its cookie has.
        self.members = dict(members)
        # Which member each connection went to, and whether it came with a cookie.
        self.sent = []
        self.url = None
        # Whether it has noticed who is not ready, which takes one of a cloud a minute or two.
        self.notices = True

    @contextlib.asynccontextmanager
    async def serving(self):
        app = web.Application()
        app.router.add_route("*", "/{path:.*}", self._pass)
        runner = web.AppRunner(app, access_log=None, shutdown_timeout=1)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        self.url = "http://127.0.0.1:%d" % runner.addresses[0][1]
        try:
            yield self
        finally:
            await runner.cleanup()

    async def _pass(self, request):
        asked = request.cookies.get(COOKIE)
        order = [name for name in (asked, *self.members) if name in self.members]
        if not self.notices and asked is None:
            # In turns: whoever comes again comes to another.
            self.members[order[0]] = self.members.pop(order[0])
        headers = {
            name: value
            for name, value in request.headers.items()
            if name.lower().startswith(("authorization", "partcad-", "cookie"))
        }
        async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar(), trust_env=False) as session:
            for name in order:
                there_is = self.members[name]
                try:
                    # In this process, one that is closing can take a connection and never look at it.
                    async with session.get(there_is + "/readyz", timeout=aiohttp.ClientTimeout(total=2)) as ready:
                        if self.notices and ready.status != 200:
                            continue
                    url = there_is + request.path_qs
                    if request.headers.get("Upgrade", "").lower() == "websocket":
                        async with session.ws_connect(url, headers=headers, max_msg_size=0) as there:
                            self.sent.append((name, asked))
                            return await self._tunnel(request, name, there)
                    async with session.request(request.method, url, headers=headers) as there:
                        self.sent.append((name, asked))
                        answer = web.Response(status=there.status, body=await there.read())
                        answer.set_cookie(COOKIE, name)
                        return answer
                except aiohttp.WSServerHandshakeError as e:
                    answer = web.Response(status=e.status)
                    answer.set_cookie(COOKIE, name)
                    return answer
                except aiohttp.ClientConnectorError:
                    # It is gone, which a health check would have said; unless it is back meanwhile.
                    if self.members.get(name) == there_is:
                        self.members.pop(name)
                except (aiohttp.ServerDisconnectedError, aiohttp.ClientOSError, asyncio.TimeoutError):
                    continue
        return web.Response(status=503)

    @staticmethod
    async def _tunnel(request, name, there):
        here = web.WebSocketResponse(max_msg_size=0, compress=False)
        for header, value in there._response.headers.items():
            if header.lower().startswith("partcad-"):
                here.headers[header] = value
        here.set_cookie(COOKIE, name)
        await here.prepare(request)

        async def carry(source, target):
            async for message in source:
                if message.type == aiohttp.WSMsgType.BINARY:
                    await target.send_bytes(message.data)
            await target.close(code=source.close_code or 1000)

        await asyncio.gather(carry(here, there), carry(there, here), return_exceptions=True)
        return here
