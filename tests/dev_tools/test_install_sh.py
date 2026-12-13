#
# PartCAD, 2026
#
# Licensed under Apache License, Version 2.0.
#
"""`install.sh` and the internal state directory.

The installer can be told where PartCAD keeps its state (`--internal-state-dir`,
or `PARTCAD_INTERNAL_STATE_DIR`), and has that saved by the `pc` it has just
installed -- never by one it finds on PATH, which can be another installation of
another release. Without the option it leaves the configuration alone and says
where the state goes and how much room there is. `--uninstall` stops the daemons
in the directory it is told about, and says that directory was kept.

None of that is visible in a successful run of the real bundle unless somebody
reads the transcript, so these run the script itself against a release of one
fake bundle served from a `file://` URL, whose `pc` writes down how it was
called.
"""

import hashlib
import io
import os
import pathlib
import shutil
import subprocess
import tarfile

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
INSTALL_SH = REPO_ROOT / "install.sh"

VERSION = "9.9.9"
PLATFORM = "ubuntu-22.04-x86_64"

# Stands in for the bundle's `pc`: records each call -- the executable and its
# arguments -- and answers the two commands the installer asks of it. The state
# directory it reports is the global --internal-state-dir when it is given one,
# as the real one does, and FAKE_PC_STATE_DIR otherwise.
FAKE_PC = """#!/bin/sh
printf '%s %s\\n' "$0" "$*" >>"${FAKE_PC_LOG}"
state="${FAKE_PC_STATE_DIR}"
if [ "$1" = "--internal-state-dir" ]; then
  state="$2"
fi
case "$*" in
*"system get internal-state-dir"*)
  echo "INFO: not a path"
  echo "${state}"
  ;;
*"system set internal-state-dir"*)
  if [ -n "${FAKE_PC_SET_FAILS:-}" ]; then
    echo "error: ${FAKE_PC_SET_FAILS}" >&2
    exit 1
  fi
  ;;
esac
exit 0
"""

pytestmark = [
    pytest.mark.skipif(os.name == "nt", reason="install.sh is a POSIX installer; Windows has its own"),
    pytest.mark.skipif(
        not (shutil.which("curl") or shutil.which("wget")), reason="install.sh downloads with curl or wget"
    ),
    pytest.mark.skipif(not shutil.which("xz"), reason="GNU tar unpacks the bundle's .tar.xz with xz"),
]


def _add(archive, name, content, mode):
    data = content.encode()
    info = tarfile.TarInfo(name)
    info.size = len(data)
    info.mode = mode
    archive.addfile(info, io.BytesIO(data))


@pytest.fixture
def release(tmp_path):
    """A directory holding one release of a fake bundle, as `--base-url` takes it."""
    directory = tmp_path / "release"
    directory.mkdir()
    name = f"partcad-{VERSION}-{PLATFORM}.tar.xz"
    with tarfile.open(directory / name, "w:xz") as archive:
        info = tarfile.TarInfo("partcad")
        info.type = tarfile.DIRTYPE
        info.mode = 0o755
        archive.addfile(info)
        _add(archive, "partcad/pc", FAKE_PC, 0o755)
        _add(archive, "partcad/partcad", FAKE_PC, 0o755)
    digest = hashlib.sha256((directory / name).read_bytes()).hexdigest()
    (directory / f"{name}.sha256").write_text(f"{digest}  {name}\n")
    return directory


class Installer:
    def __init__(self, tmp_path, release):
        self.home = tmp_path / "home"
        self.home.mkdir()
        self.work = tmp_path / "work"
        self.work.mkdir()
        self.install_dir = tmp_path / "install"
        self.bin_dir = tmp_path / "bin"
        self.fake_bin = tmp_path / "fake-bin"
        self.fake_bin.mkdir()
        self.log = tmp_path / "pc.log"
        self.reported = tmp_path / "configured-state"
        self.release = release
        self.env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("PARTCAD_", "PC_", "XDG_")) and key != "HOME"
        }
        self.env.update(
            {
                "HOME": str(self.home),
                "PATH": f"{self.fake_bin}{os.pathsep}{os.environ.get('PATH', '')}",
                "FAKE_PC_LOG": str(self.log),
                "FAKE_PC_STATE_DIR": str(self.reported),
            }
        )

    def run(self, *args, **env):
        return subprocess.run(
            [
                "sh",
                str(INSTALL_SH),
                "--version",
                VERSION,
                "--platform",
                PLATFORM,
                "--base-url",
                self.release.as_uri(),
                "--install-dir",
                str(self.install_dir),
                "--bin-dir",
                str(self.bin_dir),
                *args,
            ],
            cwd=self.work,
            env={**self.env, **env},
            capture_output=True,
            text=True,
            timeout=120,
        )

    def calls(self):
        """Each call of a fake `pc`: the executable, and its arguments as one string."""
        if not self.log.exists():
            return []
        return [tuple(line.split(" ", 1)) for line in self.log.read_text().splitlines()]

    def low_on_space(self):
        """Puts a `df` first on PATH that reports 1 GB free on every filesystem."""
        df = self.fake_bin / "df"
        df.write_text(
            "#!/bin/sh\n"
            "echo 'Filesystem 1024-blocks Used Available Capacity Mounted on'\n"
            "echo '/dev/fake 2097152 1048576 1048576 50% /'\n"
        )
        df.chmod(0o755)


@pytest.fixture
def installer(tmp_path, release):
    return Installer(tmp_path, release)


def _installed_pc(installer):
    return str(installer.install_dir / VERSION / "pc")


def test_a_relative_state_dir_is_set_absolute_with_the_installed_pc(installer):
    result = installer.run("--internal-state-dir", "data/partcad")
    assert result.returncode == 0, result.stderr

    wanted = str(installer.work / "data" / "partcad")
    sets = [call for call in installer.calls() if "system set" in call[1]]
    assert sets == [(_installed_pc(installer), f"--no-ansi system set internal-state-dir {wanted}")]


def test_a_leading_tilde_is_the_home_directory(installer):
    result = installer.run("--internal-state-dir", "~/big-disk/partcad")
    assert result.returncode == 0, result.stderr

    wanted = str(installer.home / "big-disk" / "partcad")
    assert (_installed_pc(installer), f"--no-ansi system set internal-state-dir {wanted}") in installer.calls()


def test_the_environment_variable_is_the_option(installer, tmp_path):
    wanted = tmp_path / "from-env"
    result = installer.run(PARTCAD_INTERNAL_STATE_DIR=str(wanted))
    assert result.returncode == 0, result.stderr

    assert (_installed_pc(installer), f"--no-ansi system set internal-state-dir {wanted}") in installer.calls()


def test_a_state_dir_that_cannot_be_set_fails_the_install(installer, tmp_path):
    result = installer.run("--internal-state-dir", str(tmp_path / "x"), FAKE_PC_SET_FAILS="not writable")

    assert result.returncode != 0
    assert "not writable" in result.stderr
    assert "could not be made" in result.stderr


def test_without_the_option_the_configuration_is_left_alone_and_reported(installer):
    result = installer.run()
    assert result.returncode == 0, result.stderr

    assert not [call for call in installer.calls() if "system set" in call[1]]
    assert f"keeps its sandboxes, caches and git clones in {installer.reported}." in result.stdout
    assert "GB free" in result.stdout


def test_little_free_space_is_a_warning_naming_the_way_out(installer):
    installer.low_on_space()
    result = installer.run()
    assert result.returncode == 0, result.stderr

    assert "That filesystem has 1 GB free." in result.stdout
    assert "less than 5 GB" in result.stderr
    assert "--internal-state-dir <dir>" in result.stderr
    assert "pc system set internal-state-dir <dir>" in result.stderr


def test_a_state_dir_just_set_is_not_warned_about_twice(installer, tmp_path):
    # `pc system set internal-state-dir` warns about the space itself.
    installer.low_on_space()
    result = installer.run("--internal-state-dir", str(tmp_path / "small"))
    assert result.returncode == 0, result.stderr

    assert "less than 5 GB" not in result.stderr


def test_an_older_pc_without_the_command_is_not_an_error(installer):
    # A release older than `pc system get internal-state-dir` prints usage to
    # stderr and nothing on stdout; the installer then has nothing to report.
    result = installer.run(FAKE_PC_STATE_DIR="")
    assert result.returncode == 0, result.stderr

    assert "keeps its sandboxes" not in result.stdout


def test_uninstall_stops_the_daemons_in_the_state_dir_it_is_told_about(installer, tmp_path):
    assert installer.run().returncode == 0
    installer.log.unlink()

    state = tmp_path / "elsewhere"
    result = installer.run("--uninstall", "--internal-state-dir", str(state))
    assert result.returncode == 0, result.stderr

    assert (
        _installed_pc(installer),
        f"--internal-state-dir {state} --no-ansi daemon stop --all",
    ) in installer.calls()
    assert f"Its caches in {state} and its configuration" in result.stdout
    assert not (installer.install_dir / VERSION).exists()


def test_uninstall_names_the_configured_state_dir(installer):
    assert installer.run().returncode == 0

    result = installer.run("--uninstall")
    assert result.returncode == 0, result.stderr

    assert (_installed_pc(installer), "--no-ansi daemon stop --all") in installer.calls()
    assert f"Its caches in {installer.reported} and its configuration" in result.stdout


def test_uninstall_says_home_when_the_state_is_there(installer):
    assert installer.run().returncode == 0

    result = installer.run("--uninstall", FAKE_PC_STATE_DIR=str(installer.home / ".partcad"))
    assert result.returncode == 0, result.stderr

    assert "Its caches and configuration in ~/.partcad were kept" in result.stdout
