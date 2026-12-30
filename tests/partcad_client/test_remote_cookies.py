#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""The cookies a remote's load balancer sets: `partcad_client.remote.cookies` (specification 67)."""

import json
import os

import pytest

from partcad_client.remote.config import parse
from partcad_client.remote.cookies import Cookies, path_of

CONNECT = "/v1/connect/robot"


def _of(state_dir, name="farm", url="https://farm.example.com"):
    return Cookies(parse(name, {"url": url}), str(state_dir))


def _kept(state_dir, **how):
    """What another command, a process of its own, sends."""
    return _of(state_dir, **how).header(CONNECT)


def test_what_a_remote_set_goes_back_to_it_and_to_no_other(tmp_path):
    _of(tmp_path).heard(
        ["AWSALB=a+b/c==; Expires=Fri, 02 Jan 2099 00:00:00 GMT; Path=/", "AWSALBCORS=d; Path=/; Secure"]
    )
    assert _kept(tmp_path) == "AWSALB=a+b/c==; AWSALBCORS=d"
    assert _kept(tmp_path, name="lab") is None
    # One of the same name that is somewhere else now.
    assert _kept(tmp_path, url="https://elsewhere.example.com") is None
    path = path_of(str(tmp_path), "farm")
    if os.name != "nt":
        assert os.stat(path).st_mode & 0o777 == 0o600 and os.stat(os.path.dirname(path)).st_mode & 0o777 == 0o700
    # Another takes its place, and one that is taken back is gone.
    _of(tmp_path).heard(["AWSALB=e; Path=/", "AWSALBCORS=; Max-Age=0; Path=/"])
    assert _kept(tmp_path) == "AWSALB=e"


@pytest.mark.parametrize(
    "line",
    [
        # Somebody else's, whom this is not the way to.
        "A=1; Domain=example.org",
        "A=1; Domain=arm.example.com",
        "A=1; Path=/console",
        "A=1; Path=/v1/conn",
        "A=1; Max-Age=0",
        "A=1; Expires=Thu, 01-Jan-1970 00:00:00 GMT",
        "A=" + "x" * 5000,
        "no cookie at all",
        "",
    ],
)
def test_what_is_not_this_remote_s_or_is_over_is_not_sent(tmp_path, line):
    _of(tmp_path).heard([line])
    assert _kept(tmp_path) is None


def test_a_cookie_ends_when_it_said_it_would(tmp_path):
    _of(tmp_path).heard(["A=1; Max-Age=600; Domain=.example.com"], now=1000.0)
    assert _of(tmp_path).header(CONNECT, now=1500.0) == "A=1"
    assert _of(tmp_path).header(CONNECT, now=1601.0) is None


def test_a_cookie_for_tls_alone_is_not_sent_without_it(tmp_path):
    url = "http://localhost:8017"
    _of(tmp_path, url=url).heard(["A=1; Secure", "B=2"])
    assert _kept(tmp_path, url=url) == "B=2"


@pytest.mark.parametrize("text", ["", "[]", '{"url": "https://farm.example.com", "cookies": [{"name": "A"}]}'])
def test_a_file_nobody_can_read_is_none(tmp_path, text):
    path = path_of(str(tmp_path), "farm")
    os.makedirs(os.path.dirname(path))
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    assert _kept(tmp_path) is None
    _of(tmp_path).heard(["A=1"])
    assert _kept(tmp_path) == "A=1"


def test_no_more_is_kept_than_a_balancer_sets(tmp_path):
    _of(tmp_path).heard(["C%d=1" % number for number in range(1000)])
    with open(path_of(str(tmp_path), "farm"), encoding="utf-8") as f:
        assert len(json.load(f)["cookies"]) == 32
