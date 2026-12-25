#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""``mtls``: a client certificate the listener's own authority signed, verified in the handshake before any of this runs."""

import ssl
from typing import Optional

from . import Principal, Refused, Request


class MtlsAuthenticator:
    """Admits the common name of the certificate the connection was made with; its DNS names are its groups."""

    name = "mtls"

    def authenticate(self, request: Request) -> Optional[Principal]:
        certificate = request.transport.get_extra_info("peercert") if request.transport is not None else None
        if not certificate:
            return None
        names = [value for part in certificate.get("subject", ()) for key, value in part if key == "commonName"]
        if len(names) != 1 or not names[0].strip() or not names[0].isprintable():
            raise Refused("a client certificate without one common name")
        # A connection outlives the hour its certificate ran out in as a token's does.
        expires = certificate.get("notAfter")
        return Principal(
            id="cert:%s" % names[0],
            name=names[0],
            auth=self.name,
            groups=frozenset(value for kind, value in certificate.get("subjectAltName", ()) if kind == "DNS"),
            expires=float(ssl.cert_time_to_seconds(expires)) if expires else None,
        )
