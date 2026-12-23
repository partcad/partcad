#!/usr/bin/env python3
#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""Whether this image can run Dawn at all.

Run at build time, so that an image which cannot is never published. The base
image's own `verify.py` checks the contract PartCAD talks to a container through;
this checks what this image adds: that Dawn starts, with every library it needs
and a glibc new enough.
"""

import os
import subprocess
import sys


def main() -> int:
    dawn = os.environ.get("PARTCAD_DAWN", "/opt/dawn/bin/dawn")
    try:
        completed = subprocess.run([dawn, "--version"], capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        print("This image cannot run Dawn: %s" % e)
        return 1
    print((completed.stdout + completed.stderr).strip()[-2000:])
    if completed.returncode != 0:
        print("This image cannot run Dawn: '%s --version' exited %d" % (dawn, completed.returncode))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
