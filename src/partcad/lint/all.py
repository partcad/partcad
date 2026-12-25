import threading

from partcad_utils.assy_lint import PARTCAD_SCHEMA, get_schema

from .lint import Linting
from .python import PythonLinting
from .schema import AssySchemaLinting, SchemaLinting
from .software import SoftwareLinting

_global_lint_checks = []
_global_lint_checks_lock = threading.Lock()


def get_partcad_schema():
    """The schema every `partcad.yaml` is checked against.

    Packaged with `partcad_utils` rather than here, beside the ASSY schema and
    the checker that reads both: a client checks the `partcad.yaml` it is
    editing without a daemon and without a CAD kernel, and reaching a schema
    under `partcad` would import one to read a JSON file.
    """
    return get_schema(PARTCAD_SCHEMA)


def get_linting_checks() -> list[Linting]:
    """Every linting check, built once and shared by every caller; under a lock, as 'qual.registry.builtin' is."""
    with _global_lint_checks_lock:
        if not _global_lint_checks:
            _global_lint_checks.extend(
                [
                    SchemaLinting("PartcadSchema"),
                    AssySchemaLinting("AssySchema"),
                    PythonLinting("Python"),
                    SoftwareLinting("Software"),
                ]
            )
        return _global_lint_checks
