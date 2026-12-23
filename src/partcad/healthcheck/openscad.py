"""OpenSCAD: where PartCAD finds the executable, and the check that reports it.

The resolution helpers below (``find_executable`` and friends) are the single
place that decides which OpenSCAD PartCAD runs. The standalone bundle carries
its own OpenSCAD and that copy is preferred over anything installed on the host,
so the bundle behaves the same on every machine rather than depending on
whatever version a host happens to have; everywhere else -- the wheels, a source
checkout -- there is no bundled copy and this falls back to the host's, exactly
as before. Every bundle carries OpenSCAD except the Linux arm64 one, which has
none to carry: upstream builds no current arm64 snapshot. Every bundle that does
carry one carries the same version, so a ``.scad`` part renders the same
wherever ``pc`` runs; see ``dev-tools/pyinstaller/build.sh`` for why that shared
version is a development snapshot rather than a release, and for the expiry that
comes with it.
"""

import hashlib
import os
import platform
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

if platform.system() == "Windows":
    import winreg

from partcad.healthcheck.tests import HealthCheckReport, HealthCheckTest
from partcad_utils.logging import logging as pc_logging
from partcad_utils.user_config import UserConfig, user_config


# Where the bundle keeps OpenSCAD, relative to the directory holding the frozen
# interpreter (``build.sh`` copies it there).
#
# Linux ships the contents of the upstream AppImage, whose ``AppRun`` launcher
# sets up the library paths its Qt build needs -- the OpenSCAD binary beside it
# is not meant to be run directly. ``AppRun`` resolves those paths relative to
# its own location, so it must be invoked by its real path rather than through a
# symlink placed on PATH.
#
# Windows ships the upstream portable build, a single statically linked
# executable with no libraries of its own.
#
# macOS ships the ``OpenSCAD.app`` out of the upstream ``.dmg``, entire. The
# binary within it resolves its Qt frameworks through
# ``@executable_path/../Frameworks``, so it is the surrounding bundle that makes
# it runnable -- the same reason Linux keeps the whole AppImage tree. This is the
# path Homebrew's cask links onto PATH as ``openscad``, and ``build.sh`` asserts
# the same one after staging.
def bundled_subpath(os_name: str, platform_name: str) -> "tuple[str, ...]":
    """Return the payload's path within a bundle for the platform named.

    A function rather than three inline branches so that the two platforms this
    process is not running on can still be asserted -- the layout is a fact about
    an artifact built elsewhere, and a wrong one is only discovered by a user
    whose bundle cannot find its OpenSCAD.
    """
    if os_name == "nt":
        return ("openscad", "openscad.exe")
    if platform_name == "darwin":
        return ("openscad", "OpenSCAD.app", "Contents", "MacOS", "OpenSCAD")
    return ("openscad", "AppRun")


BUNDLED_SUBPATH = bundled_subpath(os.name, sys.platform)


def find_bundled_executable() -> "str | None":
    """Return the OpenSCAD shipped inside the standalone bundle, or None.

    Returns None whenever PartCAD is not running from a bundle, and also when it
    is running from a bundle built without OpenSCAD (Linux arm64, or a bundle
    built by hand without staging the payload).
    """
    if not getattr(sys, "frozen", False):
        return None

    # PyInstaller points ``sys._MEIPASS`` at the directory it unpacked the
    # bundle into, which is where the payload lives.
    bundle_dir = getattr(sys, "_MEIPASS", None)
    if not bundle_dir:
        return None

    path = os.path.join(bundle_dir, *BUNDLED_SUBPATH)
    if os.path.isfile(path) and os.access(path, os.X_OK):
        return path
    return None


def find_executable(ignore_bundled: bool = False) -> "str | None":
    """Return the OpenSCAD executable to run, or None if there is none.

    The bundled copy first, the host's (on PATH) second. ``ignore_bundled``
    skips the bundled copy so the host's is used even inside a bundle -- the
    opt-out for a user who wants a newer OpenSCAD than the one pinned into the
    bundle (see ``user_config.ignore_bundled_openscad``).
    """
    if not ignore_bundled:
        bundled = find_bundled_executable()
        if bundled is not None:
            return bundled
    return shutil.which("openscad")


class OpenSCADCheck(HealthCheckTest):
    def __init__(self):
        super().__init__("OpenSCAD", ["openscad"], "Check the availability of an OpenSCAD executable.")

    def auto_fixable(self) -> bool:
        return True

    def is_applicable(self) -> bool:
        return False

    def test(self) -> HealthCheckReport:
        # The same resolution the rest of PartCAD uses, honouring the opt-out,
        # so that a standalone bundle carrying its own OpenSCAD passes this check
        # on a host that has none, and does not offer to install one it will not
        # use -- while a user who set ignore_bundled_openscad is told the truth
        # about the host's OpenSCAD, which is the one they will actually get.
        if find_executable(ignore_bundled=user_config.ignore_bundled_openscad) is None:
            self.findings.append("OpenSCAD executable not found, neither bundled nor in PATH")
        return HealthCheckReport(self.name, self.findings)


class LinuxOpenSCADCheck(OpenSCADCheck):
    def __init__(self):
        super().__init__()

    def is_applicable(self) -> bool:
        return platform.system() == "Linux"

    def fix(self) -> bool:
        """Attempt to install OpenSCAD on linux using apt-get"""
        try:
            pc_logging.info("Updating apt package index...")

            result = subprocess.run(["sudo", "apt-get", "update"], check=True, capture_output=True)

            if result.returncode != 0:
                pc_logging.error("OpenSCAD installation failed.")
                pc_logging.debug(result.stderr)
                return False

        except subprocess.CalledProcessError as e:
            pc_logging.error("Failed to update apt package index.")
            pc_logging.debug(e)
        except Exception:
            pc_logging.exception("Unexpected error during 'apt-get update'")
            return False

        try:
            pc_logging.info("Installing OpenSCAD...")
            result = subprocess.run(["sudo", "apt-get", "install", "-y", "openscad"], check=True, capture_output=True)

            if result.returncode != 0:
                pc_logging.error("OpenSCAD installation failed.")
                pc_logging.debug(result.stderr)
                return False

            pc_logging.info("OpenSCAD installation completed successfully.")
            return True
        except subprocess.CalledProcessError as e:
            pc_logging.error("OpenSCAD installation failed.")
            pc_logging.debug(e)
        except Exception:
            pc_logging.exception("Unexpected error during OpenSCAD installation.")

        return False


class MacOpenSCADCheck(OpenSCADCheck):
    def __init__(self):
        super().__init__()

    def is_applicable(self) -> bool:
        return platform.system().lower() == "darwin"

    def fix(self) -> bool:
        """Attempt to install OpenSCAD using Homebrew.

        The snapshot cask rather than the release one: Homebrew disabled
        ``openscad`` on 2026-09-01 because the pinned 2021.01 release does not
        pass the macOS Gatekeeper check, so ``brew install openscad`` cannot
        succeed on any machine any more. 2021.01 is also x86_64 only, so on
        Apple Silicon it was the wrong build to reach for even while it
        installed. ``dev-tools/pyinstaller/build.sh`` carries that same snapshot
        into every bundle, for both of those reasons.

        This is the wheel's path to an OpenSCAD, and it needs Homebrew. A
        standalone bundle does not come here at all: it carries its own copy,
        which ``test()`` above resolves first, so the check passes and never
        offers this fix.
        """
        # Homebrew is not on every Mac, and this used to find that out by
        # execing it: `subprocess.run(["brew", ...])` raises `FileNotFoundError`
        # rather than returning non-zero, that is not a
        # `subprocess.CalledProcessError`, and the `except` below did not catch
        # it. The exception left `fix`, left `run_healthchecks`, and reached the
        # user as a PyInstaller traceback -- taking every *later* fix with it, so
        # `pc healthcheck --fix` on a Mac without Homebrew repaired nothing at
        # all, not even the stale git locks it knows how to clear.
        #
        # Asked rather than caught, so the answer is a sentence about what to do
        # instead: an auto-fix that cannot run is a normal outcome here, not an
        # error.
        if shutil.which("brew") is None:
            pc_logging.error(
                "Cannot install OpenSCAD automatically: Homebrew is not installed. "
                "Install OpenSCAD yourself (https://openscad.org/downloads.html), or install "
                "Homebrew and run 'brew install --cask openscad@snapshot'."
            )
            return False

        env = os.environ.copy()
        env["HOMEBREW_NO_AUTO_UPDATE"] = "1"

        install_cmd = ["brew", "install", "--cask", "openscad@snapshot"]
        cache_dir = Path.home() / "Library" / "Caches" / "Homebrew" / "downloads"

        try:
            pc_logging.info("Attempting to install OpenSCAD via Homebrew...")
            if cache_dir.exists():
                for file in cache_dir.glob("*openscad*.dmg"):
                    try:
                        file.unlink(missing_ok=True)
                        pc_logging.debug(f"Deleted cached file: {file}")
                    except Exception as unlink_error:
                        pc_logging.warning(f"Could not delete {file}: {unlink_error}")

            result = subprocess.run(install_cmd, check=True, env=env, capture_output=True)

            if result.returncode != 0:
                pc_logging.error("OpenSCAD installation failed.")
                pc_logging.debug(result.stderr)
                return False

            return True
        except subprocess.CalledProcessError as error:
            pc_logging.error("OpenSCAD installation failed.")
            pc_logging.debug(error)
        except OSError as error:
            # Homebrew disappearing between the check above and the exec, or
            # being there and not executable. The Linux fixer already ends in a
            # catch-all for the same reason.
            pc_logging.error("OpenSCAD installation failed: could not run Homebrew.")
            pc_logging.debug(error)
        return False


class WindowsOpenSCADCheck(OpenSCADCheck):
    """Install OpenSCAD for a Windows host that has none.

    Deliberately still the 2021.01 *release*, where the standalone bundle carries
    a development snapshot: this installs onto a user's machine, and a stable
    release is the right thing to put there. The two are pinned separately and
    they do not have to agree -- this is the wheel's path to an OpenSCAD, and a
    bundle never reaches it, because it carries its own and ``test()`` resolves
    that one first. It used to be the same version as the bundle's only because
    the bundle was on the release too.
    """

    def __init__(self):
        super().__init__()
        self.installation_path = os.path.join(UserConfig.get_config_dir(), "OpenSCAD")
        self.openscad_zip_url = "https://files.openscad.org/OpenSCAD-2021.01-x86-64.zip"
        self.openscad_zip_sha256_url = f"{self.openscad_zip_url}.sha256"
        self.openscad_zip_path = os.path.join(UserConfig.get_config_dir(), "openscad.zip")
        self.openscad_zip_sha256_path = os.path.join(UserConfig.get_config_dir(), "openscad.zip.sha256")

    @property
    def executable_path(self):
        return os.path.join(self.installation_path, "openscad-2021.01")

    def is_applicable(self) -> bool:
        return platform.system() == "Windows"

    @staticmethod
    def add_to_user_path(dir_path: str):
        """Add the given directory to the user's PATH environment variable (permanently)."""
        try:
            resolved_path = Path(dir_path).resolve(strict=True)
            if not resolved_path.is_dir():
                pc_logging.error(f"Provided path exists but is not a directory: {resolved_path}")
                return
        except FileNotFoundError:
            pc_logging.error(f"Directory does not exist: {dir_path}")
            return
        except Exception as e:
            pc_logging.exception(f"Failed to resolve path '{dir_path}': {e}")
            return

        try:
            with winreg.OpenKey(  # pyright: ignore[reportAttributeAccessIssue]
                winreg.HKEY_CURRENT_USER,  # pyright: ignore[reportAttributeAccessIssue]
                "Environment",
                0,
                winreg.KEY_ALL_ACCESS,  # pyright: ignore[reportAttributeAccessIssue]
            ) as key:
                try:
                    current_path, _ = winreg.QueryValueEx(key, "PATH")  # pyright: ignore[reportAttributeAccessIssue]
                except FileNotFoundError:
                    current_path = ""

                paths = current_path.split(";") if current_path else []
                resolved_str = str(resolved_path)
                if resolved_str not in paths:
                    new_path = ";".join(paths + [resolved_str])
                    winreg.SetValueEx(  # pyright: ignore[reportAttributeAccessIssue]
                        key, "PATH", 0, winreg.REG_EXPAND_SZ, new_path  # pyright: ignore[reportAttributeAccessIssue]
                    )
                    pc_logging.info(f"Added '{resolved_str}' to user PATH.")
                    pc_logging.info(
                        "You may need to restart your PowerShell session or log out and back in for changes to take effect."
                    )
                else:
                    pc_logging.info(f"'{resolved_str}' is already in the user PATH. No changes made.")
                return True
        except PermissionError:
            pc_logging.error("Permission denied while accessing the Windows Registry. Try running as administrator.")
        except OSError as e:
            pc_logging.exception(f"Failed to modify PATH in registry: {e}")
        except Exception as e:
            pc_logging.exception(f"Unexpected error occurred: {e}")

        return False

    def fix(self) -> bool:
        pc_logging.info(f"Downloading OpenSCAD in '{self.installation_path}'...")
        try:
            urllib.request.urlretrieve(self.openscad_zip_url, self.openscad_zip_path)
            urllib.request.urlretrieve(self.openscad_zip_sha256_url, self.openscad_zip_sha256_path)
        except urllib.error.URLError as e:
            pc_logging.error("Failed to download OpenSCAD.")
            pc_logging.debug(str(e))
            return False

        # Read expected checksum
        try:
            with open(self.openscad_zip_sha256_path, "r", encoding="utf-8") as f:
                expected = f.read().strip().split()[0]
        except FileNotFoundError:
            pc_logging.error(f"SHA256 checksum file '{self.openscad_zip_sha256_path}' not found")
            return False
        except Exception as e:
            pc_logging.error("Error reading SHA256 checksum file.")
            pc_logging.debug(str(e))
            return False

        # Compute actual checksum
        try:
            h = hashlib.sha256()
            with open(self.openscad_zip_path, "rb") as f:
                for chunk in iter(lambda: f.read(8192), b""):
                    h.update(chunk)
            actual = h.hexdigest()
        except Exception as e:
            pc_logging.error("Error computing SHA256 checksum")
            pc_logging.debug(str(e))
            return False

        if actual != expected:
            pc_logging.error(f"SHA256 mismatch: expected {expected}, got {actual}")
            return False

        # unpack
        try:
            with zipfile.ZipFile(self.openscad_zip_path, "r") as z:
                z.extractall(self.installation_path)
        except zipfile.BadZipfile as e:
            pc_logging.error("Failed to unpack OpenSCAD package.")
            pc_logging.debug(str(e))
            return False
        except Exception as e:
            pc_logging.error("Error unpacking OpenSCAD package.")
            pc_logging.debug(str(e))
            return False

        pc_logging.info(f"OpenSCAD installed to '{self.installation_path}'")
        # The archive unpacks into a folder of its own, openscad-2021.01, so
        # that folder, not the one it was unpacked into, holds openscad.exe.
        success = self.add_to_user_path(self.executable_path)
        if not success:
            pc_logging.warning(f"Please add '{self.executable_path}' to your PATH to use OpenSCAD.")
        return True
