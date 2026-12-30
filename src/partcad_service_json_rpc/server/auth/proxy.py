#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""``proxy.jwt`` and ``proxy.headers``: a caller an identity-aware proxy in front of this server has already met.

A signed assertion is worth its signature, its issuer and its audience, whatever way
it came. An unsigned header is worth the network path it came by and nothing else,
so it is taken from the peers that were named, and from anybody else it is somebody
pretending: refused, and not served as if it were not there.
"""

import base64
import json
from dataclasses import dataclass
from email.header import decode_header, make_header
from ipaddress import IPv4Network, IPv6Network, ip_address
from typing import Any, Dict, FrozenSet, List, Optional, Tuple, Union

from . import Principal, Refused, Request
from .oidc import Verifier, _name

Network = Union[IPv4Network, IPv6Network]


class ProxyJwtAuthenticator:
    """Admits the principal of a signed assertion in a header of the proxy's."""

    name = "proxy.jwt"

    def __init__(self, header: str, verifier: Verifier):
        self._header = header
        self._verifier = verifier

    async def authenticate(self, request: Request) -> Optional[Principal]:
        assertion = _one(request, self._header)
        return None if assertion is None else await self._verifier.verify(assertion)


@dataclass(frozen=True)
class HeadersConfig:
    alias: str
    user: str
    display: Optional[str] = None
    groups: Optional[str] = None
    # Azure's: one header with all of it, as JSON in base64.
    encoded: Optional[str] = None

    @property
    def names(self) -> Tuple[str, ...]:
        return tuple(name for name in (self.user, self.display, self.groups, self.encoded) if name)


class ProxyHeadersAuthenticator:
    """Admits whom the headers of a trusted peer name."""

    name = "proxy.headers"

    def __init__(self, config: HeadersConfig, trusted: Tuple[Network, ...], any_peer: bool = False):
        self._config = config
        self._trusted = trusted
        # A unix socket: its peers are whoever may open it.
        self._any_peer = any_peer

    async def authenticate(self, request: Request) -> Optional[Principal]:
        config = self._config
        if not any(name in request.headers for name in config.names):
            return None
        if not self._any_peer and not self._trusts(request):
            raise Refused("a header of the proxy's, '%s', from a peer that is not one" % config.user)
        groups: FrozenSet[str] = frozenset()
        user = _one(request, config.user)
        shown = _text(_one(request, config.display)) if config.display else None
        if config.groups:
            listed = _one(request, config.groups) or ""
            groups = frozenset(name for name in (_name(part.strip()) for part in listed.split(",")) if name)
        if config.encoded:
            said = _one(request, config.encoded)
            if said is not None:
                groups |= _azure_groups(said)
        who = _name(_text(user))
        if who is None:
            raise Refused("the proxy's header '%s' names nobody" % config.user)
        return Principal(id="%s:%s" % (config.alias, who), name=_name(shown) or who, auth=self.name, groups=groups)

    def _trusts(self, request: Request) -> bool:
        """Whether the peer itself is a proxy this listener was told of: not what a header says of who that is."""
        peer = request.transport.get_extra_info("peername") if request.transport is not None else None
        try:
            address = ip_address(str(peer[0]).partition("%")[0]) if peer else None
        except ValueError:
            return False
        if address is None:
            return False
        mapped = getattr(address, "ipv4_mapped", None)
        return any((mapped or address) in network for network in self._trusted)


def _one(request: Request, name: str) -> Optional[str]:
    """A header there is one of. Two are one the proxy added and one it let through, and which is which is not said."""
    values = request.headers.getall(name, [])
    if len(values) > 1:
        raise Refused("the header '%s' was sent more than once" % name)
    return values[0].strip() if values and values[0].strip() else None


def _text(value: Optional[str]) -> Optional[str]:
    """A header's text, where a name that is not ASCII is encoded as in a mail (RFC 2047)."""
    if value is None or "=?" not in value:
        return value
    try:
        return str(make_header(decode_header(value)))
    except (ValueError, LookupError):
        return value


def _azure_groups(said: str) -> FrozenSet[str]:
    """The groups in 'X-MS-CLIENT-PRINCIPAL': the claims of the type it says roles have, and those called 'groups'."""
    try:
        data: Dict[str, Any] = json.loads(base64.b64decode(said + "=" * (-len(said) % 4)))
        claims: List[Dict[str, Any]] = data.get("claims") or []
        kinds = {"groups", "roles", data.get("role_typ")}
        return frozenset(name for claim in claims if claim.get("typ") in kinds and (name := _name(claim.get("val"))))
    except (ValueError, AttributeError, TypeError) as e:
        raise Refused("the proxy's header of the client's principal cannot be read") from e
