import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile

from .logger import log


def dependency_paths(
    build_dir: Path, root: Path, compiler: str, compile_flags: list[str],
    packages: list[str], triplet: str | None,
    *, host_triplet: str | None = None,
) -> tuple[Path, str, str]:
    if not all(isinstance(package, str) and re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", package)
               for package in packages):
        log.error("vcpkg_packages must contain vcpkg package names such as boost-json")

    if triplet is None:
        try:
            target = subprocess.run(
                [compiler, *compile_flags, "-dumpmachine"], cwd=root,
                capture_output=True, text=True, check=True,
            ).stdout.strip().lower()
        except (OSError, subprocess.CalledProcessError) as error:
            log.error(f"Could not determine the compiler target: {error}. Set vcpkg_triplet explicitly.")

        architecture = {
            "x86_64": "x64", "i386": "x86", "i486": "x86",
            "i586": "x86", "i686": "x86", "aarch64": "arm64", "arm64": "arm64",
        }.get(target.split("-")[0])
        if target.endswith("-windows-msvc") or target.endswith("-pc-win32"):
            system = "windows"
        elif "-linux-" in target:
            system = "linux"
        elif "-apple-darwin" in target:
            system = "osx"
        else:
            system = None
        if architecture is None or system is None:
            log.error(f"No default vcpkg triplet for {target}. Set vcpkg_triplet explicitly.")
        triplet = f"{architecture}-{system}"

    if not isinstance(triplet, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", triplet):
        log.error(f"Invalid vcpkg triplet: {triplet}")

    if host_triplet is not None and (
        not isinstance(host_triplet, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", host_triplet)
    ):
        log.error(f"Invalid vcpkg host triplet: {host_triplet}")

    manifest = json.dumps({"dependencies": sorted(set(packages))}, indent=2) + "\n"
    cache_input = manifest
    if host_triplet != triplet:
        # Existing installs used the target triplet for the host.
        cache_host = ["explicit", host_triplet] if host_triplet is not None else [
            "vcpkg-default", os.environ.get("VCPKG_DEFAULT_HOST_TRIPLET"), platform.system(), platform.machine(),
        ]
        cache_input += json.dumps(cache_host)
    key = hashlib.sha256(cache_input.encode("utf-8")).hexdigest()[:16]
    directory = build_dir / "vcpkg" / f"{triplet}-{key}"
    if directory.resolve() != build_dir.resolve() / "vcpkg" / directory.name:
        log.error(f"vcpkg dependency directory must not redirect elsewhere: {directory}")
    return directory, manifest, triplet


def install_dependencies(
    directory: Path, manifest: str, triplet: str, *, host_triplet: str | None = None,
) -> None:
    configured_root = os.environ.get("VCPKG_ROOT")
    if configured_root:
        vcpkg_root = Path(configured_root).expanduser().resolve()
        executable = vcpkg_root / ("vcpkg.exe" if os.name == "nt" else "vcpkg")
    else:
        found = shutil.which("vcpkg")
        if found is None:
            log.error("vcpkg not found. Set VCPKG_ROOT or add vcpkg to PATH.")
        executable = Path(found).absolute()
        vcpkg_root = executable.resolve().parent
    if not executable.is_file():
        log.error(f"vcpkg executable not found: {executable}")

    host_description = host_triplet if host_triplet is not None else "vcpkg default"
    log.info(f"Installing vcpkg dependencies for {triplet} (host: {host_description}) with {executable}")
    try:
        directory.mkdir(parents=True, exist_ok=True)
        manifest_path = directory / "vcpkg.json"
        with NamedTemporaryFile(dir=directory, delete=False) as temporary:
            temporary.write(manifest.encode("utf-8"))
        try:
            Path(temporary.name).replace(manifest_path)
        finally:
            Path(temporary.name).unlink(missing_ok=True)

        ready = directory / "installed"
        ready.unlink(missing_ok=True)
        command = [str(executable), "install", "--triplet", triplet, f"--vcpkg-root={vcpkg_root}"]
        if host_triplet is not None:
            command.extend(["--host-triplet", host_triplet])
        subprocess.run(command, cwd=directory, check=True)
        ready.touch()
    except (OSError, subprocess.CalledProcessError) as error:
        log.error(f"Could not install vcpkg dependencies for {triplet}: {error}")
