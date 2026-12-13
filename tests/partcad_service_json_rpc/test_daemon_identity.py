#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a daemon keeps for itself, whatever a client sends: its state directory and its telemetry.

Both are the daemon's from the moment it starts -- its socket and its caches are
in the one (`partcad_utils.workspace`), and the other is set up once per process
(`partcad_utils.telemetry`) -- so a request cannot change them. What a request
can get is the daemon's own state directory used rather than a path that means
nothing here, and a warning when the telemetry it asked for is not the one the
work is reported with.
"""

import types

from partcad_service_json_rpc.core import operations
from partcad_utils.user_config import UserConfig, telemetry_differences


class _Logging:
    def __init__(self):
        self.warnings = []

    def warning(self, message):
        self.warnings.append(message)


def _pc(state_dir="/daemon/state", telemetry=None):
    config = UserConfig()
    config.internal_state_dir = state_dir
    for key, value in (telemetry or {}).items():
        config.apply_telemetry(key, value)
    return types.SimpleNamespace(user_config=config, logging=_Logging())


def test_a_client_on_this_machine_sends_the_daemon_s_own_state_directory():
    pc = _pc()
    data = {"internalStateDir": "/daemon/state", "offline": True}
    assert operations._own_state_dir(pc, data) is data
    assert pc.logging.warnings == []


def test_another_state_directory_is_replaced_with_the_daemon_s_and_said():
    pc = _pc()
    data = operations._own_state_dir(pc, {"internalStateDir": "/client/state"})
    assert data["internalStateDir"] == "/daemon/state"
    [warning] = pc.logging.warnings
    assert "/daemon/state" in warning and "/client/state" in warning


def test_the_same_telemetry_is_not_mentioned():
    pc = _pc()
    operations._check_telemetry(pc, {"telemetry": pc.user_config.telemetry_config.summary()})
    assert pc.logging.warnings == []


def test_other_telemetry_is_warned_about_with_the_way_out():
    pc = _pc(telemetry={"type": "sentry"})
    theirs = _pc(telemetry={"type": "none"}).user_config.telemetry_config.summary()
    operations._check_telemetry(pc, {"telemetry": theirs})
    [warning] = pc.logging.warnings
    assert "type: sentry, not none" in warning
    assert "pc daemon stop" in warning


def test_a_dsn_is_compared_but_not_shown():
    pc = _pc(telemetry={"sentryDsn": "https://one@example.invalid/1"})
    theirs = _pc(telemetry={"sentryDsn": "https://two@example.invalid/2"}).user_config.telemetry_config.summary()
    operations._check_telemetry(pc, {"telemetry": theirs})
    [warning] = pc.logging.warnings
    assert "sentryDsn (differs)" in warning
    assert "example.invalid" not in warning


def test_a_client_that_sends_no_telemetry_is_not_warned_about():
    pc = _pc(telemetry={"type": "sentry"})
    operations._check_telemetry(pc, {})
    assert pc.logging.warnings == []


def test_keys_only_one_side_knows_are_not_differences():
    # A client of another release may send fewer keys, or more.
    assert telemetry_differences({"type": "none", "new": 1}, {"type": "none"}) == []
    assert telemetry_differences({"type": "none"}, {"type": "sentry", "old": 2}) == ["type"]


def test_a_summary_that_is_not_a_mapping_has_no_differences():
    # What a daemon of another release answers with may not be one at all.
    assert telemetry_differences({"type": "none"}, None) == []
    assert telemetry_differences(["type"], {"type": "none"}) == []
