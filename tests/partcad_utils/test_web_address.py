#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Which addresses PartCAD opens for a user: a web page's, and nothing else a system would hand to a program."""

import pytest

from partcad_utils import web_address


@pytest.mark.parametrize(
    "url",
    [
        "https://inventory.example.com",
        "http://127.0.0.1:8000/part/12/?tab=stock#lots",
        "HTTPS://example.com/a%20b",
        "https://[::1]:8443/x",
    ],
)
def test_a_web_page_is_opened(url):
    assert web_address.checked(url) == url


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "javascript:alert(1)",
        "vscode://partcad/x",
        "--load-extension=/tmp/x",
        "inventory.example.com",
        "https://",
        "https:///path",
        "https://example.com:port/",
        "https://example.com/a b",
        "https://example.com/\nhttps://other.example",
        "",
        None,
        7,
    ],
)
def test_anything_else_is_refused(url):
    with pytest.raises(ValueError):
        web_address.checked(url)
