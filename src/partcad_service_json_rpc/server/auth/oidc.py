#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""``oidc``: a bearer token an identity provider signed. And the verifier ``proxy.jwt`` reads another header with.

What a token is held to is this server's configuration, and never what the token
says of itself: its header chooses which of the issuer's keys signed it, among the
algorithms configured, and nothing else. PyJWT does the arithmetic.
"""

from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, List, Mapping, Optional, Tuple

from . import Principal, Refused, Request, bearer
from .keys import Fetch, KeySet, fetcher

# None of them symmetric: a key every client could read would sign as well as verify.
ALGORITHMS = ("RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA")
DEFAULT_ALGORITHMS = ("RS256", "ES256")
DEFAULT_SKEW = 60.0
# How much of a claim is a name.
_LONGEST = 255
# More is not a list of the groups somebody is in.
_MOST_GROUPS = 2000


@dataclass(frozen=True)
class IssuerConfig:
    """What the tokens of one issuer are held to, and who they then are."""

    alias: str
    issuer: str
    audiences: Tuple[str, ...]
    algorithms: Tuple[str, ...] = DEFAULT_ALGORITHMS
    jwks_uri: Optional[str] = None
    ca_file: Optional[str] = None
    clock_skew: float = DEFAULT_SKEW
    # Which claim is the principal, which the name a person reads, and which the groups.
    # No claim is the groups until one is named: a second issuer, trusted to say who
    # somebody is, is not thereby trusted to say they are an administrator.
    principal: str = "sub"
    display: Optional[str] = None
    groups: Optional[str] = None
    required: Mapping[str, Any] = field(default_factory=dict)
    # What 'pc remote login' needs: public, and told to anybody who asks.
    client_id: Optional[str] = None
    scopes: Tuple[str, ...] = ("openid",)
    # Which of the tokens a login gives is the one for this server.
    login_token: str = "access"


class Verifier:
    """Reads the tokens of one issuer."""

    def __init__(self, config: IssuerConfig, auth: str, fetch: Optional[Fetch] = None, keys: Optional[KeySet] = None):
        self.config = config
        self._auth = auth
        self._keys = keys or KeySet(config.jwks_uri, config.issuer, fetch or fetcher(config.ca_file))

    async def verify(self, token: str) -> Principal:
        """The principal ``token`` is of, or :class:`Refused`."""
        import jwt

        config = self.config
        header = header_of(token)
        if header is None:
            raise Refused("what was sent is not a JWT")
        algorithm, kid = header.get("alg"), header.get("kid")
        if algorithm not in config.algorithms:
            raise Refused("a token of '%s' signed with an algorithm that is not configured" % config.alias)
        if header.get("crit"):
            raise Refused("a token of '%s' with an extension that is not understood" % config.alias)
        if kid is not None and not isinstance(kid, str):
            raise Refused("a token of '%s' that names no key" % config.alias)
        claims = None
        why = "signed with a key the issuer does not have"
        for key in await self._keys.find(kid):
            if key.get("alg", algorithm) != algorithm:
                continue
            try:
                claims = jwt.decode(
                    token,
                    jwt.PyJWK(key, algorithm=algorithm).key,  # pyright: ignore[reportArgumentType]
                    algorithms=[algorithm],
                    audience=list(config.audiences),
                    issuer=config.issuer,
                    leeway=config.clock_skew,
                    options={"require": ["exp", "iss", "aud"]},
                )
                break
            except (jwt.PyJWTError, ValueError, TypeError) as e:
                # What is wrong with it by its kind: the text can quote the token.
                why = "refused: %s" % type(e).__name__
        if claims is None:
            raise Refused("a token of '%s' %s" % (config.alias, why))
        for name, wanted in config.required.items():
            if not _matches(claims.get(name), wanted):
                raise Refused("a token of '%s' whose claim '%s' is not the one required" % (config.alias, name))
        return self._principal(claims)

    def _principal(self, claims: Dict[str, Any]) -> Principal:
        config = self.config
        who = _name(claims.get(config.principal))
        if who is None:
            raise Refused(
                "a token of '%s' with no claim '%s' to know its principal by" % (config.alias, config.principal)
            )
        shown = _name(claims.get(config.display)) if config.display else None
        return Principal(
            id="%s:%s" % (config.alias, who),
            name=shown or who,
            auth=self._auth,
            groups=groups_of(claims.get(config.groups)) if config.groups else frozenset(),
            expires=float(claims["exp"]) + config.clock_skew,
        )


def header_of(token: str) -> Optional[Dict[str, Any]]:
    """The header of a JWT, unverified; None for what is not one."""
    import jwt

    try:
        return jwt.get_unverified_header(token)
    except jwt.PyJWTError:
        return None


def issuer_of(token: str) -> Optional[str]:
    """Who a token says signed it: which configuration it is held to, and no more is taken from it."""
    import jwt

    try:
        claims = jwt.decode(token, options={"verify_signature": False})
    except (jwt.PyJWTError, ValueError):
        return None
    issuer = claims.get("iss")
    return issuer if isinstance(issuer, str) else None


def _matches(claim: Any, wanted: Any) -> bool:
    """Whether a claim is what is required, or a list with that in it. ``True`` is not 1, and "1" is neither."""
    values = claim if isinstance(claim, list) else [claim]
    return any(type(value) is type(wanted) and value == wanted for value in values)


def _name(claim: Any) -> Optional[str]:
    """A claim as a name: text of one line, and not an endless one."""
    if not isinstance(claim, str) or not claim.strip() or len(claim) > _LONGEST or not claim.isprintable():
        return None
    return claim


def groups_of(claim: Any) -> FrozenSet[str]:
    """The groups in a claim: a list of names, or one."""
    values = claim if isinstance(claim, list) else [claim]
    return frozenset(name for name in map(_name, values[:_MOST_GROUPS]) if name is not None)


class OidcAuthenticator:
    """Admits a bearer token of one of the issuers configured; recognises nobody else's."""

    name = "oidc"

    def __init__(self, issuers: List[Verifier]):
        self._issuers = issuers

    async def authenticate(self, request: Request) -> Optional[Principal]:
        credential = bearer(request)
        if credential is None or header_of(credential) is None:
            return None
        issuer = issuer_of(credential)
        # One issuer can be configured twice, for the people and for the jobs it signs
        # tokens of: each has an audience, and claims, of its own.
        trusted = [verifier for verifier in self._issuers if verifier.config.issuer == issuer]
        if not trusted:
            return None
        refused = []
        for verifier in trusted:
            try:
                return await verifier.verify(credential)
            except Refused as e:
                refused.append(str(e))
        raise Refused("; ".join(refused))
