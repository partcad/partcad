#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which address a plugin may have opened in the user's browser: 'http' or 'https', of a host, and one address.

A provider's 'open' answers with the page its inventory is at, and a client
opens it on the user's machine (see 'partcad_client.browser.open_page'). What
opens an address also opens a file, or whatever application a scheme is
registered to, and a browser reads an argument that starts with '-' as an
option: none of that is a page of an inventory.

Here because both ends hold to it. PartCAD does as it reads what the plugin
answered, so that the plugin is what is reported; the client does again before
it opens anything, because the daemon that answered it can be on another
machine.
"""

import re
import urllib.parse


def checked(url) -> str:
    """'url' as it may be opened, or a ValueError saying what is wrong with it."""
    if not isinstance(url, str) or not url.strip():
        raise ValueError("%r is not the address of a page" % (url,))
    url = url.strip()
    if re.search(r"[\s\x00-\x1f\x7f-\x9f]", url):
        raise ValueError("%r is not the address of a page: it has a space or a control character in it" % url)
    try:
        split = urllib.parse.urlsplit(url)
        host = split.hostname
        split.port  # noqa: B018 -- raises for a port that is no number
    except ValueError as e:
        raise ValueError("%r is not the address of a page: %s" % (url, e)) from None
    if split.scheme.lower() not in ("http", "https"):
        raise ValueError("%r is not the address of a web page: it is neither http nor https" % url)
    if not host:
        raise ValueError("%r is not the address of a web page: it names no site" % url)
    return url
