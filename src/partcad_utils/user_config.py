#
# PartCAD, 2025
# OpenVMP, 2023
#
# Author: Roman Kuzmenko
# Created: 2023-12-30
#
# Licensed under Apache License, Version 2.0.

import hashlib
import importlib._bootstrap
import importlib._bootstrap_external
import importlib.machinery
import importlib.util
import io
import locale
import math
import os
import re
import shutil
from typing import Any, Dict, Optional, cast

import vyper

from . import cae_kinds
from . import conda as pc_conda
from . import logging as pc_logging
from . import user_locale
from .booleans import to_bool
from .utils import is_editable_install

# IMPORTANT:
# We need to maintain setting default values in both the CLI and the user_config, because of:
# 1) CLI needs default values to show them to the user
# 2) CLI pushes the default values to user_config unconditionally (if no user values are set)
# 3) user_config is used outside of CLI, where CLI default values are not available


class BaseConfig(dict):
    def __init__(self, v: vyper.Vyper, path: str):
        self._v = v
        self._path = path

    @property
    def _config(self) -> dict:
        return cast(dict, self._v.get(self._path) or {})

    def __getitem__(self, key):
        return self._config.get(key)

    def __setitem__(self, key, value):
        config = self._config
        config[key] = value
        self._v.set(self._path, config)

    def __delitem__(self, key):
        config = self._config
        if key in config:
            del config[key]
            self._v.set(self._path, config)

    def __iter__(self):
        return iter(self._config)

    def __contains__(self, key):
        # The 'dict' this subclasses is never filled -- everything is in the
        # Vyper behind it -- so without this every 'in' answered False.
        return key in self._config

    def __len__(self):
        return len(self._config)

    def __getattr__(self, key):
        return self._config.get(key)

    def __repr__(self):
        return f"{self.__class__.__name__}({self._config})"

    def to_dict(self):
        return self._config.copy()


class GitConfig(BaseConfig):
    def __init__(self, v):
        super().__init__(v, "git.config")


class GitAuthConfig(BaseConfig):
    """Credentials for private Git remotes, keyed by host (or "default")."""

    def __init__(self, v):
        super().__init__(v, "git.auth")


class PIIConfig(BaseConfig):
    def __init__(self, v):
        super().__init__(v, "user")
        self.__populate_addresses()

    def __populate_addresses(self):
        data = self._config
        child_fields = ["shippingAddress", "billingAddress"]
        parent_fields = [field for field in data.keys() if field not in child_fields]

        for address_type in child_fields:
            if address_type in data:
                for field in parent_fields:
                    if field not in data[address_type]:
                        data[address_type][field] = data.get(field)
            else:
                data[address_type] = {field: data.get(field) for field in parent_fields}

        self._v.set(self._path, data)


class ParametersConfig(BaseConfig):
    def __init__(self, v):
        super().__init__(v, "parameters")


# TODO(clairbee): make TelemetryConfig a subclass of BaseConfig
class TelemetryConfig(dict):
    def __init__(self, v: vyper.Vyper):
        self.v = v
        self.v.bind_env("telemetry.type", "PC_TELEMETRY_TYPE")
        self.v.bind_env("telemetry.detail", "PC_TELEMETRY_DETAIL")
        self.v.bind_env("telemetry.env", "PC_TELEMETRY_ENV")
        self.v.bind_env("telemetry.performance", "PC_TELEMETRY_PERFORMANCE")
        self.v.bind_env("telemetry.failures", "PC_TELEMETRY_FAILURES")
        self.v.bind_env("telemetry.debug", "PC_TELEMETRY_DEBUG")
        self.v.bind_env("telemetry.sentryDsn", "PC_TELEMETRY_SENTRY_DSN")
        self.v.bind_env("telemetry.sentryShutdownTimeout", "PC_TELEMETRY_SENTRY_SHUTDOWN_TIMEOUT")
        self.v.bind_env("telemetry.sentryAttachStacktrace", "PC_TELEMETRY_SENTRY_ATTACH_STACKTRACE")
        self.v.bind_env("telemetry.sentryTracesSampleRate", "PC_TELEMETRY_SENTRY_TRACES_SAMPLE_RATE")
        self.v.register_alias("telemetry.environment", "telemetry.env")

    @property
    def type(self):
        try:
            if self.v.is_set("telemetry.type"):
                return self.v.get_string("telemetry.type")
        except:  # pragma: no cover
            # Workaround for https://github.com/alexferl/vyper/pull/71
            if "telemetry.type" in self.v._override:
                return self.v._override["telemetry.type"]
            telemetry = self.v._config.get("telemetry", {})
            if "type" in telemetry:
                return telemetry["type"]

        return "sentry"

    @property
    def detail(self):
        """How deep the tracing goes: 'actions' (the default) or 'methods'.

        'actions' is one span per operation PartCAD names - the processes and
        the actions its own log lines are built from ('Action: InitWrapper',
        'Process: ListAssemblies'). That is the shape of what a command does.

        'methods' adds a span for every instrumented method underneath them.
        It is what a trace needs to answer "where inside this did the time go",
        and it is expensive in a way that is easy to miss: creating one part
        goes through a dozen instrumented methods, so a package of eight
        thousand of them is a quarter of a million spans for a listing. It is
        available, and it is not the default.
        """
        try:
            if self.v.is_set("telemetry.detail"):
                return self.v.get_string("telemetry.detail")
        except Exception:  # pragma: no cover
            # Workaround for https://github.com/alexferl/vyper/pull/71
            if "telemetry.detail" in self.v._override:
                return self.v._override["telemetry.detail"]
            telemetry = self.v._config.get("telemetry", {})
            if "detail" in telemetry:
                return telemetry["detail"]

        return "actions"

    @property
    def env(self):
        try:
            if self.v.is_set("telemetry.env"):
                return self.v.get_string("telemetry.env")
        except Exception:  # pragma: no cover
            # Workaround for https://github.com/alexferl/vyper/pull/71
            if "telemetry.env" in self.v._override:
                return self.v._override["telemetry.env"]
            telemetry = self.v._config.get("telemetry", {})
            if "env" in telemetry:
                return telemetry["env"]

        if is_editable_install(pc_logging):
            return "dev"
        else:
            return "prod"

    @property
    def performance(self):
        try:
            if self.v.is_set("telemetry.performance"):
                return self.v.get_bool("telemetry.performance")
        except Exception:  # pragma: no cover
            # Workaround for https://github.com/alexferl/vyper/pull/71
            if "telemetry.performance" in self.v._override:
                return to_bool(self.v._override["telemetry.performance"])
            telemetry = self.v._config.get("telemetry", {})
            if "performance" in telemetry:
                return to_bool(telemetry["performance"])

        return True

    @property
    def failures(self):
        try:
            if self.v.is_set("telemetry.failures"):
                return self.v.get_bool("telemetry.failures")
        except Exception:  # pragma: no cover
            # Workaround for https://github.com/alexferl/vyper/pull/71
            if "telemetry.failures" in self.v._override:
                return to_bool(self.v._override["telemetry.failures"])
            telemetry = self.v._config.get("telemetry", {})
            if "failures" in telemetry:
                return to_bool(telemetry["failures"])

        return True

    @property
    def debug(self):
        try:
            if self.v.is_set("telemetry.debug"):
                return self.v.get_bool("telemetry.debug")
        except Exception:  # pragma: no cover
            # Workaround for https://github.com/alexferl/vyper/pull/71
            if "telemetry.debug" in self.v._override:
                return to_bool(self.v._override["telemetry.debug"])
            telemetry = self.v._config.get("telemetry", {})
            if "debug" in telemetry:
                return to_bool(telemetry["debug"])

        return False

    @property
    def sentry_dsn(self):
        try:
            if self.v.is_set("telemetry.sentryDsn"):
                return self.v.get_string("telemetry.sentryDsn")
        except Exception:  # pragma: no cover
            # Workaround for https://github.com/alexferl/vyper/pull/71
            if "telemetry.sentryDsn" in self.v._override:
                return self.v._override["telemetry.sentryDsn"]
            telemetry = self.v._config.get("telemetry", {})
            if "sentryDsn" in telemetry:
                return telemetry["sentryDsn"]

        # TODO(clairbee): create a load balancer for Sentry
        # return "https://sentry.partcad.org"
        return "https://3a80dc66ff544e5000cb4c50751f0eca@o4508651588485120.ingest.us.sentry.io/4508651601526784"

    @property
    def sentry_shutdown_timeout(self):
        try:
            if self.v.is_set("telemetry.sentryShutdownTimeout"):
                return self.v.get_float("telemetry.sentryShutdownTimeout")
        except Exception:  # pragma: no cover
            # Workaround for https://github.com/alexferl/vyper/pull/71
            if "telemetry.sentryShutdownTimeout" in self.v._override:
                return self.v._override["telemetry.sentryShutdownTimeout"]
            telemetry = self.v._config.get("telemetry", {})
            if "sentryShutdownTimeout" in telemetry:
                return telemetry["sentryShutdownTimeout"]

        return 3.0

    @property
    def sentry_attach_stacktrace(self):
        try:
            if self.v.is_set("telemetry.sentryAttachStacktrace"):
                return self.v.get_bool("telemetry.sentryAttachStacktrace")
        except Exception:  # pragma: no cover
            # Workaround for https://github.com/alexferl/vyper/pull/71
            if "telemetry.sentryAttachStacktrace" in self.v._override:
                return to_bool(self.v._override["telemetry.sentryAttachStacktrace"])
            telemetry = self.v._config.get("telemetry", {})
            if "sentryAttachStacktrace" in telemetry:
                return to_bool(telemetry["sentryAttachStacktrace"])

        return False

    @property
    def sentry_traces_sample_rate(self):
        try:
            if self.v.is_set("telemetry.sentryTracesSampleRate"):
                return self.v.get_float("telemetry.sentryTracesSampleRate")
        except Exception:  # pragma: no cover
            # Workaround for https://github.com/alexferl/vyper/pull/71
            if "telemetry.sentryTracesSampleRate" in self.v._override:
                return self.v._override["telemetry.sentryTracesSampleRate"]
            telemetry = self.v._config.get("telemetry", {})
            if "sentryTracesSampleRate" in telemetry:
                return telemetry["sentryTracesSampleRate"]

        return 1.0

    def __repr__(self):
        properties = []
        for name, val in vars(TelemetryConfig).items():
            if isinstance(val, property):
                properties.append((name, val.__get__(self, TelemetryConfig)))
        return str({k: v for k, v in properties})

    def summary(self) -> dict:
        """The telemetry this configuration asks for, as a client sends it to a daemon.

        Telemetry is set up once per process (`partcad_utils.telemetry`), so a
        daemon reports with the settings it was started with, whoever it then
        serves. A client sends this with `context.create`, and a daemon whose own
        summary differs says so (`TELEMETRY_KEYS`). The DSN goes as a digest:
        equality is all that is compared, and the value is nobody else's business.
        """
        return {
            "type": str(self.type),
            "detail": str(self.detail),
            "env": str(self.env),
            "performance": bool(to_bool(self.performance)),
            "failures": bool(to_bool(self.failures)),
            "debug": bool(to_bool(self.debug)),
            "sentryDsn": hashlib.sha256(str(self.sentry_dsn).encode("utf-8")).hexdigest()[:16],
            "sentryAttachStacktrace": bool(to_bool(self.sentry_attach_stacktrace)),
            "sentryTracesSampleRate": float(self.sentry_traces_sample_rate),
            "sentryShutdownTimeout": float(self.sentry_shutdown_timeout),
        }


# The telemetry settings, by the name the configuration file and `summary` give
# them, with the environment variable that sets each: what a client hands a
# daemon it starts, since a daemon has no command line flags for them.
TELEMETRY_KEYS = {
    "type": "PC_TELEMETRY_TYPE",
    "detail": "PC_TELEMETRY_DETAIL",
    "env": "PC_TELEMETRY_ENV",
    "performance": "PC_TELEMETRY_PERFORMANCE",
    "failures": "PC_TELEMETRY_FAILURES",
    "debug": "PC_TELEMETRY_DEBUG",
    "sentryDsn": "PC_TELEMETRY_SENTRY_DSN",
    "sentryShutdownTimeout": "PC_TELEMETRY_SENTRY_SHUTDOWN_TIMEOUT",
    "sentryAttachStacktrace": "PC_TELEMETRY_SENTRY_ATTACH_STACKTRACE",
    "sentryTracesSampleRate": "PC_TELEMETRY_SENTRY_TRACES_SAMPLE_RATE",
}


def telemetry_differences(ours: dict, theirs: dict) -> list:
    """The keys on which two telemetry summaries disagree, in `TELEMETRY_KEYS` order.

    A key only one of them has is not a difference: a client from another
    release may send fewer, or more.
    """
    if not isinstance(ours, dict) or not isinstance(theirs, dict):
        return []
    return [key for key in TELEMETRY_KEYS if key in ours and key in theirs and ours[key] != theirs[key]]


def read_config_text(path) -> str:
    """The text of a configuration file PartCAD keeps for the user, which it writes as UTF-8.

    It did not always: it used to write and read these files in the encoding of
    the locale, which on Windows is a code page (1252 in Western Europe, 1251
    for Cyrillic, ...) rather than UTF-8. A file written that way with anything
    outside ASCII in it -- a path under 'C:\\Users\\Иван', say -- does not
    decode as UTF-8, and refusing it would throw away the user's settings over
    a change they did not make. So it is read in the locale's encoding as it
    was written, and the next save writes it as UTF-8.

    Its lines end as a file read as text has them, with "\n", however the file
    ends them. A comment kept the "\r" of a file from Windows otherwise, and
    writing the file back as text there made "\r\r\n" of it: a blank line
    after every comment, and another with each change.
    """
    with open(path, "rb") as f:
        data = f.read()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode(locale_encoding())
    return text.replace("\r\n", "\n").replace("\r", "\n")


def locale_encoding() -> str:
    """The encoding of the locale itself, which is what older versions wrote files in.

    Not 'locale.getpreferredencoding()': in Python's UTF-8 mode that answers
    "utf-8" whatever the locale is, and from Python 3.15 UTF-8 mode is on by
    default (PEP 686). Asked there, the fallback above would decode as UTF-8 a
    second time and fail on exactly the files it exists for. 'getencoding()'
    ignores UTF-8 mode. It arrived in 3.11; below that UTF-8 mode is off unless
    somebody turned it on, so 'getpreferredencoding()' still means the locale.
    """
    getencoding = getattr(locale, "getencoding", None)
    if getencoding is not None:
        return getencoding()
    return locale.getpreferredencoding(False)


def _positive_count(value):
    """'value' as a positive whole number, or None: text that is one counts, a boolean does not."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _positive_seconds(value):
    """'value' as a positive, finite number of seconds, or None.

    A setting read from the environment arrives as text, so text that is a
    number is one; a boolean is not, although Python would count it as 1.
    """
    if value is None or isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) and value > 0 else None


AGENT_ISSUES_POLICIES = ("auto", "ask", "off")


def agent_issues_policy(value) -> str:
    """'agentIssues' as one of AGENT_ISSUES_POLICIES. YAML reads a bare 'off' as False."""
    if value is False:
        return "off"
    text = str(value).strip().lower() if value is not None else ""
    if text in ("false", "no", "0"):
        return "off"
    return text if text in AGENT_ISSUES_POLICIES else "auto"


def _length_or(value, default):
    """'value' as a finite, non-negative length in millimetres, or 'default' if it is not one.

    Read the way '_seconds_or' reads a duration: text from the environment that
    is a number is one, a boolean is not, and nought is a setting.
    """
    return _seconds_or(value, default)


def _seconds_or(value, default):
    """'value' as a finite, non-negative number of seconds, or 'default' if it is not one.

    Read the way '_positive_seconds' reads one - text from the environment that
    is a number is one, a boolean is not - except that nought is a setting here:
    'store everything, however quickly it was built'.
    """
    if value is None or isinstance(value, bool):
        return default
    try:
        value = float(value)
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) and value >= 0 else default


# The 'look' section and the variables that set each of its fields, by the
# field's path in it. Read by hand rather than bound with vyper: binding a
# variable to a key two levels down makes vyper raise KeyError on reading it
# whenever the configuration file has the section without that key (see
# SECTION_PATHS), which is the ordinary way to write one.
LOOK_OPTION = "look"
LOOK_ENVIRONMENT = (
    (("background",), "PC_LOOK_BACKGROUND"),
    (("lighting", "studio"), "PC_LOOK_LIGHTING_STUDIO"),
    (("lighting", "ambient"), "PC_LOOK_LIGHTING_AMBIENT"),
)


def look_section(section, environ=None):
    """The 'look' section as this machine says it: the file's, with each 'PC_LOOK_*' variable set over it.

    A copy, and None where neither says anything. What is not a mapping is kept
    as it is, for 'partcad.scene_look.configured' to say what is wrong with it;
    so is every value, the text of a variable included - that is where the
    grammar is (a scene's own look's).
    """
    environ = os.environ if environ is None else environ
    if section is not None and not isinstance(section, dict):
        if hasattr(section, "to_dict"):
            section = section.to_dict()
        elif not hasattr(section, "items"):
            return section
    look = {key: (dict(value) if hasattr(value, "items") else value) for key, value in (section or {}).items()}
    for path, variable in LOOK_ENVIRONMENT:
        text = environ.get(variable)
        if text is None or not text.strip():
            continue
        where = look
        for key in path[:-1]:
            if not isinstance(where.get(key), dict):
                where[key] = {}
            where = where[key]
        where[path[-1]] = text.strip()
    return look or None


def absolute_state_dir(value, base: Optional[str] = None) -> str:
    """An internal state directory as the absolute path every process means by it.

    '~' is expanded, and a relative path is joined to ``base`` -- the working
    directory when none is given. The directory is handed from a client to the
    daemon it starts, and the daemon serves from '/', so a relative path is one
    that two processes would read as two directories: the daemon's files
    (see 'partcad_utils.workspace') in one and the client looking for them in
    the other.
    """
    value = os.path.expanduser(str(value))
    if not os.path.isabs(value):
        value = os.path.join(base or os.getcwd(), value)
    return os.path.normpath(value)


# The attributes a command line sets ('pc --offline', '--internal-state-dir',
# ...), and the option each is read from. Setting the attribute alone changed
# this process and nothing else: 'to_dict' reads the options, so the daemon
# doing the work was handed the configuration file's value and never the flag's.
# 'UserConfig.apply' sets both. 'python_sandbox' and 'threads_max' are absent
# because they are properties that 'to_dict' reads already.
ATTRIBUTE_OPTIONS = {
    "cache": "cacheFiles",
    "cache_dependencies_ignore": "cacheDependenciesIgnore",
    "cache_max_entry_size": "cacheFilesMaxEntrySize",
    "cache_memory": "cacheMem",
    "cache_memory_double_cache_max_entry_size": "cacheMemoryDoubleCacheMaxEntrySize",
    "cache_memory_max_entry_size": "cacheMemoryMaxEntrySize",
    "cache_min_entry_size": "cacheFilesMinEntrySize",
    "cache_remote": "cacheRemote",
    "cache_remote_server": "cacheRemoteServer",
    "cache_bucket": "cacheBucket",
    "cache_s3": "cacheS3",
    "cache_s3_bucket": "cacheS3Bucket",
    "cache_s3_endpoint_url": "cacheS3EndpointUrl",
    "devel_index": "develIndex",
    "force_update": "forceUpdate",
    "ignore_bundled_openscad": "ignoreBundledOpenscad",
    "internal_state_dir": "internalStateDir",
    "javascript_sandbox": "javascriptSandbox",
    "offline": "offline",
}


# The options a user configuration resolves to, by their configuration-file
# names. This is what travels when one process hands its configuration to
# another; a new option belongs here, or the daemon will keep resolving it from
# its own environment instead of the caller's.
OPTION_KEYS = (
    "threadsMax",
    "cacheMem",
    "cacheFiles",
    "cacheFilesMaxEntrySize",
    "cacheFilesMinEntrySize",
    "cacheFilesMinBuildTime",
    "cacheMemoryMaxEntrySize",
    "cacheMemoryDoubleCacheMaxEntrySize",
    "cacheRemote",
    "cacheRemoteServer",
    "cacheRemoteNamespace",
    "cacheRemoteExpiration",
    "cacheRemoteMaxEntrySize",
    "cacheRemoteMinEntrySize",
    "cacheRemoteMinBuildTime",
    "cacheS3",
    "cacheS3Bucket",
    "cacheS3Prefix",
    "cacheS3Region",
    "cacheS3EndpointUrl",
    "cacheS3MaxEntrySize",
    "cacheS3MinEntrySize",
    "cacheS3MinBuildTime",
    "cacheBucket",
    "cacheBucketWrite",
    "cacheBucketRegion",
    "cacheBucketEndpointUrl",
    "cacheBucketCredentialCommand",
    "cacheBucketMaxEntrySize",
    "cacheBucketMinEntrySize",
    "cacheBucketMinBuildTime",
    "cacheDependenciesIgnore",
    "cacheBypass",
    "exportMaxSize",
    "resultMaxSize",
    "drawMaxMemory",
    "drawMaxTriangles",
    "drawMaxSize",
    "drawMaxOverdraw",
    "drawMaxWork",
    "fileFingerprintSampleSize",
    "pythonSandbox",
    "pythonSandboxZygote",
    "remoteSandbox",
    "remoteSandboxToken",
    "ignoreBundledOpenscad",
    "internalStateDir",
    "logLevel",
    "forceUpdate",
    "develIndex",
    "offline",
    "country",
    "language",
    "currency",
    "location",
    "locationAccess",
    "manufacturingOrders",
    "git.clone.timeout",
    "git.clone.retry.max",
    "git.clone.retry.patience",
    "plugin.query.timeout",
    "simulation.timeout",
    "simulation.maxFrames",
    "simulation.videoResolution",
    "useDocker",
    "useDockerPython",
    "useDockerKicad",
    "useDockerRemote",
    # 'caeFeaImplementation' and the rest: one per kind of analysis.
    *(kind.option for kind in cae_kinds.KINDS),
    "camImplementation",
    "materialClusterDistance",
    "tags",
)

# The nested sections, by the path each configuration view reads. 'git.auth'
# carries credentials for private dependencies; it travels because the daemon is
# meant to ignore its own configuration, and a caller whose configuration is the
# only one holding those credentials would otherwise fail to clone.
#
# 'telemetry' is deliberately absent, on two counts. It is a property of a
# process rather than of a package: it is initialized once at import
# (telemetry.init) long before any context exists, and nothing in context
# creation or dependency resolution reads it, so a copy of it would be inert --
# and a daemon reporting under a caller's DSN and environment would be wrong
# even if it were not. It is also the one key that cannot be read safely:
# reading a parent that has environment-bound children makes vyper merge each of
# those children into the mapping the config file gave, and raise KeyError when
# the mapping does not already carry that child. 'PC_TELEMETRY_ENV=test' over a
# config file without a 'telemetry.env' is enough, which is what CI runs under.
# The same happens when reading a 'telemetry.*' leaf that is not set, because
# the lookup descends to that parent. It is the vyper bug that the try/except in
# TelemetryConfig above is already written around.
#
# The sections below are safe for the same reason inverted: none is the parent
# of an environment-bound key. 'git.clone.timeout' and the 'git.clone.retry.*'
# pair hang off 'git', which is why 'git' is never read whole -- only
# 'git.config' and 'git.auth' are.
#
# 'look' is here although variables set its fields: they are read by hand
# rather than bound (see 'look_section'), so nothing makes vyper merge them, and
# what travels is the section as this process resolved it, variables and all.
SECTION_PATHS = (
    "git.config",
    "git.auth",
    "parameters",
    "user",
    LOOK_OPTION,
)

# The fields of the 'user' section that make up an address, in the order they
# are written: what 'UserConfig.address' reads, and what 'save_options' may set.
ADDRESS_FIELDS = ("line1", "line2", "city", "stateCode", "zipCode", "countryCode")


# Which implementation each CAE analysis is run by when nothing says otherwise.
# A package path and a file type in it, exactly as a user would write one, and
# each lives in the public PartCAD index. They are not built into 'partcad': a
# solver is a large third-party program, and which one to run is the user's
# decision (see the 'caeFeaImplementation' option below). What each is, and why
# that one, is said where the kinds of analysis are: 'partcad_utils.cae_kinds'.
DEFAULT_CAE_IMPLEMENTATIONS = {kind.name: kind.implementation for kind in cae_kinds.KINDS}

# Which shop is read where nothing says otherwise: 'partcad_utils.shops.DEFAULT_SHOP',
# whose module reads this one.
DEFAULT_SHOP = "default"

# How close two surfaces of one material are for the "Materials" callout to
# count them as one cluster, in millimetres: see 'materialClusterDistance'.
DEFAULT_MATERIAL_CLUSTER_DISTANCE = 10.0

# Which implementation produces a route when nothing says otherwise. Unlike the
# two above this one *is* built into 'partcad': a route is arithmetic on the
# object's own outline rather than somebody else's program, so PartCAD ships it
# (see 'partcad.output.BUILTIN_PACKAGES'). The option exists all the same,
# because which post-processor a shop's machine reads is that shop's answer and
# not PartCAD's.
DEFAULT_CAM_IMPLEMENTATION = "//builtin/cam:gcode"


# The least 'threadsMax' may be, wherever it comes from: the configuration file,
# PC_THREADS_MAX, '--threads-max', or a configuration a client hands the daemon.
# A lower value is raised to this, with a warning, and the same floor holds for
# what PartCAD picks when nothing says (see 'default_threads_max').
#
# Four is a floor on how much PartCAD does at once, kept for performance. What
# 'threadsMax' sizes strictly is how many sandbox processes run at the same time
# ('partcad.sandbox_lock'), and with them the constrained thread pool they are
# waited for from; a recursive render starts every object of a package at once
# and spends most of its time waiting for those processes, so it is the number
# of them that decides how long it takes. Four is the least PartCAD runs with.
#
# It is no longer what keeps a render going. It was introduced when
# 'threadsMax: 2' stopped 'pc render -r' for good: an object built from another
# one -- an alias, an enrich, an extrusion of a sketch -- held a thread of the
# constrained pool while it waited for a second one to build its source on, and
# as many of those at once as the pool had threads held them all. Raising the
# floor only made that less likely: pools of four and seven stopped the same
# way, with four and seven such objects at once. Work started on a slot of the
# pools now runs on that slot, and a slot waiting for a lock held by something
# that waits for the pool gives the slot back, so a pool of any size -- one
# thread included -- builds nested objects to the end (see
# 'partcad.sync_threads'). A lower value would no longer stop anything, and is
# raised all the same: the floor is about how much PartCAD does at once, not
# about whether it finishes.
THREADS_MAX_MINIMUM = 4

# How many bytes from each end of a file are read to tell whether it changed,
# and half of the largest file read whole for it ('fileFingerprintSampleSize',
# read by 'partcad.cache_hash.file_fingerprint').
FILE_FINGERPRINT_SAMPLE_SIZE = 64 * 1024


# The default of 'exportMaxSize'.
EXPORT_MAX_SIZE = 2 * 1024 * 1024 * 1024

# The default of 'resultMaxSize': a million points with ten steps of three
# fields, as CalculiX writes one, is some 400 MB.
RESULT_MAX_SIZE = 1024 * 1024 * 1024

# The defaults of what a process drawing a result may hold, make and write
# ('drawMaxMemory', 'drawMaxTriangles', 'drawMaxSize'): the twins of
# 'draw_bound.SETTINGS' in the wrappers, which a test holds to these. They
# agree: a drawing inside the triangle bound is drawn inside the memory bound -
# 19.96 million triangles, its model in 2.3 GB and its picture in 2.4 GB, as
# measured and written beside 'draw_bound.SETTINGS'.
DRAW_MAX_MEMORY = 4 * 1024 * 1024 * 1024
DRAW_MAX_TRIANGLES = 20_000_000
DRAW_MAX_SIZE = 1024 * 1024 * 1024
DRAW_MAX_OVERDRAW = 64
# What a video of a result may draw: frames times their triangles and pixels,
# and the surfaces coloured afresh ('draw_bound.work_of_video'), or the numbers
# planning one reads. A four-second video of an honest million-point result is
# some 300 million; this is some eight minutes of drawing.
DRAW_MAX_WORK = 2_000_000_000


def positive_int_or(value, default):
    """'value' as a whole number above nought, or 'default' if it is not one.

    Read the way '_positive_seconds' reads a duration: text from the
    environment that is a number is one, and a boolean is not, although Python
    would count it as one. A fraction is not a count of bytes either.
    """
    if value is None or isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number) or number < 1 or number != int(number):
        return default
    return int(number)


# The most any setting of a size or a count may be: past what a machine can
# hold or address, a number is no bound at all (review N6: 'PC_DRAW_MAX_MEMORY=1e30'
# reached 'setrlimit' and stopped the drawing with an OverflowError).
MOST_SETTING = 1 << 50


def setting_int(value, default, name, variable):
    """'value' of the setting 'name' ('variable' in the environment) as a whole number above nought.

    Nothing said is 'default', silently. What cannot be one - not a number, a
    fraction, nought or less - is 'default' too, and what is past
    'MOST_SETTING' is that; either is said once per process for each value,
    naming the setting, rather than taken in silence ('positive_int_or').
    """
    if value is None:
        return default
    number = positive_int_or(value, None)
    if number is None:
        pc_logging.warning_once(
            (name, repr(value)),
            "The '%s' setting (%s) is %r, which is no whole number above nought; %s is used instead"
            % (name, variable, value, _said_number(default)),
        )
        return default
    if number > MOST_SETTING:
        pc_logging.warning_once(
            (name, number),
            "The '%s' setting (%s) is %s, more than PartCAD can use; %s is used instead"
            % (name, variable, _said_number(number), _said_number(MOST_SETTING)),
        )
        return MOST_SETTING
    return number


def _said_number(number):
    """A number as a warning says it: in full where it is short, and as a power of ten where it is not."""
    return "%d" % number if number < 10**15 else "%.3g" % number


def cpu_cores() -> int:
    """How many CPU cores this machine has, as PartCAD counts them.

    'os.cpu_count()', which is what PartCAD's sizing has always counted: the
    cores the machine has, not the ones this process may run on -- it knows
    nothing of an affinity mask or a container's CPU quota. One function, so
    that the sizing, the warning below and 'pc healthcheck' cannot count two
    different ways.
    """
    return os.cpu_count() or 1


def few_cores_warning(cores: int) -> str:
    """What a machine with fewer cores than the minimum is told.

    The sizing below notes it once per process, and 'pc healthcheck' warns of
    it when asked (partcad.healthcheck.cpu_cores); one sentence, so that a
    search for the one finds the other.
    """
    return "PartCAD needs at least %d CPU cores for optimal performance, and found %d" % (THREADS_MAX_MINIMUM, cores)


def default_threads_max() -> int:
    """What 'threadsMax' comes to when nothing sets it: one per core, at least the minimum.

    A machine with fewer cores than that is told so, once per process: it gets
    the minimum regardless, the least PartCAD runs with (see
    'THREADS_MAX_MINIMUM'), and that is more processes than it has cores to run
    them.

    Told as information, not as a warning. Nothing about the command it is
    said during can change it, and as a warning it was in the output of the
    first command every new daemon served: a check that a command warns of
    nothing -- 'enrich.feature' has one -- failed on a three-core machine and
    nowhere else. 'pc healthcheck' is where it is a warning, being where the
    machine is what is asked about.
    """
    cores = cpu_cores()
    if cores < THREADS_MAX_MINIMUM:
        pc_logging.info_once(("cpu_cores", cores), few_cores_warning(cores))
    return max(THREADS_MAX_MINIMUM, cores)


def threads_max_at_least_minimum(value, origin: Optional[str] = None):
    """'value' as a 'threadsMax': a whole number no lower than the minimum, or None.

    None stays None: nothing was said, and what PartCAD picks then is
    'default_threads_max()'. A lower number is raised to the minimum, and the
    user is told, once per process for each value -- the client resolves its
    configuration more than once per command, and the daemon is handed one with
    every request. 'origin' says where the value came from, when that is known.

    A value that is not a whole number is not one PartCAD can run with, and is
    ignored with a warning rather than allowed to stop the process: this runs
    while 'partcad_utils' is imported, where a 'ValueError' is a traceback before
    any command has started.
    """
    if value is None:
        return None
    where = " (from %s)" % origin if origin else ""
    try:
        number = int(value)
    except (TypeError, ValueError):
        pc_logging.warning_once(
            ("threadsMax", repr(value)),
            "threadsMax %r%s is not a whole number, and is ignored" % (value, where),
        )
        return None
    if number < THREADS_MAX_MINIMUM:
        pc_logging.warning_once(
            ("threadsMax", number),
            "threadsMax %d%s is below the minimum of %d; using %d instead"
            % (number, where, THREADS_MAX_MINIMUM, THREADS_MAX_MINIMUM),
        )
        return THREADS_MAX_MINIMUM
    return number


# What a workspace's remote and its use of it are said by in the environment. Read by
# hand: they are the client's alone, and travel to no daemon.
_REMOTE_VARIABLES = {
    "remote": "PC_REMOTE",
    "remotecacheonly": "PC_REMOTE_CACHE_ONLY",
    "remotenocache": "PC_REMOTE_NO_CACHE",
}


class UserConfig(vyper.Vyper):
    # The sandbox before anything has been read. Both are replaced during
    # '__init__'; they exist as class attributes so that the property below
    # answers on a half-built object, which 'vyper.Vyper.__init__' can reach
    # through '__setattr__' before ours has run.
    _python_sandbox: Optional[str] = None
    _python_sandbox_declared = False
    # The same, for 'threads_max'.
    _threads_max = None

    @property
    def threads_max(self):
        """How much of the machine PartCAD may use: 'threadsMax', or None for "pick".

        A property, so that no way of setting it gets past the floor:
        '--threads-max' arrives by assignment after the configuration has been
        read, and so does any caller that sets the attribute.
        """
        return self._threads_max

    @threads_max.setter
    def threads_max(self, value):
        self._apply_threads_max(value)

    def _apply_threads_max(self, value, origin: Optional[str] = None):
        self._threads_max = threads_max_at_least_minimum(value, origin)
        # Into the settings as well as the attribute, so that the two cannot
        # disagree about what stands. What travels to the daemon is read off the
        # attribute ('to_dict'), which is the half that matters: '--threads-max'
        # used to set the attribute alone, and so never reached a daemon at all.
        if self._threads_max is not None:
            self.set("threadsMax", self._threads_max)

    @staticmethod
    def _threads_max_origin(settings, workspace=None) -> str:
        """Where the 'threadsMax' being read came from, in the order vyper ranks them."""
        if settings and settings.get("threadsMax") is not None:
            return "the caller's configuration"
        if os.environ.get("PC_THREADS_MAX"):
            return "PC_THREADS_MAX"
        if workspace is not None and workspace.checkout.values.get("threadsMax") is not None:
            return workspace.checkout.path
        return UserConfig.get_config_path()

    @property
    def python_sandbox(self) -> str:
        """Which sandbox to build Python environments in.

        A property so that setting it counts as a decision. '--python-sandbox'
        arrives this way -- the CLI assigns the attribute after the
        configuration has been read -- and a decision, however it arrives, is
        obeyed rather than second-guessed by the container-runtime check in
        'Context.get_python_runtime'.
        """
        return cast(str, self._python_sandbox)

    @python_sandbox.setter
    def python_sandbox(self, value):
        self._python_sandbox = value
        self._python_sandbox_declared = True

    @property
    def python_sandbox_declared(self) -> bool:
        """Whether the sandbox above was asked for rather than picked."""
        return self._python_sandbox_declared

    def apply(self, attribute: str, value) -> None:
        """Set an option the way a command line does: for this process and for the daemon it asks.

        See 'ATTRIBUTE_OPTIONS'. A state directory is made absolute here, where
        the working directory it is relative to is still the one it was typed in.
        """
        if attribute == "internal_state_dir" and value is not None:
            value = absolute_state_dir(value)
        self._said[("apply", attribute)] = value
        setattr(self, attribute, value)
        option = ATTRIBUTE_OPTIONS.get(attribute)
        if option is not None:
            self.set(option, value)

    def apply_telemetry(self, key: str, value) -> None:
        """Set one telemetry option the way a command line flag does, and remember it.

        Remembered for :meth:`telemetry_launch_environment`: a daemon is its own
        process, set up its telemetry when it started, and has no flags for it --
        the environment is how a client starting one hands its flags on. What the
        configuration file or the environment says needs no handing on: a local
        daemon reads the same file, and inherits the same environment.
        """
        self._said[("apply_telemetry", key)] = value
        self.set("telemetry." + key, value)
        if not hasattr(self, "telemetry_flags"):
            self.telemetry_flags = {}
        self.telemetry_flags[key] = value

    def override_parameter(self, object_id: str, key: str, value) -> None:
        """Set one parameter of an object the way '--extra-param' does, beside whatever else is overridden of it."""
        self._said[("override_parameter", object_id, key)] = value
        self.parameter_config[object_id] = {**(self.parameter_config[object_id] or {}), key: value}

    def follow_workspace(self, root: str) -> None:
        """Take the settings of the workspace at ``root`` as well, over the user's file (see 'workspace_config').

        Those of the workspace a process acts on, and of no other: what an earlier one
        said is let go of. Whatever a command line said ('apply', 'apply_telemetry',
        'override_parameter') is said again over them. Asked as often as anybody likes,
        since nothing is resolved again while neither the workspace nor its files changed.
        What is not to be used is passed over, with a warning that names it.
        """
        from . import workspace_config

        def warn(message):
            pc_logging.warning_once(("workspace-config", root, message), message)

        files = workspace_config.files(root, self.internal_state_dir, self.get_config_path(), warn)
        had = self._workspace
        if had is not None and had.seen == files.seen:
            return
        if not files.says and (had is None or not had.says):
            # Nothing they say and nothing to take back, which is nearly every workspace.
            self._workspace = files
            return
        fresh = UserConfig(workspace=files)
        for (how, *what), value in self._said.items():
            getattr(fresh, how)(*what, value)
        # In one step, for whoever reads this on another thread. The views of its
        # sections were made over 'fresh', which from here on is this very object.
        self.__dict__ = fresh.__dict__

    def workspace_settings(self):
        """What the workspace this follows says ('workspace_config.Files'), or None where it follows none."""
        return self._workspace

    def outranks_files(self, option: str) -> bool:
        """Whether the environment or the command line says ``option``, whatever a file says of it."""
        name = option.lower()
        variable = _REMOTE_VARIABLES.get(name) or self._env.get(name)
        if isinstance(variable, str) and os.environ.get(variable):
            return True
        attributes = [attribute for attribute, of in ATTRIBUTE_OPTIONS.items() if of.lower() == name]
        attributes.append(re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", option).replace(".", "_").lower())
        return any(("apply", attribute) in self._said for attribute in attributes)

    def whose(self, option: str) -> Optional[str]:
        """Which file has the last word on ``option``: 'checkout', 'repository' or 'user', or None where none says it."""
        files = self._workspace
        said = [("checkout", files.checkout.values), ("repository", files.repository.values)] if files else []
        for name, values in (*said, ("user", self._users_file)):
            if any(str(key).lower() == option.lower() for key in values):
                return name
        return None

    def where_a_remote_is_from(self, name: str) -> Optional[str]:
        """Which file says the address of the remote ``name``: 'user' where any of this user's own does.

        'repository' where nothing but the repository's file has PartCAD go there, which
        is what a token this user said of a *name* is not for.
        """
        from .workspace_config import REMOTES, address_in, same_address

        used = address_in({REMOTES: self.remotes}, name)
        if used is None:
            return None
        return "user" if any(same_address(own, used) for own in self.own_addresses_of_a_remote(name)) else "repository"

    def own_addresses_of_a_remote(self, name: str) -> list:
        """Where this user's own files say the remote ``name`` is, whatever the repository's says."""
        from .workspace_config import address_in

        files = self._workspace
        said = (self._users_file, files.checkout.values if files is not None else {})
        return [address for address in (address_in(values, name) for values in said) if address is not None]

    def cache_of_the_remote(self) -> tuple:
        """What the remote this workspace uses says of its cache, that remote's name, and whether it is read here.

        Of a client that followed a workspace alone. It is what is said of the remote
        ('remotes.<name>.cache'), which 'pc remote use' writes as the server says it.
        'cacheBucket' in the environment or on the command line is a bucket somebody
        named for this very command.
        """
        if self._workspace is None:
            return None, None, False
        name = self.remote if self.is_remote_named() else None
        if name in (None, "local"):
            # 'pc --remote local' is this machine doing the work once, of the same workspace.
            name = str(self.get("remote") or "").strip()
        entry = self.remotes.get(name) if isinstance(self.remotes, dict) else None
        said = entry.get("cache") if isinstance(entry, dict) else None
        if not said or name == "local":
            return None, None, False
        return said, name, not self.remote_no_cache and not self.outranks_files("cacheBucket")

    def _of_the_remote(self, option: str) -> bool:
        """How the workspace uses its remote: read as 'remote' is, beside which it is said."""
        said = os.environ.get(_REMOTE_VARIABLES[option.lower()], "").strip()
        return to_bool(said) if said else to_bool(self.get(option))

    def is_remote_named(self) -> bool:
        """Whether this very process was told which remote to run against, rather than a file saying so."""
        return ("apply", "remote") in self._said or bool(os.environ.get("PC_REMOTE", "").strip())

    def telemetry_launch_environment(self) -> dict:
        """The `PC_TELEMETRY_*` variables a daemon started for this process has to be given."""
        flags = getattr(self, "telemetry_flags", {})
        return {TELEMETRY_KEYS[key]: str(value) for key, value in flags.items() if key in TELEMETRY_KEYS}

    def get_bool(self, key):
        """Read a boolean option, believing "0", "no" and "off".

        vyper's own implementation treats every string but "false" as true,
        because it never converts a value -- it hands back what it was given and
        falls through to ``bool()``. That is a fine default for a library that
        does not know where its values came from, but PartCAD does: every one of
        these keys is bound to a ``PC_*`` environment variable, and an
        environment variable can only carry a string. Under vyper's reading,
        ``PC_FORCE_UPDATE=0`` turned the flag *on*.

        The conversion is therefore PartCAD's to make, and making it here makes
        it once: every boolean option, including the ones ``TelemetryConfig``
        reads through this same object, gets the same answer. It is also the
        answer ``pc`` already gave, since click converts the same variable with
        its own BOOL type -- so ``pc`` and the daemon it launches stop
        disagreeing about what the environment said.
        """
        return to_bool(self.get(key))

    @staticmethod
    def get_config_dir():
        home = os.environ["HOME"] if "HOME" in os.environ else os.path.expanduser("~")
        return os.path.join(home, ".partcad")

    @staticmethod
    def get_config_path():
        """The configuration file itself: the first of the layers '__init__' resolves.

        Next to the directory above rather than derived from it at each call
        site, for the reason 'get_generated_id_path' below gives: a path spelled
        twice is a path that can be read from one place and written to another.
        A report of what the configuration resolved to has to name this file,
        and naming a different one would make the report a lie exactly when
        somebody is using it to find out why an option did not take.
        """
        return os.path.join(UserConfig.get_config_dir(), "config.yaml")

    @staticmethod
    def get_generated_id_path():
        """Where the telemetry id lives: one identifier per user, generated once.

        Next to the configuration file, not in `internalStateDir`. That
        directory holds caches, sandboxes and clones, and can be pointed
        somewhere else per installation or per run -- the snap package points it
        at the snap's own per-user directory -- and an identity that moved with
        it would make one user look like several.

        Defined in one place because it used to be defined in two: the id was
        written here and read back from `internalStateDir` by `pc system
        telemetry info` and `pc system telemetry clear`, which agreed only for as
        long as nothing set PC_INTERNAL_STATE_DIR.
        """
        return os.path.join(UserConfig.get_config_dir(), ".generated_id")

    def to_dict(self) -> dict:
        """This configuration as plain data, ready to hand to another process.

        A PartCAD client resolves its own configuration -- a config file, the
        ``PC_*`` environment, and the command line on top of each other -- and
        then asks the daemon to do the work. The daemon has a configuration of
        its own, resolved from its own environment when it was launched and warm
        ever since, which is not the one the command was invoked with. Sending
        this alongside the request is what lets the daemon build the context
        from the caller's configuration instead of its own.

        Only the resolved options are copied, keyed by their configuration-file
        names, plus the nested sections. A value that resolved to nothing is
        left out rather than sent as null, so that reconstructing it falls back
        to the same default rather than overriding the option with an empty one.
        """
        from . import cache_place

        data = {}
        for key in OPTION_KEYS:
            value = self.get(key)
            if value is not None:
                data[key] = value
        # Of a workspace that uses a remote with a cache, that cache: which remote it is
        # is the client's to know, and the daemon is told of a bucket.
        data.update(cache_place.handed_over(self))
        for path in SECTION_PATHS:
            value = self.get(path)
            if value:
                data[path] = value
        # 'threadsMax' as it stands rather than as the layers last spelled it:
        # raised to the minimum, a value that is not a number dropped, and
        # whatever the command line assigned. Sent that way, the daemon has
        # nothing to raise and nothing to warn about -- the user has been told
        # once already, by the process that read the setting.
        data.pop("threadsMax", None)
        if self._threads_max is not None:
            data["threadsMax"] = self._threads_max
        # Whether the sandbox was somebody's decision, which the value cannot
        # say: every process resolves one, so the receiving end would read the
        # startup default as a statement. See '__init__'.
        data["pythonSandboxDeclared"] = self._python_sandbox_declared
        return data

    def address(self) -> dict:
        """The user's address, as the 'user' section says it: its street, city, state, ZIP code and country.

        The section's own fields, falling back on its 'shippingAddress', which
        is where an address that is only for deliveries is kept. Personally
        identifiable: never handed to a plugin (see 'user_info').
        """
        section = self.pii_config.to_dict() if hasattr(self, "pii_config") else {}
        shipping = section.get("shippingAddress") or {}
        return {
            field: section.get(field) or shipping.get(field)
            for field in ADDRESS_FIELDS
            if section.get(field) or shipping.get(field)
        }

    def user_info(self) -> dict:
        """What a plugin is told about the user: the country, state and city, the language and the currency.

        A sanitised subset, and deliberately coarse: enough for a store to know
        which country's range and prices to answer with and which of its shops
        might be near, and nothing that identifies the user - no name, no
        street, no ZIP code, no location. A plugin that needs to know which of
        its shops is nearest asks PartCAD, which knows the location and answers
        with a shop rather than with where the user is (see 'partcad.locality').
        """
        address = self.address()
        info = {
            "country": self.country,
            "state": address.get("stateCode"),
            "city": address.get("city"),
            "language": self.language,
            "currency": self.currency,
        }
        return {key: value for key, value in info.items() if value}

    def complete_parameters(self) -> None:
        """Say that the parameter overrides here are all a context has, this process's own among them.

        A context's overrides are otherwise laid over the process's, one parameter
        at a time ('partcad.config.parameter_overrides'). A daemon behind a server
        works out which apply itself ('partcad_utils.server_policy').
        """
        self._parameters_complete = True

    def has_complete_parameters(self) -> bool:
        return self._parameters_complete

    @classmethod
    def from_dict(cls, data: dict) -> "UserConfig":
        """Rebuild a configuration from what :meth:`to_dict` produced."""
        return cls(settings=data)

    def __init__(self, settings: Optional[dict] = None, workspace=None):
        """Resolve the configuration: the file, a workspace's two over it, the `PC_*` environment, `settings`.

        Each option below is read once and kept as an attribute, so that a
        caller asks the object rather than the layers underneath it. `settings`
        is what `from_dict` passes when a daemon is rebuilding a *caller's*
        configuration rather than resolving its own. ``workspace`` is what
        'follow_workspace' passes ('workspace_config.Files').
        """
        super().__init__()
        self.set_config_type("yaml")
        self._workspace = workspace
        # What a command line said, to be said again where the files are read again.
        self._said: Dict[tuple, Any] = {}

        cfg_dir = UserConfig.get_config_dir()
        os.makedirs(cfg_dir, exist_ok=True)
        config_path = UserConfig.get_config_path()
        if os.path.exists(config_path):
            try:
                self.read_config(io.StringIO(read_config_text(config_path)))
            except Exception as e:
                pc_logging.error("ERROR: Failed to parse %s: %s" % (config_path, str(e)))

        # What the user's own file says, by itself ('whose', 'where_a_remote_is_from').
        self._users_file = dict(self._config)
        if workspace is not None and workspace.says:
            from .workspace_config import laid_over

            self._config = laid_over(self._config, workspace.repository.values, of_the_repository=True)
            self._config = laid_over(self._config, workspace.checkout.values)

        # A configuration handed over by another process, applied before
        # anything below reads a value back. These land as vyper overrides,
        # which outrank the file just read and the environment bound further
        # down, so every option resolves to what the caller resolved it to and
        # this process's own environment is ignored -- which is the point when
        # the caller is a CLI and this process is the daemon serving it.
        if settings:
            for key, value in settings.items():
                self.set(key, value)

        # If the filesystem cache is enabled, then (by default):
        # - objects of 1 byte bytes are cached both in memory and on the filesystem (to cache test results)
        # - objects from 2 bytes to 100 bytes are cached in memory only (avoid filesystem polution and overhead),
        # - objects from 100 bytes to 1MB are cached both in the filesystem and in memory (where most cache hits are expected),
        # - objects from 1MB bytes to 50MB are cached in the filesystem only (optimize RAM usage).
        # - objects from 50MB to 100MB are cached in memory only (avoid quick filesystem quota depletion).
        # - object above 100MB are not cached and recomputed on each access (avoid RAM depletion).
        # If the filesystem cache is disabled then (by default):
        # - objects from 1 to 100MB are cached in memory only.
        # - object above 100MB are not cached and recomputed on each access.
        #
        # The cache is a hierarchy of tiers, and each one has its own switch and
        # its own size window, because what is worth keeping in RAM is not what
        # is worth a file, and neither is what is worth a network round trip:
        #
        #   cacheMem     this process's memory. Nearest, and lost on exit.
        #   cacheFiles   a directory under the internal state directory. Local.
        #   cacheRemote  a memcached server shared by a team or a CI fleet.
        #   cacheBucket  an object store, which outlives all of the above:
        #                Amazon's (which needs the 'aws' extra), Google's or
        #                Azure's. 'cacheS3' is the older way to say the first.
        #
        # A read walks them in that order and stops at the first hit; a write
        # offers the entry to every tier whose window accepts it. The two remote
        # tiers are off by default: they need an address that only a deployment
        # can supply.
        self.set_default("cacheMem", True)
        self.set_default("cacheMemoryMaxEntrySize", 100 * 1024 * 1024)
        self.set_default("cacheMemoryDoubleCacheMaxEntrySize", 1 * 1024 * 1024)
        self.set_default("cacheFiles", True)
        # 50MB rather than 10MB: an assembly's tree is one entry, each distinct
        # payload in it once (see cache_shape._TREE_MAGIC), and the LEGO F1's
        # distinct geometry alone is 10.9MB - over 10MB it was put together
        # again from its sub-assemblies on every run.
        self.set_default("cacheFilesMaxEntrySize", 50 * 1024 * 1024)
        self.set_default("cacheFilesMinEntrySize", 100)
        # What one 'pc cae export' or 'pc qual sim export' may hand out, in
        # bytes: the daemon reads the files into its memory to send them.
        self.set_default("exportMaxSize", EXPORT_MAX_SIZE)
        self.set_default("resultMaxSize", RESULT_MAX_SIZE)
        self.set_default("drawMaxMemory", DRAW_MAX_MEMORY)
        self.set_default("drawMaxTriangles", DRAW_MAX_TRIANGLES)
        self.set_default("drawMaxSize", DRAW_MAX_SIZE)
        self.set_default("drawMaxOverdraw", DRAW_MAX_OVERDRAW)
        self.set_default("drawMaxWork", DRAW_MAX_WORK)
        # How long a shape has to have taken to build before a tier keeps it,
        # in seconds (see 'Shape.get_wrapped', 'CacheBackend.min_build_seconds').
        # Below it, reading the entry back costs about what building it again
        # does - a file read is milliseconds, a memcached or S3 round trip tens
        # of them - so the entry is kept in this process's memory instead, and
        # a shared tier is spared an entry nobody gains by fetching.
        self.set_default("cacheFilesMinBuildTime", 0.01)
        self.set_default("cacheRemote", False)
        self.set_default("cacheRemoteServer", "")
        self.set_default("cacheRemoteNamespace", "partcad")
        self.set_default("cacheRemoteExpiration", 7 * 24 * 60 * 60)
        # memcached's own default item size limit. Sending more only earns a
        # rejection, so a server raised above it has to say so here.
        self.set_default("cacheRemoteMaxEntrySize", 1024 * 1024)
        self.set_default("cacheRemoteMinEntrySize", 100)
        self.set_default("cacheRemoteMinBuildTime", 0.05)
        self.set_default("cacheS3", False)
        self.set_default("cacheS3Bucket", "")
        self.set_default("cacheS3Prefix", "partcad/")
        self.set_default("cacheS3Region", "")
        self.set_default("cacheS3EndpointUrl", "")
        # S3 takes far larger objects than this, but an entry that big is
        # slower to fetch than to rebuild, which is not a cache hit worth having.
        self.set_default("cacheS3MaxEntrySize", 100 * 1024 * 1024)
        self.set_default("cacheS3MinEntrySize", 100)
        self.set_default("cacheS3MinBuildTime", 0.05)
        # The same, for whichever store 'cacheBucket' names.
        self.set_default("cacheBucketWrite", True)
        self.set_default("cacheBucketMaxEntrySize", 100 * 1024 * 1024)
        self.set_default("cacheBucketMinEntrySize", 100)
        self.set_default("cacheBucketMinBuildTime", 0.05)
        self.set_default("cacheDependenciesIgnore", False)
        self.set_default("cacheBypass", False)
        self.set_default("fileFingerprintSampleSize", FILE_FINGERPRINT_SAMPLE_SIZE)

        # Whether the *user* said which sandbox to use, as opposed to PartCAD
        # picking one below. Captured before the default is set, because
        # 'is_set()' cannot tell a default from a decision afterwards -- and the
        # difference matters: an unstated preference is upgraded to the 'docker'
        # sandbox where a container runtime answers (see
        # 'Context.get_python_runtime'), and a stated one is obeyed.
        #
        # The environment is checked directly rather than waited for: the
        # binding below happens after this point, and '--python-sandbox' arrives
        # later still, through the property this sets up.
        # A configuration handed over by another process says so itself. It
        # cannot be worked out from the value: 'to_dict' copies the startup
        # default along with everything else, and applying that copy is a vyper
        # override, which 'is_set' cannot tell from a decision. So every daemon
        # saw a declared 'conda' or 'venv', obeyed it, and never upgraded to the
        # 'docker' sandbox that the same command run in-process would choose.
        if settings is not None and "pythonSandboxDeclared" in settings:
            self._python_sandbox_declared = bool(settings["pythonSandboxDeclared"])
        else:
            self._python_sandbox_declared = bool(self.is_set("pythonSandbox")) or bool(
                os.environ.get("PC_PYTHON_SANDBOX")
            )

        # conda first, because it is the only sandbox that can provision an
        # *interpreter*: a package asking for a Python the host does not have
        # gets it. Failing that, a virtual environment of PartCAD's own, which
        # is still a sandbox -- it installs where it runs, and nothing it
        # installs reaches the interpreter the user works with.
        #
        # Not 'none'. That one has no environment at all: it renders with the
        # host's interpreter and installs the CAD stack into it, which is a
        # surprising thing to do to somebody's Python and impossible on a host
        # whose Python is not writable. It stays available for a host that wants
        # exactly that, and is chosen rather than fallen back to.
        #
        # `pc_conda.find_executable()` rather than `shutil.which("conda")`: it is
        # the same question the sandbox itself asks later
        # (`CondaPythonRuntime.find_conda_executable`), and asking it differently
        # here is how the two came to disagree. It answers for a host `mamba`
        # with no `conda` beside it -- which the sandbox has always preferred and
        # this default used to miss -- and for the conda a standalone bundle
        # carries. That last one is why the bundle is not left to the `venv`
        # fallback: a venv is built *from* an interpreter, and the machine a
        # bundle exists for is the machine with no Python to build one from.
        if pc_conda.find_executable() is not None or importlib.util.find_spec("conda") is not None:
            self.set_default("pythonSandbox", "conda")
        else:
            self.set_default("pythonSandbox", "venv")

        # Unlike Python, whose sandbox has to be provisioned because PartCAD's
        # own interpreter is the wrong one to render in, a host Node.js is
        # simply used when there is one: it costs nothing, and the dependency
        # tree - which is what actually has to be isolated - is provisioned
        # either way. conda is the fallback, so a host without Node.js still
        # works if conda can supply one.
        if shutil.which("node") is not None:
            self.set_default("javascriptSandbox", "none")
        elif pc_conda.find_executable() is not None or importlib.util.find_spec("conda") is not None:
            self.set_default("javascriptSandbox", "conda")
        else:
            self.set_default("javascriptSandbox", "none")

        self.set_default("internalStateDir", UserConfig.get_config_dir())
        self.set_default("forceUpdate", False)
        # PartCAD running from its sources (an editable install: 'pip install
        # -e', 'poetry install') is PartCAD being developed, so it gets the
        # index being developed. See 'develIndex' below.
        self.set_default("develIndex", is_editable_install(pc_logging))

        # option: git.clone.timeout
        # description: how long a single git network operation (clone, fetch,
        #              pull) may take before it is aborted, in seconds. Without
        #              a bound, an unreachable or stalled remote hangs partcad
        #              indefinitely; the clone retry logic does not help because
        #              a hang never raises GitCommandError.
        # values: <int>
        # default: 180
        self.set_default("git.clone.timeout", 180)

        # option: git.clone.retry.max
        # description: how many more times a clone or refresh of a git
        #              dependency is attempted after a transient network
        #              failure -- the timeout above, a refused or reset
        #              connection, a 5xx (see 'git_error_patterns' in
        #              partcad.project_factory_git). An answer about the
        #              repository itself, such as a 404, a missing ref or a
        #              refused credential, is reported at once whatever this
        #              says. There was no default, and an unset key reads as 0,
        #              so a single dropped connection to GitHub failed the whole
        #              command even though the retry loop had recognized it as
        #              transient.
        #
        #              Two, because each attempt can take up to the timeout
        #              above: a remote that has really gone away now costs three
        #              of those rather than one before the error is reported.
        # values: <int>
        # default: 2
        self.set_default("git.clone.retry.max", 2)

        # option: git.clone.retry.patience
        # description: how long to wait before each of those retries, in seconds
        # values: <float>
        # default: 5.0
        self.set_default("git.clone.retry.patience", 5.0)

        # option: plugin.query.timeout
        # description: how long one query to a package's plugin script may take
        #              before PartCAD gives up on it, in seconds. A plugin
        #              script is third-party code that PartCAD waits for; a
        #              repository plugin that enumerates a category by fetching
        #              every part in it over the network can run for hours, and
        #              without a bound "pc list -r" simply stops producing
        #              output and never returns. Three minutes, the same as
        #              "git.clone.timeout" above and for the same reason: it is
        #              what a whole network operation is allowed, and one
        #              key/value query is far less than that.
        # values: <int>
        # default: 180
        self.set_default("plugin.query.timeout", 180)

        self.set_default("useDocker", True)
        self.set_default("useDockerPython", False)
        self.set_default("useDockerKicad", True)
        self.set_default("useDockerRemote", False)
        self.set_default("tags", "")

        self.set_env_prefix("pc")

        # option: threadsMax
        # description: how much of the machine PartCAD may use. Sizes the thread
        #              pools (not a strict limit) and, strictly, how many sandbox
        #              interpreters run at once (partcad.sandbox_lock). A daemon
        #              sizes the latter for each request from the configuration
        #              the request carries, so PC_THREADS_MAX and '--threads-max'
        #              take effect on a daemon that was started without them.
        # values: >=4 (THREADS_MAX_MINIMUM); a lower value is raised to 4 with a
        #         warning, whether it comes from this file, PC_THREADS_MAX,
        #         '--threads-max' or a client's configuration
        # default: max(7, <cpu threads count - 1>) threads,
        #          max(4, <cpu threads count>) sandbox processes
        self.bind_env("threadsMax", "PC_THREADS_MAX")
        if self.is_set("threadsMax"):
            self._apply_threads_max(self.get("threadsMax"), self._threads_max_origin(settings, workspace))
        else:
            self._threads_max = None

        # option: cacheFiles
        # description: enable caching of intermediate results to the filesystem
        # values: [True | False]
        # default: True
        self.bind_env("cacheFiles", "PC_CACHE_FILES")
        self.cache = self.get_bool("cacheFiles")

        # option: cacheFilesMaxEntrySize
        # description: the maximum size of a single file cache entry in bytes,
        #              as it is stored: an answer whose files are larger is
        #              packed to see whether it fits, and one whose files are
        #              more than eight times it is not cached and not packed
        #              (no real model or result packs that small)
        # values: >0
        # default: 50*1024*1024 (50MB)
        self.bind_env("cacheFilesMaxEntrySize", "PC_CACHE_FILES_MAX_ENTRY_SIZE")
        self.cache_max_entry_size = self.get_int("cacheFilesMaxEntrySize")

        # option: exportMaxSize
        # description: the most one request hands out, in bytes, all its files
        #              together: an export ('pc cae export', 'pc qual sim
        #              export', 'pc design export'), a render ('pc cae render',
        #              'pc qual sim render', a picture the IDE shows) and the
        #              pictures and video of 'pc qual test --simulation'. The
        #              daemon reads them into its memory to send them, so a
        #              request over it is refused, with its size, before any of
        #              it is read.
        # values: >0
        # default: 2*1024*1024*1024 (2GB)
        self.bind_env("exportMaxSize", "PC_EXPORT_MAX_SIZE")
        self.export_max_size = setting_int(
            self.get("exportMaxSize"), EXPORT_MAX_SIZE, "exportMaxSize", "PC_EXPORT_MAX_SIZE"
        )

        # option: resultMaxSize
        # description: the largest an analysis's result ('result.glb' in its
        #              record) may be, in bytes. A solver's run whose result is
        #              larger is not lost: its record is kept with what else it
        #              kept and its findings, and the result is said once with
        #              its size and this limit; it is not read or drawn.
        # values: >0
        # default: 1024*1024*1024 (1GB)
        self.bind_env("resultMaxSize", "PC_RESULT_MAX_SIZE")
        self.result_max_size = setting_int(
            self.get("resultMaxSize"), RESULT_MAX_SIZE, "resultMaxSize", "PC_RESULT_MAX_SIZE"
        )

        # option: drawMaxMemory
        # description: the most a process drawing an analysis's result may hold,
        #              in bytes, over what it held as it started (the
        #              interpreter and NumPy) - the process that reads it, colours it, cuts it
        #              and writes its picture, model or VTU, which is never the
        #              daemon. Past it, the drawing stops and says so in one
        #              sentence naming this setting.
        # values: >0
        # default: 4*1024*1024*1024 (4GB)
        self.bind_env("drawMaxMemory", "PC_DRAW_MAX_MEMORY")
        self.draw_max_memory = setting_int(
            self.get("drawMaxMemory"), DRAW_MAX_MEMORY, "drawMaxMemory", "PC_DRAW_MAX_MEMORY"
        )

        # option: drawMaxTriangles
        # description: the most triangles a drawing of an analysis's result may
        #              make, its triangles cut at the colour scale's stops.
        # values: >0
        # default: 20000000
        self.bind_env("drawMaxTriangles", "PC_DRAW_MAX_TRIANGLES")
        self.draw_max_triangles = setting_int(
            self.get("drawMaxTriangles"), DRAW_MAX_TRIANGLES, "drawMaxTriangles", "PC_DRAW_MAX_TRIANGLES"
        )

        # option: drawMaxSize
        # description: the most bytes a drawing of an analysis's result may
        #              write: the coloured model, the VTU.
        # values: >0
        # default: 1024*1024*1024 (1GB)
        self.bind_env("drawMaxSize", "PC_DRAW_MAX_SIZE")
        self.draw_max_size = setting_int(self.get("drawMaxSize"), DRAW_MAX_SIZE, "drawMaxSize", "PC_DRAW_MAX_SIZE")

        # option: drawMaxOverdraw
        # description: the most layers of triangles a picture of an analysis's
        #              result may draw over its pixels on average: the
        #              samples drawn, counted as they are drawn, against this
        #              many times the picture's pixels. A surface is two or three deep wherever it is
        #              looked at; a result whose triangles pile up over the
        #              picture is refused in one sentence rather than drawn for
        #              minutes.
        # values: >0
        # default: 64
        self.bind_env("drawMaxOverdraw", "PC_DRAW_MAX_OVERDRAW")
        self.draw_max_overdraw = setting_int(
            self.get("drawMaxOverdraw"), DRAW_MAX_OVERDRAW, "drawMaxOverdraw", "PC_DRAW_MAX_OVERDRAW"
        )

        # option: drawMaxWork
        # description: the most a video of an analysis's result may draw - its
        #              frames times their triangles and pixels, and every surface
        #              coloured afresh - or planning one may read: said before
        #              any frame is drawn, naming --fps, --duration and --size.
        # values: >0
        # default: 2000000000
        self.bind_env("drawMaxWork", "PC_DRAW_MAX_WORK")
        self.draw_max_work = setting_int(self.get("drawMaxWork"), DRAW_MAX_WORK, "drawMaxWork", "PC_DRAW_MAX_WORK")

        # option: cacheFilesMinEntrySize
        # description: the minimum size of a single file cache entry (except test results) in bytes
        # values: >=0
        # default: 100
        self.bind_env("cacheFilesMinEntrySize", "PC_CACHE_FILES_MIN_ENTRY_SIZE")
        self.cache_min_entry_size = self.get_int("cacheFilesMinEntrySize")

        # option: cacheFilesMinBuildTime
        # description: how long a shape has to have taken to build, in seconds,
        #              for the file cache to keep it. A shape built faster is
        #              kept in memory instead: reading the file back would cost
        #              about what building it again does.
        # values: >=0, 0 means every shape
        # default: 0.01 (10ms)
        self.bind_env("cacheFilesMinBuildTime", "PC_CACHE_FILES_MIN_BUILD_TIME")
        self.cache_files_min_build_time = _seconds_or(self.get("cacheFilesMinBuildTime"), 0.01)

        # option: cacheMemoryMaxEntrySize
        # description: the maximum size of a single memory cache entry in bytes
        # values: >=0, 0 means no limit
        # default: 100*1024*1024 (100MB)
        self.bind_env("cacheMemoryMaxEntrySize", "PC_CACHE_MEMORY_MAX_ENTRY_SIZE")
        self.cache_memory_max_entry_size = self.get_int("cacheMemoryMaxEntrySize")

        # option: cacheMemoryDoubleCacheMaxEntrySize
        # description: the maximum size of a single memory cache entry in bytes
        # values: >=0, 0 means no limit
        # default: 1*1024*1024 (1MB)
        self.bind_env("cacheMemoryDoubleCacheMaxEntrySize", "PC_CACHE_MEMORY_DOUBLE_CACHE_MAX_ENTRY_SIZE")
        self.cache_memory_double_cache_max_entry_size = self.get_int("cacheMemoryDoubleCacheMaxEntrySize")

        # option: cacheMem
        # description: enable caching of intermediate results in this process's memory
        # values: [True | False]
        # default: True
        self.bind_env("cacheMem", "PC_CACHE_MEM")
        self.cache_memory = self.get_bool("cacheMem")

        # option: cacheRemote
        # description: enable the shared remote cache, reached over the memcached
        #              protocol.
        # values: [True | False]
        # default: False
        self.bind_env("cacheRemote", "PC_CACHE_REMOTE")
        self.cache_remote = self.get_bool("cacheRemote")

        # option: cacheRemoteServer
        # description: the memcached server backing the remote cache, "host" or "host:port"
        # values: <string>
        # default: "" (port 11211 when the port is left out)
        self.bind_env("cacheRemoteServer", "PC_CACHE_REMOTE_SERVER")
        self.cache_remote_server = self.get_string("cacheRemoteServer")

        # option: cacheRemoteNamespace
        # description: prefix for every key this installation stores, so that
        #              several projects can share one memcached server
        # values: <string>
        # default: partcad
        self.bind_env("cacheRemoteNamespace", "PC_CACHE_REMOTE_NAMESPACE")
        self.cache_remote_namespace = self.get_string("cacheRemoteNamespace")

        # option: cacheRemoteExpiration
        # description: how long a remote cache entry lives, in seconds
        # values: >=0, 0 means no expiration
        # default: 604800 (7 days)
        self.bind_env("cacheRemoteExpiration", "PC_CACHE_REMOTE_EXPIRATION")
        self.cache_remote_expiration = self.get_int("cacheRemoteExpiration")

        # option: cacheRemoteMaxEntrySize
        # description: the maximum size of a single remote cache entry in bytes
        # values: >=0, 0 means no limit
        # default: 1*1024*1024 (1MB, memcached's own default)
        self.bind_env("cacheRemoteMaxEntrySize", "PC_CACHE_REMOTE_MAX_ENTRY_SIZE")
        self.cache_remote_max_entry_size = self.get_int("cacheRemoteMaxEntrySize")

        # option: cacheRemoteMinEntrySize
        # description: the minimum size of a single remote cache entry (except test results) in bytes
        # values: >=0
        # default: 100
        self.bind_env("cacheRemoteMinEntrySize", "PC_CACHE_REMOTE_MIN_ENTRY_SIZE")
        self.cache_remote_min_entry_size = self.get_int("cacheRemoteMinEntrySize")

        # option: cacheRemoteMinBuildTime
        # description: how long a shape has to have taken to build, in seconds,
        #              for the remote (memcached) cache to keep it. A round trip
        #              to the server costs about what building one faster does.
        # values: >=0, 0 means every shape
        # default: 0.05 (50ms)
        self.bind_env("cacheRemoteMinBuildTime", "PC_CACHE_REMOTE_MIN_BUILD_TIME")
        self.cache_remote_min_build_time = _seconds_or(self.get("cacheRemoteMinBuildTime"), 0.05)

        # option: cacheS3
        # description: enable the object store cache. Requires the 'aws' extra:
        #              pip install 'partcad[aws]'
        # values: [True | False]
        # default: False
        self.bind_env("cacheS3", "PC_CACHE_S3")
        self.cache_s3 = self.get_bool("cacheS3")

        # option: cacheS3Bucket
        # description: the bucket holding the object store cache
        # values: <string>
        # default: ""
        self.bind_env("cacheS3Bucket", "PC_CACHE_S3_BUCKET")
        self.cache_s3_bucket = self.get_string("cacheS3Bucket")

        # option: cacheS3Prefix
        # description: the key prefix within the bucket, so that one bucket can
        #              hold more than this cache
        # values: <string>
        # default: partcad/
        self.bind_env("cacheS3Prefix", "PC_CACHE_S3_PREFIX")
        self.cache_s3_prefix = self.get_string("cacheS3Prefix")

        # option: cacheS3Region
        # description: the AWS region of the bucket
        # values: <string>
        # default: "" (leave it to the standard AWS resolution chain)
        self.bind_env("cacheS3Region", "PC_CACHE_S3_REGION")
        self.cache_s3_region = self.get_string("cacheS3Region")

        # option: cacheS3EndpointUrl
        # description: an S3 endpoint other than AWS's own - a MinIO or Ceph
        #              deployment, or a test server
        # values: <string>
        # default: "" (AWS)
        self.bind_env("cacheS3EndpointUrl", "PC_CACHE_S3_ENDPOINT_URL")
        self.cache_s3_endpoint_url = self.get_string("cacheS3EndpointUrl")

        # option: cacheS3MaxEntrySize
        # description: the maximum size of a single object store cache entry in bytes
        # values: >=0, 0 means no limit
        # default: 100*1024*1024 (100MB)
        self.bind_env("cacheS3MaxEntrySize", "PC_CACHE_S3_MAX_ENTRY_SIZE")
        self.cache_s3_max_entry_size = self.get_int("cacheS3MaxEntrySize")

        # option: cacheS3MinEntrySize
        # description: the minimum size of a single object store cache entry (except test results) in bytes
        # values: >=0
        # default: 100
        self.bind_env("cacheS3MinEntrySize", "PC_CACHE_S3_MIN_ENTRY_SIZE")
        self.cache_s3_min_entry_size = self.get_int("cacheS3MinEntrySize")

        # option: cacheS3MinBuildTime
        # description: how long a shape has to have taken to build, in seconds,
        #              for the object store cache to keep it. A request to the
        #              store costs about what building one faster does.
        # values: >=0, 0 means every shape
        # default: 0.05 (50ms)
        self.bind_env("cacheS3MinBuildTime", "PC_CACHE_S3_MIN_BUILD_TIME")
        self.cache_s3_min_build_time = _seconds_or(self.get("cacheS3MinBuildTime"), 0.05)

        # option: cacheBucket
        # description: the bucket the cache's furthest tier is, as a URL:
        #              's3://<bucket>/<prefix>' (which needs the 'aws' extra),
        #              'gs://<bucket>/<prefix>' or
        #              'az://<account>/<container>/<prefix>'. Whoever can write
        #              it is trusted by everybody who reads it: what is stored
        #              under a name is taken for what it says. 'cacheS3' and what
        #              goes with it are the older way to say the first of these,
        #              and are not used where this names another place.
        # values: <string>
        # default: "" (none)
        self.bind_env("cacheBucket", "PC_CACHE_BUCKET")
        self.cache_bucket = self.get_string("cacheBucket")

        # option: cacheBucketWrite
        # description: whether what is built here is stored in the bucket, or the
        #              bucket only read: a cache a server fills, or a CI
        # values: [True | False]
        # default: True
        self.bind_env("cacheBucketWrite", "PC_CACHE_BUCKET_WRITE")
        self.cache_bucket_write = self.get_bool("cacheBucketWrite")

        # option: cacheBucketRegion
        # description: the AWS region of an 's3://' bucket
        # values: <string>
        # default: "" (leave it to the standard AWS resolution chain)
        self.bind_env("cacheBucketRegion", "PC_CACHE_BUCKET_REGION")
        self.cache_bucket_region = self.get_string("cacheBucketRegion")

        # option: cacheBucketEndpointUrl
        # description: where the store is asked, in place of its cloud's own
        #              address: a MinIO or Ceph deployment, or an emulator
        # values: <string>
        # default: ""
        self.bind_env("cacheBucketEndpointUrl", "PC_CACHE_BUCKET_ENDPOINT_URL")
        self.cache_bucket_endpoint_url = self.get_string("cacheBucketEndpointUrl")

        # option: cacheBucketCredentialCommand
        # description: a command that prints the token a 'gs://' or 'az://'
        #              bucket is asked with, or JSON with 'token' and 'expiry'.
        #              Without one, the identity of the workload or the machine is
        #              used, and then the user's own login to that cloud.
        # values: <string>, or a list of its words
        # default: none
        self.bind_env("cacheBucketCredentialCommand", "PC_CACHE_BUCKET_CREDENTIAL_COMMAND")
        self.cache_bucket_credential_command = self.get("cacheBucketCredentialCommand") or None

        # option: cacheBucketMaxEntrySize
        # description: the maximum size of a single entry in the bucket, in bytes
        # values: >=0, 0 means no limit
        # default: 100*1024*1024 (100MB)
        self.bind_env("cacheBucketMaxEntrySize", "PC_CACHE_BUCKET_MAX_ENTRY_SIZE")
        self.cache_bucket_max_entry_size = self.get_int("cacheBucketMaxEntrySize")

        # option: cacheBucketMinEntrySize
        # description: the minimum size of a single entry in the bucket (except test results), in bytes
        # values: >=0
        # default: 100
        self.bind_env("cacheBucketMinEntrySize", "PC_CACHE_BUCKET_MIN_ENTRY_SIZE")
        self.cache_bucket_min_entry_size = self.get_int("cacheBucketMinEntrySize")

        # option: cacheBucketMinBuildTime
        # description: how long a shape has to have taken to build, in seconds,
        #              for the bucket to keep it
        # values: >=0, 0 means every shape
        # default: 0.05 (50ms)
        self.bind_env("cacheBucketMinBuildTime", "PC_CACHE_BUCKET_MIN_BUILD_TIME")
        self.cache_bucket_min_build_time = _seconds_or(self.get("cacheBucketMinBuildTime"), 0.05)

        # option: cacheDependenciesIgnore
        # description: ignore broken dependencies and cache at your own risk
        # values: [True | False]
        # default: False
        self.bind_env("cacheDependenciesIgnore", "PC_CACHE_DEPENDENCIES_IGNORE")
        self.cache_dependencies_ignore = self.get_bool("cacheDependenciesIgnore")

        # option: cacheBypass
        # description: neither read from nor write to any cache tier (files,
        #              remote, S3) for this run: everything is built afresh and
        #              nothing built is kept. What '--cache-bypass' sets.
        # values: [True | False]
        # default: False
        self.bind_env("cacheBypass", "PC_CACHE_BYPASS")
        self.cache_bypass = self.get_bool("cacheBypass")

        # option: fileFingerprintSampleSize
        # description: how a file PartCAD has read something from is compared,
        #              before each command a daemon serves, with what it was:
        #              a file of up to twice this many bytes by a digest of all
        #              of it, a bigger one by its size, its times and a digest
        #              of this many bytes from its start and from its end
        #              (partcad.cache_hash.file_fingerprint). Larger costs more
        #              reading per command and sees more of an edit that keeps
        #              a big file's size, inside one tick of the file system's
        #              clock; it is not what a cache key is worked out from,
        #              which is always the whole content.
        # values: >=1 bytes; anything else is the default
        # default: 64*1024 (64KiB, so files of up to 128KiB are read whole)
        self.bind_env("fileFingerprintSampleSize", "PC_FILE_FINGERPRINT_SAMPLE_SIZE")
        sample = self.get("fileFingerprintSampleSize")
        self.file_fingerprint_sample_size = positive_int_or(sample, None)
        if self.file_fingerprint_sample_size is None:
            pc_logging.warning_once(
                ("fileFingerprintSampleSize", repr(sample)),
                "fileFingerprintSampleSize %r is not a whole number of bytes above nought; using %d instead"
                % (sample, FILE_FINGERPRINT_SAMPLE_SIZE),
            )
            self.file_fingerprint_sample_size = FILE_FINGERPRINT_SAMPLE_SIZE

        # option: pythonSandbox
        # description: sandboxing environment for invoking python scripts
        # values: [docker | none | venv | pypy | conda | remote]
        # default: the best this machine can provide -- 'docker' where a
        #          container runtime answers, else conda where the host has it,
        #          else venv. Only the last two are decided here: asking whether
        #          a container runtime answers means talking to a daemon, and a
        #          command that never builds a sandbox should not pay for that.
        #          'Context.get_python_runtime' asks, the first time a sandbox is
        #          actually needed, and only when nothing was declared.
        self.bind_env("pythonSandbox", "PC_PYTHON_SANDBOX")
        self._python_sandbox = self.get_string("pythonSandbox")

        # option: pythonSandboxZygote
        # description: start each Python wrapper by forking an interpreter that
        #              has already imported the CAD stack -- one per sandbox
        #              environment, started on first use and retired whenever
        #              anything is installed into it -- instead of starting and
        #              importing a fresh one per call (partcad.sandbox_zygote).
        #              Only the sandboxes whose interpreter runs on this machine
        #              (venv, conda, none), and only on Linux: macOS and Windows
        #              always start a fresh interpreter. Turn it off to have
        #              Linux do the same.
        # values: [True | False]
        # default: True
        self.set_default("pythonSandboxZygote", True)
        self.bind_env("pythonSandboxZygote", "PC_PYTHON_SANDBOX_ZYGOTE")
        self.python_sandbox_zygote = self.get_bool("pythonSandboxZygote")

        # option: remoteSandbox
        # description: where 'partcad-service-remote-docker' is listening, as
        #              host:port. Only the 'remote' sandbox reads it, and that
        #              sandbox cannot work without it -- there is no default,
        #              because guessing at a service that runs commands is not
        #              a thing to do on somebody's behalf.
        # values: <host>:<port>
        # default: none
        self.bind_env("remoteSandbox", "PC_REMOTE_SANDBOX")
        self.remote_sandbox = self.get_string("remoteSandbox") if self.is_set("remoteSandbox") else None

        # option: remoteSandboxToken
        # description: the shared secret 'partcad-service-remote-docker' was
        #              started with, sent as a bearer token on every request.
        #              Needed only where that service listens on an address
        #              other than loopback -- it refuses to start on one
        #              without a token, because a service that runs commands
        #              and asks nothing of its callers is a remote shell for
        #              whoever can reach the port.
        # values: <string>
        # default: none
        self.bind_env("remoteSandboxToken", "PC_REMOTE_SANDBOX_TOKEN")
        self.remote_sandbox_token = self.get_string("remoteSandboxToken") if self.is_set("remoteSandboxToken") else None

        # option: javascriptSandbox
        # description: sandboxing environment for invoking JavaScript scripts
        # values: [none | conda]
        # default: none if the host has Node.js, else conda
        self.bind_env("javascriptSandbox", "PC_JAVASCRIPT_SANDBOX")
        self.javascript_sandbox = self.get_string("javascriptSandbox")

        # option: ignoreBundledOpenscad
        # description: ignore the OpenSCAD that the standalone bundle carries and
        #              use the one installed on the host instead. Only the
        #              standalone (PyInstaller) build carries an OpenSCAD; the
        #              wheels never do, so this has no effect there.
        # values: [True | False]
        # default: False
        # Bound to IGNORE_BUNDLED_OPENSCAD (without the PC_ prefix the other
        # options use) because it is a property of the bundle rather than of a
        # PartCAD run, so a user is likely to set it once in their environment.
        self.set_default("ignoreBundledOpenscad", False)
        self.bind_env("ignoreBundledOpenscad", "IGNORE_BUNDLED_OPENSCAD")
        self.ignore_bundled_openscad = self.get_bool("ignoreBundledOpenscad")

        # option: internalStateDir
        # description: folder to store everything PartCAD keeps that can grow:
        #              sandboxes, caches, git and tar clones, the Build vs Buy
        #              choices, and the daemons serving each workspace (under
        #              'workspaces/'). Not this file, nor the telemetry id.
        # values: <absolute path>; '~' is expanded, and a relative path is
        #         taken relative to this file's folder
        # default: '.partcad' folder in the home directory
        # Set with `pc system set internal-state-dir`, which is what the
        # installers run. Overridden by PC_INTERNAL_STATE_DIR, and by the
        # command line's --internal-state-dir (which is how the IDE's
        # 'partcad.internalStateDir' arrives).
        self.bind_env("internalStateDir", "PC_INTERNAL_STATE_DIR")
        raw_state_dir = self.get_string("internalStateDir")
        # Relative to the working directory when the environment or a caller
        # said it, and to the folder of the file that said it otherwise: a
        # path in a configuration file read by processes started from anywhere
        # has nothing else it could be relative to.
        said_by_file = not os.environ.get("PC_INTERNAL_STATE_DIR") and not (settings and "internalStateDir" in settings)
        self.internal_state_dir = absolute_state_dir(raw_state_dir, cfg_dir if said_by_file else None)
        if self.internal_state_dir != raw_state_dir:
            # So that 'to_dict' hands the daemon the path this process means.
            self.set("internalStateDir", self.internal_state_dir)

        # option: logLevel
        # description: verbosity of the daemon's persistent rotating log file,
        #              independent of what any connected client requests
        # values: [debug | info | warning | error | critical]
        # default: debug (full detail)
        self.set_default("logLevel", "debug")
        self.bind_env("logLevel", "PC_LOG_LEVEL")
        self.log_level = self.get_string("logLevel")

        # option: forceUpdate
        # description: the "force auto-update": fetch every git dependency
        #              again each time a package is loaded, and use one that
        #              has 'track:' at the newest commit of that branch rather
        #              than at its 'revision:'. Off, a dependency is used as it
        #              was first downloaded until 'pc update' moves its pin.
        # values: [True | False]
        # default: False
        self.bind_env("forceUpdate", "PC_FORCE_UPDATE")
        self.force_update = self.get_bool("forceUpdate")

        # option: develIndex
        # description: take the public PartCAD index ("//pub") from its 'devel'
        #              branch instead of the released state on 'main'. The index
        #              lives in its own repository, so its version is not pinned
        #              by anything in the package that imports it; this is how a
        #              change staged there is exercised before it is released.
        #              Applies to every dependency whose URL names that
        #              repository, wherever in the dependency tree it appears,
        #              and leaves every other dependency alone.
        #              On by default where PartCAD runs from its sources, so
        #              that a feature under development is built against the
        #              packages being written for it before either is released.
        # values: [True | False]
        # default: True when PartCAD runs from its sources (an editable
        #          install), False otherwise
        self.bind_env("develIndex", "PC_DEVEL_INDEX")
        self.devel_index = self.get_bool("develIndex")

        # option: git.clone.timeout
        # description: seconds a single git network operation may take
        # values: <int>
        # default: 180
        self.bind_env("git.clone.timeout", "PC_GIT_CLONE_TIMEOUT")
        self.git_clone_timeout = self.get_int("git.clone.timeout")
        if not self.git_clone_timeout or self.git_clone_timeout <= 0:
            # An unset or nonsensical value must not turn the bound back off
            self.git_clone_timeout = 180

        # option: plugin.query.timeout
        # description: seconds one query to a plugin script may take
        # values: <int>
        # default: 180
        self.bind_env("plugin.query.timeout", "PC_PLUGIN_QUERY_TIMEOUT")
        self.plugin_query_timeout = self.get_int("plugin.query.timeout")
        if not self.plugin_query_timeout or self.plugin_query_timeout <= 0:
            # An unset or nonsensical value must not turn the bound back off
            self.plugin_query_timeout = 180

        # option: simulation.timeout
        # description: how long one simulation run may take on this machine,
        #              in wall-clock seconds, over whatever the simulation and
        #              its plugin declare. Unset, a run is given the 'timeout'
        #              its 'qual: sim:' passes in 'params', else its plugin's,
        #              else the larger of five minutes and ten times the
        #              simulated 'duration' (see 'partcad.simulation.run_budget').
        #              It is the one knob for somebody who cannot edit the
        #              package: a slow machine, or a CI job that would rather
        #              fail fast. It can lengthen and shorten a run alike, and
        #              it cannot turn the bound off: zero, a negative number or
        #              anything that is not one is no setting at all.
        # values: <float>
        # default: unset
        self.bind_env("simulation.timeout", "PC_SIMULATION_TIMEOUT")
        self.simulation_timeout = _positive_seconds(self.get("simulation.timeout"))

        # option: simulation.maxFrames
        # description: how many frames of its poses one simulation run hands
        #              over, at most - 25 a second of simulated time, so the
        #              default is an hour of it. A plugin that writes a feed is
        #              told the bound and stops there; frames past it are not
        #              kept, and the run says the time it reached. Each frame
        #              is a cache entry: this is what bounds a run's share of
        #              the cache. Zero, a negative number or anything that is
        #              not a whole number is no setting at all.
        # values: <int>
        # default: 90000
        self.bind_env("simulation.maxFrames", "PC_SIMULATION_MAX_FRAMES")
        self.simulation_max_frames = _positive_count(self.get("simulation.maxFrames")) or 90000

        # option: simulation.videoResolution
        # description: the size of the video every simulation run is asked to
        #              record, beside its before and after pictures: a name --
        #              'hd' or '720p' (1280x720), 'fhd' or '1080p' (1920x1080),
        #              '480p', 'qhd' or '1440p', '4k', 'uhd' or '2160p' -- a
        #              height alone ('1080', sixteen by nine), '<width>x<height>',
        #              or 'none' for no video at all. It is read, and anything
        #              it cannot make sense of reported, by
        #              'partcad.simulation.video_request'. The frame rate is 25
        #              and the viewpoint the scene's own 'render: png:' one,
        #              as for the pictures.
        # values: <string>
        # default: hd
        self.bind_env("simulation.videoResolution", "PC_SIMULATION_VIDEO_RESOLUTION")
        self.simulation_video_resolution = self.get("simulation.videoResolution")

        # option: look
        # description: how what PartCAD draws shaded is seen where nothing
        #              nearer says: the colour it stands against and what
        #              lights it, written as a scene writes its own (see
        #              'partcad.scene_look'):
        #                look:
        #                  background: "#FFFFFF"   # any CSS colour, or [r, g, b]
        #                  lighting:
        #                    studio: 0.8           # PartCAD's own lights, scaled
        #                    ambient: "#202020"    # light from everywhere alike
        #              It is the Digital Thread's 3D view's and a shaded
        #              picture's or a video's alike ('pc render'), so that the
        #              two draw one thing one way. Under what is nearer: a
        #              scene's own look over it everywhere, the 3D view's
        #              settings ('partcad.viewer.*') over it in the IDE, and a
        #              file type's own 'background' and 'lighting' (a package's
        #              'render:', a shape's, '--background') over all of it in
        #              a render. Each field left unsaid is PartCAD's default
        #              for what is drawn: the editor's '#1F1F1F' behind the 3D
        #              view and a video, white behind a picture, the studio at
        #              1 and no ambient light. A drawing of lines keeps its
        #              white paper. 'PC_LOOK_BACKGROUND',
        #              'PC_LOOK_LIGHTING_STUDIO' and 'PC_LOOK_LIGHTING_AMBIENT'
        #              set a field each over the file. What cannot be made
        #              sense of is said and left to PartCAD.
        # values: <dict>
        # default: unset
        handed = settings.get(LOOK_OPTION) if settings else None
        # A caller's section as it resolved it, and not this process's
        # variables over it: see 'settings' above.
        self.look = look_section(
            handed if handed is not None else self.get(LOOK_OPTION), {} if handed is not None else None
        )
        if self.look is not None:
            self.set(LOOK_OPTION, self.look)

        # option: telemetry
        # description: Telemetry configuration
        # values: <dict>
        # default: {
        #   "type": "sentry",
        #   "detail": "actions",
        #   "environment": "prod",
        #   "performance": "true",
        #   "failures": "true",
        #   "debug": "false",
        #   "sentry_dsn": "<PartCAD's default DSN>",
        #   "sentry_shutdown_timeout": "3.0",
        #   "sentry_attach_stacktrace": "false",
        #   "sentry_traces_sample_rate": "1.0",
        # }
        self.telemetry_config = TelemetryConfig(self)

        # option: git
        # description: Git configuration
        # values: <dict>
        # default: {}
        self.git_config = GitConfig(self)

        # option: git.auth
        # description: Credentials for private Git dependencies, keyed by host
        #              (or "default"). PartCAD never prompts for credentials --
        #              a prompt in a background daemon or a CI job is a hang --
        #              so they are configured here, upfront:
        #                git:
        #                  auth:
        #                    github.com:
        #                      username: <user>          # HTTPS
        #                      password: <token>         # a PAT, not a password
        #                      sshKey: ~/.ssh/id_work    # SSH
        #                      sshKeyPassphrase: <pass>
        # values: <dict>
        # default: {}
        self.git_auth = GitAuthConfig(self)

        # option: Personally identifiable information
        # description: Personally identifiable information configuration
        # values: <dict>
        # default: {}
        self.pii_config = PIIConfig(self)

        # option: Parameters
        # description: Object parameters configuration
        # values: <dict>
        # default: {}
        self.parameter_config = ParametersConfig(self)
        # Whether that is every override a context has ('has_complete_parameters').
        # Not an option, and so not under a name 'pc config' would report.
        self._parameters_complete = False

        # option: remotes
        # description: PartCAD servers on other machines, by name ('pc remote'):
        #                remotes:
        #                  farm:
        #                    url: https://partcad.example.com
        #                    workspace: robot
        #                    cache: {url: "s3://acme-cad/partcad/"}
        #              'cache' is where that server keeps its own, as it says it
        #              ('pc remote use' asks): read here, and never written.
        #              Where a command runs is a question for the client alone,
        #              so this is in no list of what travels ('OPTION_KEYS',
        #              'SECTION_PATHS'). Credentials are not kept here.
        # values: <dict>
        # default: {}
        self.remotes = self.get("remotes") or {}

        # option: remote
        # description: the name of the remote this workspace uses; 'local' is
        #              none. The remote serves it, in place of this machine's
        #              daemon, and its cache is read by what this machine does
        #              for the workspace. 'pc remote use' writes it, and the two
        #              below, into the settings of the checkout it is run in or
        #              of its repository ('partcad_utils.workspace_config').
        #              Like 'remotes', the client's alone.
        # values: <string>
        # default: none, which is this machine's daemon
        said = os.environ.get("PC_REMOTE", "").strip()
        self.remote = said or str(self.get("remote") or "").strip() or None

        # option: remoteCacheOnly
        # description: this machine's daemon serves the workspace, and reads the
        #              cache of its remote. Not of a remote the command itself
        #              names ('--remote', PC_REMOTE), which serves it
        # values: [True | False]
        # default: False
        self.remote_cache_only = self._of_the_remote("remoteCacheOnly")

        # option: remoteNoCache
        # description: the remote serves the workspace, and its cache is not
        #              read on this machine
        # values: [True | False]
        # default: False
        self.remote_no_cache = self._of_the_remote("remoteNoCache")

        # option: country
        # description: the country the user is in, as an ISO 3166-1 alpha-2 code
        #              ('NL'): what a store or a catalog a plugin serves is asked
        #              for. The country of the user's address ('user.countryCode')
        #              unless this says otherwise.
        # values: <string>
        # default: worked out from the locale (see below)
        # option: language
        # description: the language the user reads, as an ISO 639-1 code ('en')
        # values: <string>
        # default: worked out from the locale (see below)
        # option: currency
        # description: what the user pays in, as an ISO 4217 code ('EUR')
        # values: <string>
        # default: the currency of 'country'
        # option: location
        # description: where the user is on Earth: '{latitude: .., longitude: ..}'
        #              in degrees, or "52.37,4.89" (PC_LOCATION). Never worked out
        #              and never handed to a plugin: PartCAD answers a plugin's
        #              question about it instead (which of these shops is
        #              nearest), see 'partcad.locality'. 'user.location' says the
        #              same.
        # values: <dict>
        # default: none
        #
        # The first three are worked out here, from the locale this process was
        # started with ('nl_NL.UTF-8'), when nothing configures them - and only
        # when this process is resolving its own configuration. A daemon
        # rebuilding a client's ('from_dict') takes all four from what the
        # client sent and from nothing of its own - not its file, not its
        # environment, not its locale - so a command is answered for where
        # whoever typed it is, not for where the daemon was started (which can
        # be another machine). What is worked out is written back, so that
        # 'to_dict' hands it to the daemon like anything else.
        # See 'partcad_utils.user_locale'.
        for key, env in (("country", "PC_COUNTRY"), ("language", "PC_LANGUAGE"), ("currency", "PC_CURRENCY")):
            self.bind_env(key, env)
        self.bind_env("location", "PC_LOCATION")

        def _locale_option(key):
            return self.get(key) if settings is None else settings.get(key)

        address = self.address()
        self.country = user_locale.country_code(_locale_option("country")) or user_locale.country_code(
            address.get("countryCode")
        )
        self.language = user_locale.language_code(_locale_option("language"))
        self.currency = user_locale.currency_code(_locale_option("currency"))
        if settings is None:
            detected_country, detected_language = user_locale.detect()
            self.country = self.country or detected_country
            self.language = self.language or detected_language
        self.currency = self.currency or user_locale.currency_of(self.country)
        self.location = user_locale.location(_locale_option("location")) or user_locale.location(
            self.pii_config.location
        )
        for key in ("country", "language", "currency", "location"):
            # What was resolved, or emptied of whatever this process's own
            # layers said: an empty string, as a vyper override of None falls
            # through to the environment.
            self.set(key, getattr(self, key) or "")

        # option: locationAccess
        # description: whether PartCAD may ask this machine's operating system
        #              where it is - Windows' location service, macOS' Core
        #              Location, GeoClue on Linux - each of which asks the user
        #              for its own permission the first time. With it on, the
        #              IDE keeps 'location' up to date from there when it
        #              starts, and 'pc system locale locate --save' does it on
        #              demand. With it off, PartCAD never asks: 'location' is
        #              what was typed in, or nothing. See
        #              'partcad_client.location'.
        # values: [True | False]
        # default: False
        #
        # option: manufacturingOrders
        # description: what the user uses PartCAD for, of the two things that
        #              need the options above: 'place' (ordering the
        #              manufacturing of parts and assemblies) and 'handle'
        #              (handling such orders themselves). A list, or
        #              "place,handle" (PC_MANUFACTURING_ORDERS); an empty list,
        #              or 'none', is "neither, I design". It is what the IDE's
        #              first-run question writes, and the question is asked
        #              while the option is missing - once per user, whether in
        #              the IDE or in another editor carrying the extension.
        # values: <list>
        # default: none (never asked)
        #
        # Read the way the four above are: from what the caller sent when this
        # is a daemon rebuilding a client's configuration, and from nothing of
        # the daemon's own. Neither is used by a daemon - asking an operating
        # system where it is is a client's to do - but a configuration that
        # travels has to arrive whole. "Never asked" travels as an empty
        # string, as an unset location does, so that it is not filled in from
        # the daemon's own file on the way.
        self.set_default("locationAccess", False)
        self.bind_env("locationAccess", "PC_LOCATION_ACCESS")
        self.bind_env("manufacturingOrders", "PC_MANUFACTURING_ORDERS")
        self.location_access = user_locale.location_access(_locale_option("locationAccess"))
        self.manufacturing_orders = user_locale.manufacturing_orders(_locale_option("manufacturingOrders"))
        self.set("locationAccess", self.location_access)
        self.set("manufacturingOrders", "" if self.manufacturing_orders is None else self.manufacturing_orders)

        # option: offline
        # description: offline mode
        # values: [True | False]
        # default: False
        # The read has to come after the binding, not before it: assigning the
        # default first and binding afterwards left 'PC_OFFLINE' bound to a key
        # nothing ever looked up, so the variable had no effect at all outside
        # the CLI (which sets this attribute from its own '--offline' option).
        self.set_default("offline", False)
        self.bind_env("offline", "PC_OFFLINE")
        self.offline = self.get_bool("offline")

        # option: agentIssues
        # description: whether an AI agent may search, upvote and file PartCAD issues on GitHub under the
        #              user's account (partcad_client.issues); 'ask' has it ask first
        # values: [auto | ask | off]
        # default: auto
        self.set_default("agentIssues", "auto")
        self.bind_env("agentIssues", "PC_AGENT_ISSUES")
        self.agent_issues = agent_issues_policy(self.get("agentIssues"))

        # option: useDocker
        # description: whether PartCAD may use Docker at all. The master switch
        #              over every "useDocker*" option below: turning this off
        #              turns all of them off, whatever they say, which is what
        #              lets a machine with no Docker say so once instead of once
        #              per subject.
        # values: [True | False]
        # default: True
        #
        # Bound to the environment like every other option here, and it is the
        # one in this family a machine most needs to be able to answer without
        # writing a configuration file: an image built with no Docker in it -- a
        # cloud agent's container, a CI runner with no socket -- can say so once
        # in its environment, and everything that would otherwise fail against a
        # daemon that was never there can tell "there is none" from "there is
        # none and nobody said so", which are different situations and deserve
        # different outcomes.
        self.bind_env("useDocker", "PC_USE_DOCKER")
        self.use_docker = self.get_bool("useDocker")

        # option: useDockerPython
        # description: use a Docker container for running Python scripts
        # values: [True | False]
        # default: False
        #
        # Two attributes, because two questions have different answers and both
        # are asked: '*_declared' is what the configuration says (which is what
        # the 'useDockerPython' tag reports, so that a package can tell "not
        # asked for" from "asked for but unavailable"), and the plain attribute
        # is what actually happens once 'useDocker' has had its say.
        self.bind_env("useDockerPython", "PC_USE_DOCKER_PYTHON")
        self.use_docker_python_declared = self.get_bool("useDockerPython")
        self.use_docker_python = self.use_docker and self.use_docker_python_declared

        # option: useDockerKicad
        # description: use a Docker container for KiCad
        # values: [True | False]
        # default: True
        self.bind_env("useDockerKicad", "PC_USE_DOCKER_KICAD")
        self.use_docker_kicad_declared = self.get_bool("useDockerKicad")
        self.use_docker_kicad = self.use_docker and self.use_docker_kicad_declared

        # option: useDockerRemote
        # description: the Docker daemon PartCAD starts containers on cannot see
        #              this machine's files -- it runs on another machine, or
        #              behind DOCKER_HOST -- so files are sent to every container
        #              with each command, and what it writes is sent back, rather
        #              than being bind-mounted. Applies to every container
        #              PartCAD starts: the 'docker' Python sandbox, KiCad, a
        #              plugin's 'container:' and 'pc ide open'. See
        #              'partcad_utils.containers'.
        # values: [True | False]
        # default: False
        self.bind_env("useDockerRemote", "PC_USE_DOCKER_REMOTE")
        self.use_docker_remote = self.get_bool("useDockerRemote")

        # option: tags
        # description: extra tags to add to the ones PartCAD works out about
        #              this machine (its architecture, its operating system and
        #              that system's version). A package, or one of its objects,
        #              may name the tags it does not work under ("unless:") and
        #              is then skipped wherever one of them applies. This is how
        #              a user states something PartCAD cannot see for itself -
        #              that this host has no Docker, that this is the build
        #              machine, that KiCad is not installed here.
        # values: a list of tags, or a string of them separated by commas or
        #         whitespace (which is what PC_TAGS has to carry)
        # default: none
        #
        # The tags PartCAD derives are NOT here: they are a property of the
        # machine the work runs on, and are worked out there. This option is
        # user intent, so it travels with the rest of the configuration - a
        # daemon serving this caller honours the tags the caller declared.
        self.bind_env("tags", "PC_TAGS")
        self.tags = self.get("tags")

        # option: caeFeaImplementation
        # description: which implementation runs "pc cae fea", as
        #              "<package>:<file type>"
        # values: <string>
        # default: //pub/feature/cae/calculix:fea
        #
        # option: caeDynamicImplementation
        # description: which implementation runs "pc cae dynamic", as
        #              "<package>:<file type>"
        # values: <string>
        # default: //pub/feature/cae/elmer:dynamic
        #
        # option: caeThermalImplementation
        # description: which implementation runs "pc cae thermal", as
        #              "<package>:<file type>"
        # values: <string>
        # default: //pub/feature/cae/elmer:thermal
        #
        # option: caeCfdImplementation
        # description: which implementation runs "pc cae cfd", as
        #              "<package>:<file type>"
        # values: <string>
        # default: //pub/feature/cae/openfoam:cfd
        #
        # option: caeMultibodyImplementation
        # description: which engine runs "pc cae multibody" and every other run
        #              of a 'multibody:' scenario that names none, as
        #              "<package>:<file type>"
        # values: <string>
        # default: //pub/feature/simulate/mujoco:mujoco
        #
        # option: caeWarpageImplementation
        # description: which implementation runs "pc cae warpage", as
        #              "<package>:<file type>"
        # values: <string>
        # default: //pub/feature/cae/dawn:warpage
        #
        # PartCAD ships no solver, so unlike every export and render format
        # there is no built-in implementation for these six to fall back on -
        # the default is a package in the public index, and this is where it is
        # named. It is user configuration rather than a constant because the
        # answer is a property of the machine and the person: which solver is
        # installed, which one is licensed, which one this shop trusts. A run
        # overrides it with "pc cae fea --implementation", and the IDE's FEA tab
        # with the field over the model.
        #
        # Defaulted here rather than only on the attribute, so that the resolved
        # value travels to the daemon like every other option: a key missing
        # from the copy is a key the daemon resolves from its own environment,
        # which is exactly what sending the configuration is meant to stop.
        #
        # One loop over the analyses rather than a block per option, so that the
        # option, its environment variable and the attribute
        # 'cae_implementation()' reads cannot be spelt three ways for one
        # analysis: 'dynamic' is 'caeDynamicImplementation',
        # 'PC_CAE_DYNAMIC_IMPLEMENTATION' and 'cae_dynamic_implementation'.
        for analysis, default in DEFAULT_CAE_IMPLEMENTATIONS.items():
            option = "cae%sImplementation" % analysis.capitalize()
            self.set_default(option, default)
            self.bind_env(option, "PC_CAE_%s_IMPLEMENTATION" % analysis.upper())
            # The 'or' still stands: a configuration file may carry the key
            # with nothing under it, and an analysis with no implementation at
            # all is a worse answer than the default one.
            attribute = "cae_%s_implementation" % analysis
            setattr(self, attribute, self.get_string(option) or default)
            # The attribute's spelling in the file configures nothing. Said
            # rather than ignored, because it is the spelling a report printed
            # for a long time (see 'config_report.REPORTED_AS').
            if self.get(attribute) is not None:
                pc_logging.warning(
                    "The user configuration sets '%s', which is not an option: the option is '%s' (or %s)"
                    % (attribute, option, "PC_CAE_%s_IMPLEMENTATION" % analysis.upper())
                )

        # option: camImplementation
        # description: which implementation produces a route for "pc cam", as
        #              "<package>:<file type>"
        # values: <string>
        # default: //builtin/cam:gcode
        #
        # Unlike the four above there *is* a built-in to fall back on, and the
        # default names it. What this option is for is the machine at the other
        # end: a controller that wants a dialect of its own, or a shop with a
        # post-processor it already trusts, is a package declaring a file type
        # in its own 'cam:' section and this option pointing at it. A run
        # overrides it with "pc cam --implementation", and an object with
        # "implementation:" in its own 'cam:' section.
        self.set_default("camImplementation", DEFAULT_CAM_IMPLEMENTATION)
        self.bind_env("camImplementation", "PC_CAM_IMPLEMENTATION")
        self.cam_implementation = self.get_string("camImplementation") or DEFAULT_CAM_IMPLEMENTATION

        # option: shop
        # description: which of this machine's shops the commands that build
        #              or analyse something read: its Build vs Buy choices and
        #              its tools (see 'partcad_utils.shops')
        # values: <string>
        # default: default
        #
        # A client's, and not in 'OPTION_KEYS': a shop is kept on the client's
        # machine, and what is in it is sent with the request that needs it. A
        # daemon that was told its name could do nothing with it but make the
        # package again, since a context is made for one configuration.
        self.set_default("shop", DEFAULT_SHOP)
        self.bind_env("shop", "PC_SHOP")
        self.shop = self.get_string("shop") or DEFAULT_SHOP

        # option: materialClusterDistance
        # description: how far apart, in millimetres, two surfaces of one
        #              material may be and still be one cluster of it, for the
        #              "Materials" callout: the IDE's 3D and 2D tabs, and
        #              "pc render --with-materials". Surfaces that touch are one
        #              cluster whatever this says; nought counts only those. A
        #              cluster is the faces of one material, of one part or of
        #              several, each of which touches or is closer than this to
        #              another of them, and it gets one callout naming the
        #              material. Anything that is not a number of millimetres,
        #              or is negative, is no setting at all.
        # values: <float>
        # default: 10
        self.set_default("materialClusterDistance", DEFAULT_MATERIAL_CLUSTER_DISTANCE)
        self.bind_env("materialClusterDistance", "PC_MATERIAL_CLUSTER_DISTANCE")
        self.material_cluster_distance = _length_or(
            self.get("materialClusterDistance"), DEFAULT_MATERIAL_CLUSTER_DISTANCE
        )

    def cae_implementation(self, analysis: str) -> str:
        """Which implementation runs one analysis, by its name ("fea", "cfd", ...).

        Looked up rather than branched on, so that adding a third analysis is an
        entry in 'DEFAULT_CAE_IMPLEMENTATIONS' and an option key beside it, and
        not a chain of ifs in whatever asks.
        """
        attribute = "cae_%s_implementation" % analysis
        if not hasattr(self, attribute):
            raise ValueError("PartCAD does not run a '%s' analysis" % analysis)
        return getattr(self, attribute)


# How long a write of the configuration file waits for another one to finish.
# Each holds the lock for one read and one write of a small file.
CONFIG_LOCK_TIMEOUT = 60


def save_parameter_overrides(
    object_name: str, values: dict, path: Optional[str] = None, package_name: Optional[str] = None, shared=()
) -> str:
    """Write 'values' into the user's configuration file as overrides of the parameters of 'object_name'.

    The file's 'parameters' section is what '--extra-param' and every object's
    parameter overrides are read from (see 'ParametersConfig'), so what is
    written here reaches the object - a plugin, once 'pc login' has signed in to
    what it is a client of - in every command run afterwards, the way a value
    typed into the file by hand does. Nothing else in the file is touched, its
    comments included: it is round-tripped, not regenerated.

    The values are often credentials, which is why 'update_config_file' leaves
    the file readable by its owner only, and why it takes the lock that keeps
    two logins finishing at once from dropping each other's values.

    A value of a parameter named in 'shared' is the package's ('shared: true',
    see 'partcad_utils.parameters'), and is written under 'package_name' rather
    than under the object, with the entries of the package's objects that set it
    cleared of it, so that it reaches every object sharing it
    ('parameters.place_saved_overrides').

    Returns the path written.
    """
    from ruamel.yaml.comments import CommentedMap

    from .parameters import place_saved_overrides

    path = path or UserConfig.get_config_path()

    def merge(document):
        section = document.get("parameters")
        if section is None:
            section = document["parameters"] = CommentedMap()
        if not isinstance(section, dict):
            raise ValueError("'parameters' in %s is not a mapping" % path)
        for key in (object_name, package_name):
            if key is not None and section.get(key) is not None and not isinstance(section.get(key), dict):
                raise ValueError("'parameters: %s' in %s is not a mapping" % (key, path))
        place_saved_overrides(section, object_name, values, package_name, shared)

    return update_config_file(merge, path)


def save_options(options: Optional[dict] = None, user: Optional[dict] = None, path: Optional[str] = None) -> str:
    """Set or remove top-level options, and fields of the 'user' section, in the user's configuration file.

    ``options`` maps option names ('country', 'locationAccess', ...) to their
    new values; ``user`` does the same for the fields of the 'user' section
    (see 'ADDRESS_FIELDS'). A value of None removes the key - which is how
    "leave it blank" is written, so that the option goes back to whatever
    PartCAD works out for itself rather than to an empty one - and a 'user'
    section left with nothing in it is removed with its last field.

    This is how 'pc system locale set' writes, and through it the IDE's
    first-run question: the file is the user's, so everything else in it -
    every other option, every comment - is left as it was. Writing it makes a
    daemon that read the file restart itself, as any edit does (see
    'partcad_service_json_rpc.config_restart').

    Returns the path written.
    """
    from ruamel.yaml.comments import CommentedMap

    path = path or UserConfig.get_config_path()

    def merge(document):
        for key, value in (options or {}).items():
            if value is None:
                document.pop(key, None)
            else:
                document[key] = value
        if user:
            section = document.get("user")
            if section is None:
                section = CommentedMap()
            if not isinstance(section, dict):
                raise ValueError("'user' in %s is not a mapping" % path)
            for key, value in user.items():
                if value is None:
                    section.pop(key, None)
                else:
                    section[key] = value
            if section:
                document["user"] = section
            else:
                document.pop("user", None)

    return update_config_file(merge, path)


# What 'save_located' did, as 'pc system locale locate --save --json' reports it.
LOCATION_SAVED = "saved"
LOCATION_UNCHANGED = "unchanged"
LOCATION_NOT_ALLOWED = "not allowed"


def save_located(found: dict, accuracy_m=None, only_if_allowed: bool = False, path: Optional[str] = None):
    """Write a location a location service gave as 'location', when it is somewhere else than the one saved.

    Decided under the configuration file's lock, against what the file holds
    when it is written: its own 'location' (or the 'user' section's), not the
    one PartCAD resolved, which 'PC_LOCATION' can override and which says
    nothing about the file. Deciding outside the lock let a refresh that had
    been waiting for the location service write back a location the user had
    just cleared.

    'only_if_allowed' is the IDE's daily refresh: it writes nothing unless the
    file says 'locationAccess: true' at that moment, so that turning access off
    in the form wins over a refresh already under way. Somebody running
    'pc system locale locate --save' asked, and is not held to it.

    Returns what happened - LOCATION_SAVED, LOCATION_UNCHANGED or
    LOCATION_NOT_ALLOWED - and the path of the file.
    """
    outcome = {}

    def change(document):
        raw_user = document.get("user")
        user = raw_user if isinstance(raw_user, dict) else {}
        if only_if_allowed and not user_locale.location_access(document.get("locationAccess")):
            outcome["result"] = LOCATION_NOT_ALLOWED
            return False
        stored = user_locale.location(document.get("location")) or user_locale.location(user.get("location"))
        if not user_locale.moved(stored, found, accuracy_m):
            outcome["result"] = LOCATION_UNCHANGED
            return False
        place = user_locale.location(found) or {}
        document["location"] = {"latitude": place.get("latitude"), "longitude": place.get("longitude")}
        # The other place a location is read from: left there, it would be the
        # location again the moment this one was removed.
        if isinstance(raw_user, dict) and "location" in raw_user:
            del raw_user["location"]
            if not raw_user:
                del document["user"]
        outcome["result"] = LOCATION_SAVED
        return True

    path = update_config_file(change, path)
    return outcome.get("result", LOCATION_UNCHANGED), path


def update_config_file(change, path: Optional[str] = None) -> str:
    """Change the user's configuration file in place: read it, hand it to 'change', and replace it.

    'change' is given the file's content as a mapping it may alter - read and
    written back with ruamel, so the comments, the order and the quoting of
    everything it does not touch survive - and an empty one when there is no
    file yet. A 'change' that returns False changed nothing, and the file is
    left as it was rather than written again: a write restarts the daemon that
    read the file.

    Two writers can finish at once -- two 'pc login's, an agent's parallel
    'login' calls through 'pc mcp', the IDE saving where the user is while a
    terminal does either -- and each reads the file, changes its part and
    replaces it: unguarded, the later replace drops what the earlier one wrote.
    So reading, changing and replacing happen under one lock beside the file,
    which every caller of this function takes.

    The file is replaced in one step, and readable by its owner only: it holds
    credentials and the user's address.

    Returns the path written.
    """
    from filelock import FileLock

    path = path or UserConfig.get_config_path()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with FileLock(path + ".lock", timeout=CONFIG_LOCK_TIMEOUT, mode=0o600):
        _rewrite_config_file(path, change)
    return path


def _rewrite_config_file(path: str, change) -> None:
    from ruamel.yaml import YAML
    from ruamel.yaml.comments import CommentedMap

    yaml = YAML()
    yaml.preserve_quotes = True
    document = None
    if os.path.exists(path):
        # Read as the configuration is read ('read_config_text'), and written
        # back as UTF-8: a file an older PartCAD wrote in the locale's code
        # page is not a reason to refuse a save.
        document = yaml.load(read_config_text(path))
    if document is None:
        document = CommentedMap()
    if not isinstance(document, dict):
        raise ValueError("%s is not a mapping, so there is nowhere to put an option in it" % path)
    if change(document) is False:
        return

    temporary = "%s.%d.tmp" % (path, os.getpid())
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as f:
            yaml.dump(document, f)
        try:
            os.chmod(temporary, 0o600)
        except OSError:
            pass  # a filesystem that has no modes; the replace still happens
        os.replace(temporary, path)
    except BaseException:
        try:
            os.remove(temporary)
        except OSError:
            pass
        raise


user_config = UserConfig()
