#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""What a sandbox produced from a shape, kept so one question is answered once.

A solver or a simulator is the most expensive thing PartCAD runs - minutes
where a part takes seconds - and a route implementation is not far behind;
what each produces depends on nothing but what it was asked. So the answer is
cached the way a shape is: under a key that describes the question, in the
same tiers ('Cache', 'ctx.cache_artifacts'), with the same switches
('cacheFiles', 'cacheRemote', 'cacheS3', '--cache-bypass'). A second
`pc cae fea` of an unchanged part, the IDE's FEA tab opened again, a `pc cam`
of an unchanged part, a `pc qual test --simulation` of an unchanged assembly: each is a read.

So is everything else a sandbox makes out of a shape that is already built: a
file `pc export` or `pc render` writes (see 'Shape._render_one_async'), the
tessellation the IDE draws a shape with ('shape_gltf'), the PDF an instruction
book is printed as ('document_pdf') and a length a connection is measured by
('measure'). None of them is minutes, but each is an interpreter started and
a CAD kernel imported, which is seconds, and `pc render -r` over a tree of
packages asks for hundreds of them.

**The key is the question, and the question is the subject plus the run.**
'question_hash()' starts from the subject's own cache key
('Shape.get_cache_key_async()'), which already covers its configuration, the
files it is built from, the keys of what it is built out of and the sandbox it
was built in; and adds what the run adds - the boundary conditions, a route's
job and machine, the implementation's resolved options, the sandbox it runs in,
the *content* of its script and of the PartCAD wrapper that runs it, and every
Python module either can import from where it lives -- the implementing
package's sources (with the commit it is at, when it was fetched), and PartCAD's
own wrappers (see 'partcad.source_key') -- and the version the script and the
wrapper report, the 'CACHE_VERSION' each states (see 'code_version'). A
subject with no key ('cache: false', or made of something that says so) has no
question to key on, and its runs are never cached.

**PartCAD's own wrappers are keyed on what they are handed** ('wrapper_hash').
A tessellation, a PDF or a measurement is not a run of somebody's
implementation over an object: it is one of PartCAD's wrappers over bytes the
core already holds - a tree with the sketches of its ports attached, a book
whose pictures were drawn a moment ago in a temporary directory - and those
bytes are the question, exactly. So the subject is their digest
('content_key'), and the rest is the wrapper, the sandbox it runs in and the
code of every wrapper there is. `cache: false` still means what it says: the
caller passes whether the object it is asking about may be cached.

**A wrapper handed many subjects at once can store an answer per subject**
('wrapper_entries_hash', 'store_entries_async'). The IDE's tessellation is
handed the distinct shapes of a tree and answers with the glTF of each, and the
tree is mostly the same shapes the last time it was shown: one part edited is one
part to tessellate again, not the whole tree. So the run is keyed as above minus
the subject, and each answer is stored under that key with its subject's name -
a digest of exactly the bytes it is about - in its own entry, read back many to a
call. An entry holds the caller's bytes as they are, neither packed nor
compressed here: what they are is the caller's to say, and the one caller's are
compressed already.

**What is stored is the result and the files it wrote, as one entry.** One,
because a hit has to be a hit: a result whose model went missing is worse than
running again. The files go in by *role* rather than by path, since a path is
where this run put them and the next one may ask for them somewhere else; and
a run that writes a directory of artifacts (a simulation: the scene, its
meshes, a trajectory, a video) has the whole directory taken, with every
mention of that directory in the result replaced by a placeholder, so that a
hit read on another machine - through a shared tier - points at where the files
are there.

**An exported file is asked for by name, and comes back under the next one.**
An exporter writes into a directory it shares with every other object's output,
so it says what it wrote ('output.FILES_KEY') - and the names it chose share a
prefix with the path it was asked for: 'logo.urdf' writes 'logo_meshes/bolt.stl',
'cube.gltf' writes 'cube.bin'. What is remembered is each file's *suffix* beyond
that prefix ('files_layout'), so the next caller's path, ending in the same
suffix (in any case), gives the prefix every file is put back under
('placed_files'): 'xyz.urdf' gets 'xyz_meshes/bolt.stl'. A path that ends in
something else - 'xyz.JPEG' for an answer cached as 'abc.jpg' with
'abc.colors.txt' beside it - leaves nothing to derive the other names from, and
so does a renamed set of files that name each other: the '.gltf' says 'cube.bin'
inside it, and would point at nothing beside an 'xyz.bin'. Either is found, and
dismissed - the run happens, as it would have without a cache.

**Only an answer is stored.** A run that failed raised before anything here was
asked, so the cache never holds "no solver on this machine"; installing one
changes no key, and a remembered failure would outlive its reason. That is the
same rule `pc qual test` has for its CAE verdict ('Qualification.NOT_CACHEABLE').

A tier's size window applies to an entry from above and never from below (see
'cache_backend.MAX_ONLY_KEYS'): no answer from a solver is too small to keep,
but one can be too big for memcached. An entry no tier would take is not even
packed.

**An entry is a tar, uncompressed, in one zstd frame**, and is read back in one
pass in the order it was written, each file streamed to disk as it comes
('_Staging'). It used to be a gzipped tar at gzip's level 9
(tarfile's default), read by listing its members first and extracting them
after; since every backward seek in a gzip stream decompresses it again from
the start, an entry was decompressed at least twice to be put back. Over ASCII
mesh data, zstd at its default level packs in a tenth of the time or less and
reads back in a third to a half, for an entry about 5% larger: a 5 MB file
went from about a second to pack to a tenth of one. An entry is told apart by
its first bytes ('_ZSTD_MAGIC', '_GZIP_MAGIC') rather than by its key, so that a
gzipped one an earlier release wrote into a shared tier is still read: nothing
in the key says which release wrote an entry. See '_MAX_EXPANSION' for what
reading one from a shared tier is allowed to cost.
"""

import gzip
import hashlib
import io
import json
import os
import secrets
import shutil
import stat
import tarfile
import tempfile
from typing import TYPE_CHECKING, BinaryIO, Callable, Iterable, Optional, TypeGuard, Union, cast

try:
    # As in 'shape_envelope': the standard library from 3.14, its backport
    # below, which PartCAD depends on there.
    from compression.zstd import ZstdFile as _ZstdFile  # pyright: ignore[reportMissingImports]
except ImportError:  # pragma: no cover - exercised on the other interpreter
    try:
        from backports.zstd import ZstdFile as _ZstdFile
    except ImportError:
        _ZstdFile = None

from . import code_version
from . import logging as pc_logging
from . import sandbox_versions, shape_envelope, source_key, wrapper
from .cache_backend import ARTIFACT_KEY
from .cache_hash import CacheHash

if TYPE_CHECKING:
    from .records import Opened

    # Where the files of an entry put back go: by role, or worked out from its result.
    _RestoredFiles = Union[dict, Callable[[dict], Optional[dict]]]

# Bumped whenever what is stored under 'ARTIFACT_KEY' changes meaning: a stale
# entry is then never looked up again rather than read back under new rules.
#
# Not bumped when an analysis's entry went from the model as 'files/model' to
# the record's directory, the model in it as 'directory/partcad-model<ext>'
# (stage 3 of docs/design/export-and-render.md): every analysis's and every
# simulation's key moved anyway, because the record writer ('wrappers/record.py')
# is one of the wrappers every such key covers ('source_key.wrappers_key'), so
# no entry of the old layout is ever looked up under a key of the new. A change
# of layout that moves no key is what this number is for.
VERSION = 1

# What a stored result carries when the directory it came with was too large
# for any tier and only its 'essential' files were stored with it (see
# 'store_async'): a reader that needs the rest runs again.
LEFT_OUT_KEY = "__directory_left_out__"
# What 'store_async' answers when it stored only the essential files.
PARTIAL = "partial"


class _NotStored:
    """A 'store_async' answer that is no entry - false, as every other one is - and says why."""

    def __init__(self, why: str) -> None:
        self.why = why

    def __bool__(self) -> bool:
        return False

    def __repr__(self) -> str:
        return "<not stored: %s>" % self.why


# What 'store_async' answers when even the essential files were too large for
# every tier: nothing of the answer is cached, and whoever asks again runs again
# - which its caller says, naming the setting (review K2).
TOO_LARGE = _NotStored("too large")

# Stands for the directory a run wrote into, inside a stored result.
DIRECTORY_PLACEHOLDER = "@@partcad-artifact-directory@@"

_RESULT_MEMBER = "result.json"
_FILES_PREFIX = "files/"
_DIRECTORY_PREFIX = "directory/"

# The first bytes of an entry, which say how it is compressed: a zstd frame
# (what is written), or gzip (what releases before wrote).
_ZSTD_MAGIC = shape_envelope.ZSTD_MAGIC
_GZIP_MAGIC = b"\x1f\x8b"
# zstd's own default: most of what level 9 of gzip saved, at a fraction of the
# time. A higher level buys a few per cent of a tier's space for a pack that is
# several times slower, on every answer stored.
_ZSTD_LEVEL = 3

# How far an entry may expand as it is read, as a multiple of its stored size
# and never less than the floor. An entry can come from a shared tier
# ('memcache', 's3') that this machine did not write, and a few kilobytes of
# zstd can expand to hundreds of megabytes; deflate cannot expand by much more
# than a thousand to one, which is what reading a gzipped entry was always
# bounded by, so that is the bound - zstd does not widen what an entry from
# somebody else can make this process write. Nothing PartCAD stores comes near
# it: what compresses best is a tar's own padding, and the floor covers an
# entry that is mostly that.
_MAX_EXPANSION = 1032
_MAX_EXPANSION_FLOOR = 16 << 20


def _readable(stored: int) -> int:
    """The most an entry of 'stored' bytes may expand into as it is read: the one rule both ends keep.

    The reader refuses past it ('_unpack'); the writer packs nothing it would
    refuse ('_pack', review N8). A record that compresses better than that -
    every stop of a scale crossed by one repeated triangle, a long string
    written twice - was stored, said to be cached, and refused on every read,
    so that every command solved it again without a word. Such an entry is
    packed with gzip instead, whose deflate cannot expand past the bound.
    """
    return max(_MAX_EXPANSION_FLOOR, _MAX_EXPANSION * stored)


# How much of a member is held in memory at once as it is put back: it is
# copied from the entry to a staged file this many bytes at a time (see
# '_Staging').
_COPY_CHUNK = 1 << 20
# What a staged file's name ends in, until it is renamed into place.
_STAGING_SUFFIX = ".partcad-staging"

# What a wrapper answered, as the one line it wrote: the result of a run keyed
# by 'wrapper_hash'. Kept as the line rather than as what it decodes to, because
# what it decodes to carries bytes - a tessellation is glTF - and a result is
# stored as JSON. An answer that came as a frame is kept as the line of JSON
# saying the same (see 'store_response_async').
_RESPONSE = "response"


# How many times the entry limit what an answer's files hold may be and still be
# packed to see whether it fits (review E3 of the N re-check): the limit is on
# what is stored, so an answer larger than it that packs to less is cached - an
# 85 MB model of half a million points packs to 29.5 MB. Above this many times
# it, no real model or result packs small enough, and it is refused from its
# sizes before a byte is read: the entries of real runs on a working machine
# packed from 1.0 times smaller (a video, a picture) to 7.2 (an export), a
# 44 MB result's record 5.9, CalculiX's '.frd' 3; a sparse file of gigabytes
# would pack into nothing and was read whole to find that out.
UNPACKED_MULTIPLE = 8


class _TooLarge(Exception):
    """The packed entry outgrew every tier that could have taken it."""


class _BoundedFile:
    """A file written through that refuses to grow past what any tier would accept.

    Checked as the compressed bytes arrive, so a directory holding a video is
    abandoned as soon as it is known to be too big rather than after all of it
    has been compressed. What is written goes to a file, not to memory (review
    R2 of the N re-check: a buffer as large as an entry grew the daemon by that
    much, and copied it once more to hand it on).
    """

    def __init__(self, f, limit: int) -> None:
        self.f = f
        self.limit = limit
        self.written = 0

    def write(self, data) -> int:
        if self.limit and self.written + len(data) > self.limit:
            raise _TooLarge()
        self.written += len(data)
        return self.f.write(data)

    def flush(self) -> None:
        self.f.flush()


class _TooExpansive(ValueError):
    """An entry that expands past what one may as it is read ('_readable')."""


class _Counting:
    """A file written through, counting what is written: how much an entry expands into, as it is packed."""

    def __init__(self, f) -> None:
        self.f = f
        self.written = 0

    def write(self, data) -> int:
        self.written += len(data)
        return self.f.write(data)

    def flush(self) -> None:
        self.f.flush()


class _BoundedReader:
    """What an entry decompresses into, refused past 'limit' bytes (see '_MAX_EXPANSION')."""

    def __init__(self, stream, limit: int) -> None:
        self.stream = stream
        self.limit = limit
        self.read_so_far = 0

    def read(self, size: int = -1) -> bytes:
        data = self.stream.read(size)
        self.read_so_far += len(data)
        if self.read_so_far > self.limit:
            raise _TooExpansive("this entry expands past %d bytes" % self.limit)
        return data


def question_hash(name: str, subject_key: Optional[str], question: dict, files=()) -> Optional[CacheHash]:
    """The key one run's answer is stored under, or None when it has none.

    'subject_key' is the cache key of the shape the run is about, 'question'
    everything the run adds to it, and 'files' the scripts that do the work -
    hashed by content, so a solver script that changed is a question asked
    again, and keyed on the version each reports ('code_version'). None when
    the subject has no key, which is what makes `cache: false` on an object mean
    what it says for everything derived from it.
    """
    if not subject_key:
        return None
    hash = CacheHash(name, cache=True)
    hash.add_string("artifact-v%d" % VERSION)
    hash.add_string(subject_key)
    hash.add_dict(question)
    for filename in files:
        hash.add_filename(filename)
    versions = code_version.scripts_key(files)
    if versions is not None:
        hash.add_string("code:" + versions)
    return hash


def content_key(*parts) -> str:
    """The digest of what a wrapper is handed, as the subject of its question.

    Each part is a string or bytes, framed with its length so that two parts
    cannot run together into the same digest as two others.
    """
    hasher = hashlib.sha256()
    for part in parts:
        data = part.encode("utf-8") if isinstance(part, str) else bytes(part)
        hasher.update(b"%d\0" % len(data))
        hasher.update(data)
    return "content:" + hasher.hexdigest()


def request_key(request) -> str:
    """'content_key()' of a request a wrapper is handed, envelopes and all.

    Canonical rather than as it is sent: the same tree read from the cache and
    built a moment ago is one question, whatever order its keys are in. And each
    payload stands in it as its digest ('shape_envelope.payload_digest'), which is
    a digest of the BREP and not of the zstd frame carrying it, so the same
    question asked on a machine whose compressor writes another frame is the same
    key - and not a new one per zstd build in a cache two machines share.
    """
    return content_key(json.dumps(shape_envelope.encode(request, payloads=shape_envelope.Payloads()), sort_keys=True))


def wrapper_hash(
    name: str,
    wrapper_name: str,
    subject: Optional[str],
    requirements: Iterable[str] = (),
    python_version: str = sandbox_versions.DEFAULT_PYTHON_VERSION,
    question: Optional[dict] = None,
) -> Optional[CacheHash]:
    """The key of one run of PartCAD's own wrapper 'wrapper_name', or None.

    'subject' is what the wrapper is handed, as 'content_key()' digests it, or
    None for a run that must not be cached - an object with `cache: false`.
    'requirements' is what the caller installs into the sandbox before running
    it, on top of the stack every sandbox carries, and 'python_version' the
    interpreter it asks for: the environment as declared, never as found (see
    'sandbox_versions.environment_cache_key'). 'question' is anything else the
    answer depends on that is not in the bytes the wrapper is handed.

    The wrapper's own content and the version it reports are keyed through
    'question_hash'; every other wrapper's sources too, since they import each
    other ('source_key.wrappers_key').
    """
    if not subject:
        return None
    asked = dict(question or {})
    asked.update(
        {
            "wrapper": wrapper_name,
            "environment": sandbox_versions.environment_cache_key(
                "python", python_version, list(sandbox_versions.PINNED_REQUIREMENTS) + list(requirements)
            ),
            "wrappers": source_key.wrappers_key(),
        }
    )
    return question_hash(name, subject, asked, files=[wrapper.get(wrapper_name)])


async def restore_response_async(cache, hash: Optional[CacheHash]) -> Optional[str]:
    """What a wrapper answered to 'hash' the last time it was asked, or None."""
    result = await restore_async(cache, hash)
    if result is None:
        return None
    response = result.get(_RESPONSE)
    return response if isinstance(response, str) and response else None


async def store_response_async(cache, hash: Optional[CacheHash], response) -> Union[bool, str, "_NotStored"]:
    """Remember what a wrapper answered to 'hash', as the line it wrote.

    The last non-empty line, because that is the answer: whatever a wrapper
    wrote before it is progress (see 'shape_envelope.deserialize'). An answer
    in a frame - the bytes a Python wrapper answers PartCAD's own requests with
    (see 'process_output.answer') - is stored as the line of JSON that says the
    same thing, which is what an entry holds and what 'deserialize' reads back.
    """
    if isinstance(response, (bytes, bytearray)):
        try:
            line = shape_envelope.dumps(shape_envelope.deserialize(response))
        except ValueError:
            return False
        return await store_async(cache, hash, {_RESPONSE: line})
    lines = [line for line in (response or "").strip().splitlines() if line.strip()]
    if not lines:
        return False
    return await store_async(cache, hash, {_RESPONSE: lines[-1].strip()})


# What one answer of many is stored under, beside the key of the run it came
# from (see 'store_entries_async'). Named after ARTIFACT_KEY so that every tier
# holds it to the same size window, from above only: each one is a piece of a
# run whose cost is starting a sandbox, however few bytes the piece is.
_ENTRY_KEY = ARTIFACT_KEY + "-%s"


def wrapper_entries_hash(
    name: str,
    wrapper_name: str,
    requirements: Iterable[str] = (),
    python_version: str = sandbox_versions.DEFAULT_PYTHON_VERSION,
    question: Optional[dict] = None,
) -> CacheHash:
    """The key of a run of 'wrapper_name' whose answers are stored one per subject.

    Everything 'wrapper_hash' keys on but the subject, which is in the name of
    each entry instead ('store_entries_async'): the wrapper and every other
    wrapper's code, the version it reports, the environment, and 'question' -
    whatever else every answer of the run depends on, which for a tessellation is
    the deflection. Worked out once for any number of subjects, and not
    conditional: a caller that must not cache simply does not ask for one.
    """
    # Never None: "entries" is a subject.
    return cast(CacheHash, wrapper_hash(name, wrapper_name, "entries", requirements, python_version, question))


async def restore_entries_async(cache, hash: Optional[CacheHash], names) -> dict:
    """The entries stored under 'hash' for 'names', as the bytes they were stored as.

    A name nothing was stored for - or no tier could be read for - is absent:
    every entry is its own hit or miss. One read for all of them, which a tier
    that can answer many in one round trip (memcached) does.
    """
    if cache is None or hash is None or not cache.enabled or not names:
        return {}
    try:
        found = await cache.read_data_async(hash, [_ENTRY_KEY % name for name in names])
    except Exception as e:
        pc_logging.debug("Ignoring the cached results of %s: %s" % (hash.name, e))
        return {}
    entries = {}
    for name in names:
        data = found.get(_ENTRY_KEY % name)
        if data:
            entries[name] = bytes(data)
    if entries:
        pc_logging.debug("Using %d cached result(s) of %s" % (len(entries), hash.name))
    return entries


async def store_entries_async(cache, hash: Optional[CacheHash], entries: dict, problems=None) -> int:
    """Store each of 'entries' (bytes by subject name) under 'hash'; how many some tier took.

    Never raises, for the reason 'store_async' gives. An entry no tier takes -
    one too big for every tier - is simply not there next time, and the others
    are. What went wrong, if anything did, is appended to 'problems' for a
    caller that has to say it.
    """
    if cache is None or hash is None or not cache.enabled or not entries:
        return 0
    try:
        saved = await cache.write_data_async(hash, {_ENTRY_KEY % name: data for name, data in entries.items()})
    except Exception as e:
        pc_logging.debug("Failed to store the results of %s: %s" % (hash.name, e))
        if problems is not None:
            problems.append(str(e) or type(e).__name__)
        return 0
    return sum(1 for stored in saved.values() if stored)


def _relocate(value, old: str, new: str):
    """'value' with every string mentioning 'old' mentioning 'new' instead."""
    if isinstance(value, str):
        return value.replace(old, new)
    if isinstance(value, dict):
        return {key: _relocate(item, old, new) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_relocate(item, old, new) for item in value]
    return value


def _directory_files(directory: str) -> list:
    """Every regular file under 'directory', relative to it, in a stable order.

    A run's directory is a record ('partcad.records'), written into by code
    PartCAD does not trust: it is walked, and every file of it read, through no
    link at any step - its own place included, which an implementation in a
    container that has the state directory mounted can replace with a link to
    anywhere on this machine.
    """
    from . import records

    return records.regular_files(directory)


def _limit(cache) -> int:
    """The largest entry any tier of 'cache' would take, or 0 for no limit."""
    return entry_limit(cache)[0]


def entry_limit(cache) -> tuple:
    """'(bytes, setting)': the largest entry any tier of 'cache' takes, and the setting that says so; '(0, None)' for none."""
    limits = [(backend.max_entry_size, getattr(backend, "max_entry_size_setting", None)) for backend in cache.backends]
    if not limits or any(not limit for limit, _setting in limits):
        return 0, None
    return max(limits, key=lambda item: item[0])


def directory_size(directory: str) -> int:
    """How many bytes the regular files under 'directory' hold: what storing it whole would pack."""
    from . import records

    total = 0
    with records.one_wait():
        for relative in _directory_files(directory):
            handle = records.open_file(directory, relative)
            if handle is not None:
                with handle:
                    total += records.size_of(handle)
    return total


def _files_size(files: dict, directory) -> int:
    """How many bytes an entry's files hold, by the file system's say: the roles' files and the directory's."""
    total = directory_size(directory) if directory else 0
    for path in files.values():
        try:
            total += os.lstat(path).st_size
        except OSError:
            pass
    return total


def _pack(result: dict, files: dict, directory: Optional[str], limit: int, only=None, where=None):
    """'(file, size)': the entry, packed into a temporary file in 'where' and read from its start, or '_TooLarge'.

    The caller closes the file, which deletes it. It is a file rather than
    bytes in memory (review R2 of the N re-check): an entry is as large as a
    tier takes, and the daemon that packed it kept the memory.
    """
    if directory:
        result = cast(dict, _relocate(result, str(directory), DIRECTORY_PLACEHOLDER))
    if _ZstdFile is not None:
        packed = tempfile.TemporaryFile(dir=where, prefix=".partcad-pack-")
        try:
            # Compressed as it is written, so that '_BoundedFile' sees the
            # bytes that will be stored as they are made.
            bounded = _BoundedFile(packed, limit)
            # Written to and nothing else, which is all a compressor and a stream ask of a file.
            with _ZstdFile(cast(BinaryIO, bounded), mode="w", level=_ZSTD_LEVEL) as compressed:
                counted = _Counting(compressed)
                with tarfile.open(fileobj=cast(BinaryIO, counted), mode="w|") as tar:
                    _add_members(tar, result, files, directory, only)
            if counted.written <= _readable(bounded.written):
                packed.seek(0)
                return packed, bounded.written
        except BaseException:
            packed.close()
            raise
        # Smaller than the reader would take it back as (review N8): packed
        # again by deflate, which expands no further than that.
        packed.close()
    return _gzipped(result, files, directory, limit, only, where)


def _gzipped(result: dict, files: dict, directory: Optional[str], limit: int, only=None, where=None):
    """'_pack' by gzip: an entry no reader refuses for what it expands into ('_readable')."""
    packed = tempfile.TemporaryFile(dir=where, prefix=".partcad-pack-")
    try:
        bounded = _BoundedFile(packed, limit)
        with gzip.GzipFile(fileobj=bounded, mode="wb", compresslevel=6, mtime=0) as compressed:
            counted = _Counting(compressed)
            with tarfile.open(fileobj=cast(BinaryIO, counted), mode="w|") as tar:
                _add_members(tar, result, files, directory, only)
        if counted.written > _readable(bounded.written):  # pragma: no cover - deflate expands no further
            raise _TooExpansive("this entry would expand past %d bytes" % _readable(bounded.written))
        packed.seek(0)
        return packed, bounded.written
    except BaseException:
        packed.close()
        raise


def _add_members(tar, result: dict, files: dict, directory: Optional[str], only=None) -> None:
    """The members of an entry: the result, the files by role, then the directory's ('only' those named, if given)."""
    encoded = json.dumps(result).encode("utf-8")
    info = tarfile.TarInfo(_RESULT_MEMBER)
    info.size = len(encoded)
    tar.addfile(info, io.BytesIO(encoded))
    from . import records

    for role, path in sorted(files.items()):
        # What code PartCAD ran wrote, read as a regular file through no link -
        # through the directory held that it is in, never by that directory's
        # path ('records.open_written'): a link where it should be, or in the
        # place of a directory PartCAD made for it, is nothing to store.
        handle = records.open_written(path)
        if handle is None:
            raise ValueError("%s is not a regular file reached through no link" % path)
        with handle:
            status = os.fstat(handle.fileno())
            info = tarfile.TarInfo(_FILES_PREFIX + role)
            info.size = status.st_size
            info.mtime = int(status.st_mtime)
            info.mode = stat.S_IMODE(status.st_mode)
            tar.addfile(info, handle)
    if directory:
        with records.one_wait():
            for relative in _directory_files(directory):
                if only is not None and relative not in only:
                    continue
                handle = records.open_file(directory, relative)
                if handle is None:
                    # Gone, or no longer a regular file reached through no link,
                    # since the directory was listed: not this run's to store.
                    continue
                with handle:
                    status = os.fstat(handle.fileno())
                    info = tarfile.TarInfo(_DIRECTORY_PREFIX + relative)
                    info.size = status.st_size
                    info.mtime = int(status.st_mtime)
                    info.mode = stat.S_IMODE(status.st_mode)
                    tar.addfile(info, handle)


def _open_entry(source):
    """What a stored entry - bytes, or a binary file read from its start - decompresses into, told apart by its first bytes."""
    if isinstance(source, (bytes, bytearray, memoryview)):
        source = io.BytesIO(source)
    head = source.read(max(len(_ZSTD_MAGIC), len(_GZIP_MAGIC)))
    source.seek(0)
    if head[: len(_ZSTD_MAGIC)] == _ZSTD_MAGIC:
        if _ZstdFile is None:  # pragma: no cover - see _pack
            raise ValueError("this entry is zstd-compressed, and zstd is not available here")
        return _ZstdFile(source)
    if head[: len(_GZIP_MAGIC)] == _GZIP_MAGIC:
        return gzip.GzipFile(fileobj=source, mode="rb")
    raise ValueError("this entry is neither zstd nor gzip")


def _stored_size(source) -> int:
    """How many bytes a stored entry - bytes, or a binary file - holds."""
    if isinstance(source, (bytes, bytearray, memoryview)):
        return len(source)
    try:
        return os.fstat(source.fileno()).st_size
    except (AttributeError, OSError, io.UnsupportedOperation):
        at = source.tell()
        size = source.seek(0, io.SEEK_END)
        source.seek(at)
        return size


def _safe_relative(name: str) -> Optional[str]:
    """'name' as a path inside the directory it is unpacked into, or None.

    An entry is read from tiers other people may write to, so a member that
    would land outside the directory - absolute, or climbing out with '..' - is
    refused rather than trusted.
    """
    if not name or name.startswith("/") or "\\" in name:
        return None
    normalized = os.path.normpath(name)
    if os.path.isabs(normalized) or normalized == ".." or normalized.startswith(".." + os.sep):
        return None
    return normalized


def _destination(directory: Optional[str], path: str) -> str:
    """Where 'path' is put back, checked before anything is created for it.

    Inside a run's directory ('directory'), a file has to stay inside it once
    links are followed. The member name was already checked by
    '_safe_relative', and that is a check of the name alone: a link already in
    the directory - left by something other than PartCAD, since nothing here
    writes one - would carry a write through it to wherever it points. So the
    directory the file lands in is resolved and held to the run directory, and
    a link where the file itself goes is refused rather than replaced. Raising
    is a miss (see 'restore_async').

    Anywhere else it is the caller's own output path, put back where the
    implementation would have written it: through a link, if one is there.

    Either way a directory where the file goes is refused here, while the entry
    is still being staged: found only once files are being put in place, it
    would leave the ones placed before it.
    """
    if not directory:
        destination = os.path.realpath(path)
    else:
        # Resolved before anything is created: 'realpath' follows the links in
        # the part of the path that exists, and creating the rest first would
        # create it wherever such a link points.
        root = os.path.realpath(directory)
        resolved = os.path.realpath(os.path.dirname(path))
        if os.path.commonpath([root, resolved]) != root:
            raise ValueError("%s leads outside %s" % (path, directory))
        destination = os.path.join(resolved, os.path.basename(path))
        if os.path.islink(destination):
            raise ValueError("%s is a link" % path)
    if os.path.isdir(destination):
        raise ValueError("%s is a directory" % path)
    return destination


class _Staging:
    """The files of one entry, each staged beside where it goes until all of the entry is read.

    An entry is read in one pass, and whether it is a hit is known only at the
    end of it - an entry missing the model is a miss, and nothing of it may be
    put back. Holding every member in memory until then made one entry cost as
    much memory as everything in it, decompressed; so each member is streamed
    to a file of its own instead, a hidden one in the directory it belongs in,
    and the lot are renamed into place once the entry has turned out complete.
    Beside rather than in one staging directory, so that the rename never
    crosses a file system. Whatever goes wrong first, 'discard' removes what
    was staged and every directory made for it.
    """

    def __init__(self) -> None:
        # (member name, staged path, destination), in the order they were read.
        self.staged = []
        self.created = []

    def stage(self, name: str, source, destination: str, mode: int) -> None:
        parent = os.path.dirname(destination)
        self._make_directories(parent)
        # Hidden, and named for what it is, so one left behind by a process
        # that died half way through says so. The name is not shortened from
        # the destination's, so a long one can fail here, which is a miss.
        staged = os.path.join(
            parent, ".%s.%s%s" % (os.path.basename(destination), secrets.token_hex(6), _STAGING_SUFFIX)
        )
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        fd = os.open(staged, flags, mode)
        self.staged.append((name, staged, destination))
        with os.fdopen(fd, "wb") as f:
            shutil.copyfileobj(source, f, _COPY_CHUNK)

    def _make_directories(self, parent: str) -> None:
        missing = []
        current = parent
        while current and not os.path.isdir(current):
            missing.append(current)
            above = os.path.dirname(current)
            if above == current:
                break
            current = above
        if missing:
            os.makedirs(parent, exist_ok=True)
            self.created.extend(missing)

    def place(self, first=()) -> None:
        """Rename everything staged into place: the members named in 'first' in that order, then the rest.

        Touched as it is placed, so the order is also the order of their
        modification times, as it is when a run writes them (see
        'restore_files_async'): a rename keeps the time the file was staged.
        """
        rank = {name: index for index, name in enumerate(first)}
        for _name, staged, destination in sorted(self.staged, key=lambda item: rank.get(item[0], len(rank))):
            os.replace(staged, destination)
            os.utime(destination)
        self.staged = []
        self.created = []

    def discard(self) -> None:
        for _name, staged, _destination in self.staged:
            try:
                os.unlink(staged)
            except OSError:
                pass
        # The deepest first, and only while empty: whatever else is in one now
        # is not ours.
        for directory in sorted(set(self.created), key=len, reverse=True):
            try:
                os.rmdir(directory)
            except OSError:
                pass
        self.staged = []
        self.created = []


class _HeldStaging:
    """'_Staging' for a record held open ('records.Opened'): every file placed relative to its descriptor.

    Never by path: an implementation that left a process behind can swap the
    record's path for a link at any moment, and a path resolved now -
    'realpath' included - is resolved against whatever is there by then. Each
    directory below the record is reached one part at a time through no link,
    made where it is missing, and the file staged and renamed within it.
    Whatever is in the way - a link, a directory where a file goes - makes the
    entry a miss.
    """

    def __init__(self, record) -> None:
        self.record = record
        # (member name, parent descriptor, staged name, final name), in order.
        self.staged = []
        # (descriptor of the directory a directory was made in, its name).
        self.created = []
        self.descriptors = []

    def _parent(self, relative: str):
        parts = relative.split("/")
        at = os.dup(self.record.fd)
        try:
            for part in parts[:-1]:
                try:
                    os.stat(part, dir_fd=at, follow_symlinks=False)
                except FileNotFoundError:
                    os.mkdir(part, 0o755, dir_fd=at)
                    self.created.append((os.dup(at), part))
                below = os.open(part, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | os.O_NOFOLLOW, dir_fd=at)
                os.close(at)
                at = below
        except BaseException:
            os.close(at)
            raise
        self.descriptors.append(at)
        return at, parts[-1]

    def stage(self, name: str, source, relative: str, mode: int) -> None:
        at, final = self._parent(relative)
        try:
            status = os.stat(final, dir_fd=at, follow_symlinks=False)
        except FileNotFoundError:
            status = None
        if status is not None and (stat.S_ISDIR(status.st_mode) or stat.S_ISLNK(status.st_mode)):
            raise ValueError("%s is %s" % (relative, "a directory" if stat.S_ISDIR(status.st_mode) else "a link"))
        staged = ".%s.%s%s" % (final, secrets.token_hex(6), _STAGING_SUFFIX)
        fd = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode, dir_fd=at)
        self.staged.append((name, at, staged, final))
        with os.fdopen(fd, "wb") as f:
            shutil.copyfileobj(source, f, _COPY_CHUNK)

    def place(self, first=()) -> None:
        rank = {name: index for index, name in enumerate(first)}
        for _name, at, staged, final in sorted(self.staged, key=lambda item: rank.get(item[0], len(rank))):
            os.replace(staged, final, src_dir_fd=at, dst_dir_fd=at)
            try:
                os.utime(final, dir_fd=at, follow_symlinks=False)
            except (NotImplementedError, OSError):
                pass
        self.staged = []
        self.created = []

    def discard(self) -> None:
        for _name, at, staged, _final in self.staged:
            try:
                os.unlink(staged, dir_fd=at)
            except OSError:
                pass
        for parent, name in reversed(self.created):
            try:
                os.rmdir(name, dir_fd=parent)
            except OSError:
                pass
        for parent, _name in self.created:
            os.close(parent)
        for at in self.descriptors:
            os.close(at)
        self.staged = []
        self.created = []
        self.descriptors = []


def _held(directory) -> "TypeGuard[Opened]":
    """Whether 'directory' is a record held open through a descriptor ('records.Opened')."""
    from . import records

    return isinstance(directory, records.Opened) and directory.fd is not None


def _held_relative(record, path: str) -> str:
    """'path' as a '/'-separated name inside the held 'record', or raise: a role must be one of its files."""
    relative = _safe_relative(os.path.relpath(path, str(record)).replace(os.sep, "/"))
    if relative is None:
        raise ValueError("%s leads outside %s" % (path, record))
    return relative.replace(os.sep, "/")


def _held_roles(files, known=None) -> dict:
    """'{role: (_HeldStaging, name below it)}' for each role of 'files' whose path is in a directory held now ('records.holder').

    One staging per directory held, shared by its roles ('known' carries those
    made already). 'files' that is a function of the result is answered later.
    """
    from . import records

    if callable(files) or not files:
        return {}
    by_directory = {id(staging.record): staging for staging, _name in (known or {}).values()}
    found = {}
    for role, path in files.items():
        owner, relative = records.holder(path)
        if owner is None or getattr(owner, "fd", None) is None or not relative:
            continue
        staging = by_directory.setdefault(id(owner), _HeldStaging(owner))
        found[role] = (staging, relative)
    return found


def _distinct(through: dict) -> list:
    """The stagings of '_held_roles', each once."""
    seen, stagings = set(), []
    for staging, _name in through.values():
        if id(staging) not in seen:
            seen.add(id(staging))
            stagings.append(staging)
    return stagings


def _unpack(source, files: "_RestoredFiles", directory: Optional[str]) -> Optional[dict]:
    """Put back the entry 'source' - bytes, or a binary file read from its start, a piece at a time - and answer its result."""
    stream = _open_entry(source)
    reader = _BoundedReader(stream, _readable(_stored_size(source)))
    held = _held(directory)
    staging = _HeldStaging(directory) if held else _Staging()
    # A role whose file goes into a directory held now - a record held open, or
    # one PartCAD made with 'records.staging' - is put back through it, never
    # by its path: '(staging, name below it)' by role.
    through = {} if held else _held_roles(files)
    try:
        # Read from and nothing else, which is all a stream asks of a file.
        with stream, tarfile.open(fileobj=cast(BinaryIO, reader), mode="r|") as tar:
            members = iter(tar)
            # The result says where everything after it goes, so it is what
            # '_pack' writes first, as every release has. An entry that starts
            # with anything else was written by something else, and is a miss.
            first = next(members, None)
            if first is None or first.name != _RESULT_MEMBER or not first.isfile():
                return None
            # A regular file, so there is one to read.
            result = json.loads(cast(BinaryIO, tar.extractfile(first)).read().decode("utf-8"))
            if callable(files):
                # Where the files go is decided by what was stored with them
                # (see 'restore_files_async'), and None is the caller
                # dismissing a hit it cannot put back.
                placed = files(result)
                if placed is None:
                    return None
                files = placed
            roles = {_FILES_PREFIX + role: path for role, path in files.items()}
            if not held:
                through.update(_held_roles(files, through))
            found = set()
            for member in members:
                if not member.isfile():
                    continue
                if member.name in roles and member.name[len(_FILES_PREFIX) :] in through:
                    other, relative = through[member.name[len(_FILES_PREFIX) :]]
                    other.stage(member.name, tar.extractfile(member), relative, 0o666 if not directory else 0o644)
                    found.add(member.name)
                    continue
                if member.name in roles:
                    # Named by what the entry says rather than by the caller
                    # alone when there is a directory, so held to it the way a
                    # directory's members are.
                    if held:
                        destination = _held_relative(directory, roles[member.name])
                    else:
                        destination = _destination(directory, roles[member.name])
                    # The modes these were written with before there was any
                    # staging, umask applied: 0o644 in a run's directory, and
                    # what 'open()' gives anywhere else.
                    mode = 0o644 if directory else 0o666
                elif directory and member.name.startswith(_DIRECTORY_PREFIX):
                    relative = _safe_relative(member.name[len(_DIRECTORY_PREFIX) :])
                    if relative is None:
                        return None
                    if held:
                        # Relative to the record held open, never by its path.
                        destination = relative.replace(os.sep, "/")
                    else:
                        destination = _destination(directory, os.path.join(directory, relative))
                    mode = 0o644
                else:
                    continue
                staging.stage(member.name, tar.extractfile(member), destination, mode)
                found.add(member.name)
            # Everything the caller needs has to be there before anything is
            # put back: an entry missing the model is a miss, not half a hit.
            if not found.issuperset(roles):
                return None
        # The caller's files in the caller's order, then the directory's.
        for other in _distinct(through):
            other.place(first=list(roles))
        staging.place(first=list(roles))
    finally:
        for other in _distinct(through):
            other.discard()
        staging.discard()

    if directory:
        result = cast(dict, _relocate(result, DIRECTORY_PLACEHOLDER, str(directory)))
    return result


async def restore_async(
    cache, hash: Optional[CacheHash], files: Optional["_RestoredFiles"] = None, directory: Optional[str] = None
):
    """The stored answer to 'hash', with its files put back, or None on a miss.

    'files' maps each role the caller needs to the path it is to be written to
    - or is a function of the stored result that answers with that mapping, or
    with None to dismiss the hit - and 'directory' is where a run's directory of
    artifacts goes, and what every file put back has to stay inside. Whatever goes
    wrong reading an entry - a tier that cannot be reached, an entry written by
    something else, a file that cannot be written - is a miss: the run happens,
    and that is always a valid answer.
    """
    if cache is None or hash is None or not cache.enabled:
        return None
    try:
        # Read a piece at a time from the file the files tier holds it in
        # (review R2 of the N re-check): read whole, an entry as large as a
        # tier takes grew the daemon by its size each time it was put back.
        source = await cache.open_data_async(hash, ARTIFACT_KEY)
        if source is None:
            return None
        with source:
            result = _unpack(source, files or {}, directory)
    except _TooExpansive:
        # Said where the rule bites (review N8): an entry this release would
        # not have written - an older one's, or another writer's - is made
        # again, and stored as one that is read back.
        pc_logging.warning(
            "The cached answer of %s is not used: it expands past %s times what is stored, the most an entry read "
            "from a cache may, so it is made again" % (hash.name, _MAX_EXPANSION)
        )
        return None
    except Exception as e:
        pc_logging.debug("Ignoring the cached result of %s: %s" % (hash.name, e))
        return None
    if result is not None:
        pc_logging.debug("Using the cached result of %s" % hash.name)
    return result


def _unstored(cache, error: Exception) -> None:
    """Packing an entry failed: said as a tier's refused write is, where it is the file system's ('Cache.unstored')."""
    told = getattr(cache, "unstored", None)
    if callable(told):
        told(error)


async def store_async(
    cache,
    hash: Optional[CacheHash],
    result: dict,
    files: Optional[dict] = None,
    directory: Optional[str] = None,
    essential=None,
) -> Union[bool, str, _NotStored]:
    """Store 'result' and the files it came with under 'hash'.

    'files' maps a role to the file this run wrote for it, and 'directory' is a
    directory whose whole content belongs to the answer. True when some tier
    took the entry. Never raises: a cache that cannot be written is a cache
    that is not used, and the run it was asked to remember has already
    succeeded.

    'essential' names the files of 'directory' the answer cannot be without: an
    entry too large for every tier is then stored again with only those, and
    the result marked as missing the rest ('LEFT_OUT_KEY') - and PARTIAL is
    answered, for the caller to say so; where even those are too large,
    TOO_LARGE, which is false like every answer that stored nothing. An analysis's record is the case: the
    model and the manifest are its answer, and the solver's kept files beside
    them can be far larger than a tier takes; an answer that is too large for
    the cache because of what it keeps for an export is still an answer.
    """
    if cache is None or hash is None or not cache.enabled:
        return False
    limit = _limit(cache)
    where = cache.scratch_dir() if hasattr(cache, "scratch_dir") else None
    # What the files hold is known by asking the file system, before anything
    # is read: an answer whose files are more than 'UNPACKED_MULTIPLE' times
    # the limit is not packed - read, every byte of it - to find that out, on
    # every run that cannot cache it. A sparse file of gigabytes compresses into
    # a file that never fills, so packing it was reading all of it. Below that
    # it is packed, into a file and never into memory, and stored if what it
    # packs to fits (review R2 and E3 of the N re-check): the same for a single
    # file as for a record.
    # A record holding nothing besides what it cannot be without is packed whole,
    # however large its files: there is nothing to leave out (review N8 - an
    # entry stored whole was said to have left out files it never kept).
    whole = essential is not None and directory and not (set(_directory_files(directory)) - set(essential))
    if limit and not whole and _files_size(files or {}, directory) > UNPACKED_MULTIPLE * limit:
        if essential is None or not directory:
            pc_logging.debug("The result of %s is larger than any cache tier takes" % hash.name)
            return False
        try:
            packed = _pack({**result, LEFT_OUT_KEY: True}, files or {}, directory, limit, set(essential), where)
        except _TooLarge:
            pc_logging.debug("The essential part of the result of %s is larger than any cache tier takes" % hash.name)
            return TOO_LARGE
        except Exception as e:
            pc_logging.debug("The essential part of the result of %s cannot be cached either: %s" % (hash.name, e))
            _unstored(cache, e)
            return False
        stored = PARTIAL
    else:
        try:
            packed = _pack(result, files or {}, directory, limit, None, where)
            stored = True
        except _TooLarge:
            if essential is None or not directory:
                pc_logging.debug("The result of %s is larger than any cache tier takes" % hash.name)
                return False
            try:
                packed = _pack({**result, LEFT_OUT_KEY: True}, files or {}, directory, limit, set(essential), where)
                stored = PARTIAL
            except _TooLarge:
                pc_logging.debug(
                    "The essential part of the result of %s is larger than any cache tier takes" % hash.name
                )
                return TOO_LARGE
            except Exception as e:
                pc_logging.debug("The essential part of the result of %s cannot be cached either: %s" % (hash.name, e))
                _unstored(cache, e)
                return False
        except Exception as e:
            pc_logging.debug("Failed to pack the result of %s for the cache: %s" % (hash.name, e))
            _unstored(cache, e)
            return False
    entry, size = packed
    with entry:
        # Packed through the descriptor of a record held open ('records.Opened'),
        # whatever its path names by now; one whose path no longer names it was
        # swapped, and nothing of that run is cached.
        if _held(directory) and not directory.still_there():
            pc_logging.debug("Not caching the result of %s: its record was replaced while it was read" % hash.name)
            return False
        # Copied into the tier from the file it was packed into, a piece at a
        # time (review R2 of the N re-check), never held whole here.
        saved = await cache.write_file_async(hash, ARTIFACT_KEY, entry, size)
    return stored if saved else False


# What a stored output file's entry says about the names of its files (see
# 'files_layout'), kept beside the implementation's own result and taken off it
# again on the way back.
_LAYOUT = "__files_layout__"
# The role the file a caller asked for is stored under; the others are
# '_OTHER_ROLE' and their position in the layout.
_OUTPUT_ROLE = "output"
_OTHER_ROLE = "other-%d"


def _boundary(path: str, at: int) -> bool:
    """Whether 'path' can be cut at 'at' into a prefix and a suffix of its own.

    At its end; before something that is not a letter or a digit - the '.' of an
    extension, the '_' of 'logo_meshes'; or after a separator. Never inside a
    word, which is what keeps 'abc.jpg' and 'abc.jpeg' from sharing 'abc.jp'.
    """
    return at == len(path) or not path[at].isalnum() or path[at - 1] in (os.sep, "/")


def _slashed(name: str) -> str:
    return name.replace(os.sep, "/")


def files_layout(path: str, written=()) -> Optional[dict]:
    """How the files one run wrote are named after the path it was asked for, or None.

    'written' is what the implementation said it wrote ('output.FILES_KEY'):
    paths relative to the directory of 'path', or absolute ones, with 'path'
    itself allowed among them. The answer is the longest prefix they all share
    that ends between two words ('_boundary'), and what each of them adds to it:

        logo.urdf + logo_meshes/bolt.stl  ->  ".urdf"     + ["_meshes/bolt.stl"]
        cube.gltf + cube.bin              ->  ".gltf"     + [".bin"]
        bracket.svg                       ->  ""          + []

    And whether the files name each other ('linked': one of them holds another
    one's name, which a rename would leave pointing at nothing), or name the
    directory they are in ('anchored': a move would). Searched for rather than
    declared, because the implementation knows what it wrote and not what a
    cache does with it.

    None - not cached - for a file outside the directory of 'path', or one that
    is not a regular file: neither could be put back.
    """
    path = os.path.abspath(path)
    directory = os.path.dirname(path)
    others = set()
    for name in written:
        other = os.path.normpath(os.path.join(directory, str(name)))
        if other == path:
            continue
        if os.path.commonpath([directory, other]) != directory or not os.path.isfile(other) or os.path.islink(other):
            return None
        others.add(other)
    others = sorted(others)
    paths = [path] + others

    cut = len(os.path.commonprefix(paths))
    while not all(_boundary(candidate, cut) for candidate in paths):
        cut -= 1
    prefix = path[:cut]
    layout = {
        "suffix": _slashed(path[cut:]),
        "others": [_slashed(other[cut:]) for other in others],
        "stem": prefix[len(directory) + 1 :] if len(prefix) > len(directory) else "",
        "linked": False,
    }
    if others:
        # What a rename changes is the stem, and what it changes it in is the
        # first name each suffix makes of it - 'logo_meshes', 'cube.bin' - so
        # that is what a file naming another holds, however it goes on.
        names = {
            candidate: (layout["stem"] + _slashed(candidate[cut:]).split("/")[0]).encode("utf-8") for candidate in paths
        }
        anchor = directory.encode("utf-8")
        from . import records

        for candidate in paths:
            content = records.read_written(candidate)
            if content is None:
                return None
            # Not the name it is under itself: two meshes in 'logo_meshes/'
            # reach each other as 'bone.stl', which no rename changes.
            if layout["stem"] and any(
                names[other] in content for other in paths if other != candidate and names[other] != names[candidate]
            ):
                layout["linked"] = True
            if anchor in content:
                layout["anchored"] = directory
    return layout


def placed_files(layout: dict, path: str) -> Optional[list]:
    """Where the files of 'layout' go when 'path' is asked for: that path first, or None.

    The suffix the path was stored under is compared in any case - 'XYZ.JPG'
    is the file 'abc.jpg' was - and what is in front of it is the prefix the
    other files are named with. None is a hit that cannot be put back: a path
    ending in another suffix, a rename of files that name each other, a move of
    files that name their directory, or a name that would land outside the
    directory of 'path' (an entry is read from tiers others may write to).
    """
    path = os.path.abspath(path)
    directory = os.path.dirname(path)
    suffix = str(layout.get("suffix", ""))
    native = suffix.replace("/", os.sep)
    if not path.lower().endswith(native.lower()):
        return None
    prefix = path[: len(path) - len(native)]
    stem = prefix[len(directory) + 1 :] if len(prefix) > len(directory) else ""
    if layout.get("linked") and stem != layout.get("stem"):
        return None
    if layout.get("anchored") and directory != layout["anchored"]:
        return None
    placed = [path]
    for other in layout.get("others") or []:
        other = str(other)
        if not other or "\\" in other or ".." in other.split("/"):
            return None
        target = os.path.normpath(prefix + other.replace("/", os.sep))
        if os.path.commonpath([directory, target]) != directory or target == directory:
            return None
        placed.append(target)
    return placed


async def restore_files_async(cache, hash: Optional[CacheHash], path: str) -> Optional[dict]:
    """The stored answer to 'hash', with its files put back named after 'path', or None.

    The read half of 'store_files_async'. A hit that 'placed_files' cannot put
    back under 'path' is dismissed - reported, and a miss - rather than written
    under names nothing would look for.
    """
    if hash is None:
        return None
    path = os.path.abspath(path)

    def place(stored):
        layout = stored.get(_LAYOUT)
        targets = placed_files(layout, path) if isinstance(layout, dict) else None
        if targets is None:
            pc_logging.debug(
                "The cached result of %s cannot be put back as %s, so it is produced again"
                % (hash.name, os.path.basename(path))
            )
            return None
        # The others first and the file asked for last, which is the order a
        # run writes them in when they are an exporter's meshes and the file
        # naming them: a reader that takes the newest file it finds (the IDE's
        # "render to a file") takes the one it asked for.
        roles = {_OTHER_ROLE % index: target for index, target in enumerate(targets[1:])}
        roles[_OUTPUT_ROLE] = targets[0]
        return roles

    result = await restore_async(cache, hash, files=place, directory=os.path.dirname(path))
    if result is None:
        return None
    return {key: value for key, value in result.items() if key != _LAYOUT}


async def store_files_async(
    cache, hash: Optional[CacheHash], result: dict, path: str, written
) -> Union[bool, str, _NotStored]:
    """Store 'result' and the files a run wrote for 'path' under 'hash'.

    'written' is what the implementation said it wrote besides 'path' (see
    'files_layout'); the names are remembered as suffixes of a prefix they share
    with it, so that 'restore_files_async' can name them after the next path.
    False, and nothing stored, when the files cannot be put back that way.
    """
    if cache is None or hash is None or not cache.enabled:
        return False
    path = os.path.abspath(path)
    try:
        layout = files_layout(path, written)
    except OSError as e:
        pc_logging.debug("The files of %s could not be read for the cache: %s" % (hash.name, e))
        return False
    if layout is None:
        pc_logging.debug("The files of %s are not all beside %s, so it is not cached" % (hash.name, path))
        return False
    targets = placed_files(layout, path)
    if targets is None:
        return False
    files = {_OTHER_ROLE % index: target for index, target in enumerate(targets[1:])}
    files[_OUTPUT_ROLE] = targets[0]
    return await store_async(cache, hash, dict(result, **{_LAYOUT: layout}), files=files)
