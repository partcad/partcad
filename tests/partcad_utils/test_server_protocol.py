#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a PartCAD server and its clients agree on (`partcad_utils.server_protocol`)."""

import pytest

from partcad_utils import server_protocol, staging


@pytest.mark.parametrize(
    "host",
    [
        "localhost",
        "LOCALHOST:8017",
        "localhost.",
        "127.0.0.1",
        "127.0.0.1:8017",
        "127.9.9.9",
        "::1",
        "[::1]:8017",
        "::ffff:127.0.0.1",
    ],
)
def test_a_loopback_name_or_address_is_this_machine(host):
    assert server_protocol.is_loopback(host)


@pytest.mark.parametrize(
    "host",
    [
        None,
        "",
        "0.0.0.0",
        "0.0.0.0:9000",
        "::",
        "[::]:9000",
        "10.0.0.4:8017",
        # Names somebody else decides what resolve to, which is DNS rebinding.
        "example.com",
        "localhost.example.com",
        "127.0.0.1.nip.io:8017",
        "[::1",
        "[::1]example.com",
        "localhost:80:80",
    ],
)
def test_anything_else_is_not(host):
    assert not server_protocol.is_loopback(host)


def test_a_refused_call_is_not_an_assembly_to_stage_first():
    # A client reads 'staging.RETRY_LATER' by building sub-assemblies and asking
    # again: a refusal under the same code would be asked again as well.
    assert server_protocol.FORBIDDEN != staging.RETRY_LATER
    from partcad_service_json_rpc.core import operations

    assert server_protocol.FORBIDDEN not in (
        operations.INVALID_CONFIG,
        operations.USAGE_ERROR,
        operations.ANALYSIS_FAILED,
        operations.RETRY_LATER,
    )
