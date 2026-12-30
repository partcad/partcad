#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What every test of the service stands on."""

# A method that works with the shop of whoever asks ('operations._in_workshop')
# imports these two of PartCAD as it answers. Most tests here put a package of
# their own in PartCAD's place ('install_fake_partcad_modules'), with the
# modules their method needs and not these, and passed only where some earlier
# test of the same process had imported the real ones: the whole file in one
# process, and not the same tests spread over four workers. They are imported
# here, so that which worker a test runs in is nothing to it.
import partcad.build_plan  # noqa: F401
import partcad.workshop  # noqa: F401
