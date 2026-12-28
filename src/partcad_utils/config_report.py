#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""How a resolved configuration and a process environment are reported.

Two reports, and five commands that print one of them: `pc config` and
`pc system status config|env` in the client, `pc daemon status config|env` on
the far side of the daemon boundary. The client and the daemon are not the same
machine once a daemon can be remote, which is the whole reason both halves
exist; what must not differ is *what a report says*, and in particular what it
leaves out.

So the answer lives here, in the package both sides already share, rather than
once in the CLI and once in ``core/operations.py``. Two copies of a redaction
rule are one copy that stops redacting.
"""

import os
import re

from . import cache_place
from .user_config import ATTRIBUTE_OPTIONS, DEFAULT_CAE_IMPLEMENTATIONS

# What is printed in place of a value that must not be printed. Deliberately not
# an empty string and not the value's own length: the reader of a status report
# is asking "is this configured, and with what shape", and a blank tells them
# neither.
SCRUBBED = "<scrubbed>"

# Configuration options whose value is a secret rather than a setting. These are
# reported as whether they are set and never as what they are: this output is
# what people paste into bug reports and screen recordings, and a shared secret
# that runs commands on another machine is not a thing to put in either.
#
# Named one by one rather than matched on the spelling: a rule like "anything
# ending in key" would hide 'cacheRemoteNamespace' keys and the git signing key
# that people legitimately need to read back, and would go on hiding things
# nobody meant to hide as options are added. The environment below is the one
# place a pattern is right, and the comment there says why.
# A command that prints a credential can have one among its arguments.
SECRET_OPTIONS = ("remote_sandbox_token", "cache_bucket_credential_command")

# Options that are personal rather than secret, reported the same way and for
# the reason the 'user' section below is: where somebody is on Earth is not a
# thing to paste into a bug report. Whether it is set is what a report about
# "why did the store not pick my nearest shop" needs.
PERSONAL_OPTIONS = ("location",)

# The 'user' section is personally identifiable information in its entirety --
# a name, an email address, a shipping address, a billing address -- so unlike
# every other option below, none of its values is reportable. What a report can
# say about it is which fields are configured, which is what somebody asking
# "why does my BOM have no address on it" actually needs.
#
# Not an entry in SECRET_OPTIONS, whose answer is "<set>"/"<not set>": PIIConfig
# populates 'shippingAddress' and 'billingAddress' whether or not anything was
# configured, so the section is *always* truthy and "<set>" would be a wrong
# answer on a machine that has never configured any of it.
PII_OPTION = "pii_config"

# The 'parameters' section: the user's overrides of objects' parameters, by
# object, and what 'pc login' saves a plugin's credentials as. Reported in full
# but for the credentials among them (see 'is_credential_parameter'): which
# object has which overrides is what somebody asking "why is my part this size"
# needs to read, and a token is not.
PARAMETERS_OPTION = "parameter_config"

# The 'remotes' section: the servers of 'pc remote', each with how to log in to it.
REMOTES_OPTION = "remotes"

# The fields of a 'git.auth' entry that are credentials, by their configuration
# names. The entry itself is reported -- which hosts have credentials configured
# is exactly what somebody debugging a private dependency needs to see, and it
# is the question 'GitCallbacks' fails with an answer to -- but a password or a
# passphrase in it is not. 'username' and 'sshKey' stay readable: "the wrong
# account" and "the wrong key file" are the two things that report is for.
SECRET_GIT_AUTH_FIELDS = ("password", "sshKeyPassphrase")

# The prefix PartCAD's own environment variables carry, and the only one a
# report enumerates. One PartCAD variable does not have it --
# IGNORE_BUNDLED_OPENSCAD, which is a property of a standalone bundle rather
# than of a run, so a user sets it once in their shell -- and reporting the
# prefix is still the right rule: every other name in a process environment
# belongs to somebody else, and a status report that dumps an arbitrary
# environment is a status report nobody can paste anywhere.
ENV_PREFIX = "PC_"

# The word an environment variable's name carries when its value authenticates
# this process to something else. Matched between underscores so that a name
# merely containing the letters -- PC_MONKEY_SOMETHING -- is not mistaken for
# one, and applied only within the PC_ namespace above, which is PartCAD's own:
# a pattern over names PartCAD chose is a pattern that cannot surprise it.
#
# 'DSN' is deliberately absent. PartCAD's only PC_*_DSN is
# PC_TELEMETRY_SENTRY_DSN, and a Sentry DSN is a publishable client key rather
# than a credential -- PartCAD's own default one is a literal in
# 'user_config.py', and `pc config` prints whichever is in effect. Scrubbing it
# here would hide, from the report people paste into a bug, the one telemetry
# setting that says where their reports went.
#
# A session and a cookie are among them: either one is a login, to whoever
# holds it, and both are what a website's sign-in leaves behind.
AUTH_WORDS = r"TOKENS?|SECRETS?|PASSWORDS?|PASSWD|KEYS?|CREDENTIALS?|AUTH|SESSIONS?|COOKIES?"
AUTH_KEY_PATTERN = re.compile(r"(?:^|_)(?:%s)(?:_|$)" % AUTH_WORDS, re.IGNORECASE)


def is_auth_key(name: str) -> bool:
    """Whether an environment variable's name says its value authenticates."""
    return bool(AUTH_KEY_PATTERN.search(name))


# The same words, for the parameters of the objects in the 'parameters' section
# of the configuration file - which is where 'pc login' keeps what a plugin
# signs in with ('save_parameter_overrides'): Printables' 'token', Cults3D's
# 'api_key', GrabCAD's 'session'. Those names are the plugins' authors', not
# PartCAD's, so this is a rule about spelling rather than a list - and a
# stricter one than the environment's: the word has to *end* the name. What a
# parameter holds is its last word, so a 'token' and an 'api_key' are
# credentials, and a part's 'key_width' or a plugin's 'token_url' are not. A
# name in camelCase ('apiKey') is read as its words.
CREDENTIAL_PARAMETER_PATTERN = re.compile(r"(?:^|_)(?:%s)$" % AUTH_WORDS, re.IGNORECASE)


def is_credential_parameter(name) -> bool:
    """Whether a parameter's name says its value is a credential (see CREDENTIAL_PARAMETER_PATTERN).

    Asked by these reports, which print such a value as scrubbed, and by the
    cache of a package a repository plugin serves, which is keyed on whether
    one is set and not on what it is ('ProjectExternalRepository').
    """
    if not isinstance(name, str):
        return False
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).replace("-", "_")
    return bool(CREDENTIAL_PARAMETER_PATTERN.search(words))


# The variables that set a PERSONAL_OPTIONS option, scrubbed like a credential.
PERSONAL_ENV = ("PC_LOCATION",)


# Options reported under the name they are configured with rather than the
# attribute they are kept in. The report otherwise prints attribute names, and
# for these the two spellings were far enough apart to mislead: 'pc cae fea
# --help', the docs and the configuration file say 'caeFeaImplementation', and a
# report saying 'cae_fea_implementation' was copied into a configuration file,
# where it configures nothing.
REPORTED_AS = {
    **{
        "cae_%s_implementation" % analysis: "cae%sImplementation" % analysis.capitalize()
        for analysis in DEFAULT_CAE_IMPLEMENTATIONS
    },
    "cam_implementation": "camImplementation",
}


# Options kept in an attribute that is not their name in snake case, beyond those a
# command line sets ('user_config.ATTRIBUTE_OPTIONS').
_KEPT_IN = {
    "user": PII_OPTION,
    "parameters": PARAMETERS_OPTION,
}
_ATTRIBUTES = {option: attribute for attribute, option in ATTRIBUTE_OPTIONS.items()}


def reported_name(option: str) -> str:
    """What the option of a configuration file is called in these reports."""
    attribute = _KEPT_IN.get(option) or _ATTRIBUTES.get(option)
    if attribute is None:
        attribute = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", option).replace(".", "_").lower()
    return REPORTED_AS.get(attribute, attribute)


def of_the_workspace(config) -> dict:
    """What of a report a file of the workspace says ('partcad_utils.workspace_config'), by its name there, and which.

    Without what the environment or the command line says over them.
    """
    files = config.workspace_settings()
    found = {}
    said = ((files.repository, "the repository's"), (files.checkout, "this checkout's")) if files is not None else ()
    for settings, whose in said:
        for option, value in settings.values.items():
            paths = [option]
            if isinstance(value, dict) and option in ("git", "plugin", "simulation", "telemetry"):
                # Sections whose keys are options, reported each by its own name.
                paths = ["%s.%s" % (option, path) for path in _paths(value)]
            found.update({reported_name(path): whose for path in paths if not config.outranks_files(path)})
    return found


def _paths(section: dict):
    for key, value in section.items():
        if isinstance(value, dict) and key not in ("auth", "config"):
            yield from ("%s.%s" % (key, path) for path in _paths(value))
        else:
            yield key


def report_lines(config):
    """What `pc config`, `pc system status config` and `pc daemon status config` print: which files, and each option.

    An option says so where it is the workspace's own rather than the user's, and which
    of its two files has the last word: the same user has another workspace in which it
    is not.
    """
    path = config.get_config_path()
    yield "Configuration file: %s%s" % (path, "" if os.path.exists(path) else " (absent)")
    files = config.workspace_settings()
    if files is not None:
        for whose, settings in (("this repository", files.repository), ("this checkout", files.checkout)):
            yield "Configuration file of %s: %s%s" % (whose, settings.path, "" if settings.values else " (absent)")
    own = of_the_workspace(config)
    for key, value in resolved_options(config):
        yield "%s: %s%s" % (key, value, "  (%s)" % own[key] if key in own else "")
    theirs = cache_place.told(config)
    if theirs is not None:
        # No option says so: it is what is said of the remote, and how it is used.
        used = cache_place.place(config)
        read = used is not None and used.where == theirs.where
        yield "Cache of its remote: %s, %s" % (theirs.url, "read and never written" if read else "not read here")


def resolved_options(config):
    """Every option the configuration resolved, whatever shape it is kept in.

    'vars()' alone is not that. An option kept as a *property* -- which is how
    'pythonSandbox' notices being assigned, so that '--python-sandbox' counts as
    a decision and a startup default does not -- keeps its value in a private
    attribute and its name on the class. So it dropped out of the command whose
    whole job is to say what the configuration resolved to.
    """
    for key, value in vars(config).items():
        if not callable(value) and not key.startswith("_"):
            yield REPORTED_AS.get(key, key), option_value(key, value)
    for key, member in vars(type(config)).items():
        if isinstance(member, property) and not key.startswith("_"):
            yield key, option_value(key, getattr(config, key))


def option_value(key, value):
    """The value, or as much of it as a report may carry."""
    if key in SECRET_OPTIONS or key in PERSONAL_OPTIONS:
        return "<set>" if value else "<not set>"
    if key == "git_auth":
        return _git_auth(value)
    if key == PII_OPTION:
        return _fields_only(value)
    if key == PARAMETERS_OPTION:
        return _parameters(value)
    if key == REMOTES_OPTION:
        return _remotes(value)
    return value


def _remotes(value):
    """The 'remotes' section with each remote's 'auth' reported by its type alone.

    Which server serves which workspace is what somebody asking "where did this
    command run" needs. How it logs in can hold a secret whatever it is called: a
    command's arguments, an identity provider's client secret. A credential in the
    URL is refused where it is read ('partcad_client.remote.config'), and is taken
    out here all the same, since a report is what is asked for when something is
    refused.
    """
    if not isinstance(value, dict):
        return SCRUBBED if value else value
    reported = {}
    for name, entry in value.items():
        if not isinstance(entry, dict):
            reported[name] = SCRUBBED
            continue
        reported[name] = shown = dict(entry)
        if isinstance(shown.get("url"), str):
            shown["url"] = re.sub(r"(?<=://)[^/@]*:[^/@]*@", SCRUBBED + "@", shown["url"].partition("?")[0])
        if "auth" in shown:
            auth = shown["auth"]
            kind = auth.get("type") if isinstance(auth, dict) else None
            rest = isinstance(auth, dict) and len(auth) > 1
            shown["auth"] = {"type": kind, **({"...": SCRUBBED} if rest else {})} if kind else SCRUBBED
    return reported


def _git_auth(value):
    """A 'git.auth' mapping with its credentials taken out.

    Returned as plain data rather than as the configuration view it came from,
    because the view reads through to the live configuration -- scrubbing a copy
    is the only way to scrub it at all.
    """
    try:
        entries = dict(value.to_dict() if hasattr(value, "to_dict") else value)
    except Exception:  # pylint: disable=broad-except  # pragma: no cover
        # A shape nothing here recognizes is one nothing here can redact.
        return SCRUBBED
    reported = {}
    for host, entry in entries.items():
        if not isinstance(entry, dict):
            reported[host] = SCRUBBED
            continue
        reported[host] = {
            field: (SCRUBBED if field in SECRET_GIT_AUTH_FIELDS else field_value)
            for field, field_value in entry.items()
        }
    return reported


def _parameters(value):
    """The 'parameters' section with every credential in it scrubbed, at any depth.

    Plain data, like '_git_auth', for the same reason. A credential that is set
    to nothing is reported as it is, an empty string: an empty value is no
    secret, and it is the answer to "why does the plugin say I am not logged in".
    """
    try:
        entries = dict(value.to_dict() if hasattr(value, "to_dict") else value)
    except Exception:  # pylint: disable=broad-except  # pragma: no cover
        # A shape nothing here recognizes is one nothing here can redact.
        return SCRUBBED
    return _without_credentials(entries)


def _without_credentials(values: dict) -> dict:
    """'parameters' as it is kept - object name -> {parameter: value} - with every credential scrubbed.

    The first level is objects, and an object is kept whatever it is called:
    a part may be named 'hex_key', and its overrides are settings. An entry
    there that is not an object's parameters is not the shape of an override,
    and is read as a parameter of its own.
    """
    reported = {}
    for name, value in values.items():
        if isinstance(value, dict):
            reported[name] = {parameter: _parameter_value(parameter, item) for parameter, item in value.items()}
        else:
            reported[name] = _parameter_value(name, value)
    return reported


def _parameter_value(name, value):
    """A parameter's value as reported: a credential's whole value scrubbed, whatever its shape.

    The name is asked first. A session a plugin keeps as a mapping is the
    session, and reading into it first is what printed its 'id' (nothing called
    'id' is a credential). Below a parameter that is not one, names are still
    asked, in mappings and in lists alike: an account kept as '{name, token}'
    has its token scrubbed and its name printed.
    """
    if is_credential_parameter(name) and value not in (None, ""):
        return SCRUBBED
    if isinstance(value, dict):
        return {key: _parameter_value(key, item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_parameter_value(None, item) for item in value]
    return value


def _fields_only(value):
    """A mapping reported as which of its fields are configured, and nothing else.

    Every value is replaced, one level down as well, so a nested address is not
    the hole this leaves. A field that resolved to nothing says so rather than
    being scrubbed: "not configured" is not a thing to hide, and it is usually
    the answer somebody is looking for.
    """
    try:
        entries = dict(value.to_dict() if hasattr(value, "to_dict") else value)
    except Exception:  # pylint: disable=broad-except  # pragma: no cover
        # A shape nothing here recognizes is one nothing here can redact.
        return SCRUBBED
    return {field: _field_value(field_value) for field, field_value in entries.items()}


def _field_value(value):
    if isinstance(value, dict):
        return {field: _field_value(field_value) for field, field_value in value.items()}
    return SCRUBBED if value else "<not set>"


def environment(environ=None):
    """The PartCAD variables of a process environment, sorted, secrets scrubbed.

    ``environ`` defaults to this process's own, which is what makes the same
    function answer for the client and for the daemon: each side calls it in the
    process whose environment is being asked about.
    """
    environ = os.environ if environ is None else environ
    for name in sorted(environ):
        if name.startswith(ENV_PREFIX):
            yield name, (SCRUBBED if is_auth_key(name) or name in PERSONAL_ENV else environ[name])
