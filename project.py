import argparse
import json
import os
import platform
import re
import subprocess
import shutil
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextvars import ContextVar
from itertools import islice
from pathlib import Path
from dataclasses import dataclass, field, fields, replace
from time import perf_counter
from typing import Callable, Literal
from .logger import log, Color
from .vscode import write_vscode_configuration


def clear_screen():
    command = "cls" if platform.system().lower() == "windows" else "clear"
    subprocess.run(command, shell=True)


OPTIMIZATION_LEVEL = Literal["none", "debug", "balanced", "speed", "size", "minimum_size"]
OPTIMIZATION_LEVEL_FLAGS: dict[OPTIMIZATION_LEVEL, str] = {
    "none": "-O0",
    "debug": "-Og",
    "balanced": "-O2",
    "speed": "-O3",
    "size": "-Os",
    "minimum_size": "-Oz"
}


WARNING_LEVEL = Literal["none", "normal", "strict", "everything"]
WARNING_LEVEL_FLAGS: dict[WARNING_LEVEL, list[str]] = {
    "none": ["-w"],
    "normal": ["-Wall"],
    "strict": ["-Wall", "-Wextra", "-Wpedantic"],
    "everything": ["-Weverything"]
}


@dataclass
class BuildConfig:
    sources: list[str] = field(default_factory=lambda: ["src/**/*.cpp"])
    includes: list[str] = field(default_factory=lambda: ["include"])
    definitions: list[str] = field(default_factory=list)

    output: str | None = None

    standard: int = 23
    warnings: WARNING_LEVEL = "normal"
    warnings_as_errors: bool = False

    optimization: OPTIMIZATION_LEVEL = "none"
    debug: bool = True
    color: bool = True
    pedantic: bool = False

    exceptions: bool = True
    rtti: bool = True

    sanitizer: list[str] = field(default_factory=list)
    compile_flags: list[str] = field(default_factory=list)

    libraries: list[str] = field(default_factory=list)
    directories: list[str] = field(default_factory=list)
    linker_flags: list[str] = field(default_factory=list)
    static: bool = False


def read_build_state(path: Path) -> dict:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {}
    return state if isinstance(state, dict) else {}


def normalize_build_options(options: dict) -> dict:
    options = options.copy()
    if isinstance(options.get("sources"), str):
        options["sources"] = [options["sources"]]
    unknown = options.keys() - {item.name for item in fields(BuildConfig)}
    if unknown:
        log.error(f"Unknown build options: {', '.join(sorted(unknown))}")
    return options


def common_flags(config: BuildConfig) -> list[str]:
    flags = []

    if config.color is True:
        flags.append("-fcolor-diagnostics")
    elif config.color is False:
        flags.append("-fno-color-diagnostics")

    if config.sanitizer:
        flags.append(
            "-fsanitize=" + ",".join(config.sanitizer)
        )

    return flags


def get_compile_flags(config: BuildConfig) -> list[str]:
    flags = common_flags(config)

    if config.optimization not in OPTIMIZATION_LEVEL_FLAGS: log.error("Invalid optimization level")
    if config.warnings not in WARNING_LEVEL_FLAGS: log.error("Invalid warning level")

    flags.extend([
        f"-std=c++{config.standard}",
        OPTIMIZATION_LEVEL_FLAGS[config.optimization],
        *WARNING_LEVEL_FLAGS[config.warnings]
    ])

    if config.debug: flags.append("-g")
    if config.warnings_as_errors: flags.append("-Werror")
    if config.pedantic and "-Wpedantic" not in flags: flags.append("-Wpedantic")
    if not config.exceptions: flags.append("-fno-exceptions")
    if not config.rtti: flags.append("-fno-rtti")

    includes_list = [config.includes] if isinstance(config.includes, str) else config.includes 

    flags.extend(f"-I{path}" for path in includes_list)
    flags.extend(f"-D{define}" for define in config.definitions)
    flags.extend(config.compile_flags)

    return flags


def get_linker_flags(config: BuildConfig) -> list[str]:
    flags = common_flags(config)

    if config.debug: flags.append("-g")
    if config.static: flags.append("-static")

    flags.extend(f"-L{path}" for path in config.directories)
    flags.extend(f"-l{lib}" for lib in config.libraries)
    flags.extend(config.linker_flags)

    return flags


def local_link_inputs(root: Path, flags: list[str]) -> dict[str, list[int]]:
    directories = []
    libraries = []
    candidates = set()
    arguments = iter(flags)
    for flag in arguments:
        if flag.startswith("-L"):
            directory = flag[2:] or next(arguments, "")
            if directory:
                directories.append(root / directory)
        elif flag.startswith("-l"):
            library = flag[2:] or next(arguments, "")
            if library:
                libraries.append(library)
        elif not flag.startswith("-") and Path(flag).suffix.lower() in {
            ".a", ".lib", ".so", ".dylib", ".o", ".obj"
        }:
            candidates.add(root / flag)

    for library in libraries:
        names = [library[1:]] if library.startswith(":") else [
            f"{library}.lib", f"lib{library}.lib", f"lib{library}.a",
            f"lib{library}.dll.a", f"lib{library}.so", f"lib{library}.dylib",
        ]
        candidates.update(directory / name for directory in directories for name in names)

    inputs = {}
    for path in sorted(candidates):
        try:
            info = path.stat()
        except (FileNotFoundError, NotADirectoryError):
            continue
        inputs[str(path)] = [info.st_mtime_ns, info.st_size]
    return inputs


@dataclass
class CompileResult:
    source: Path
    command: str
    diagnostics: str = ""
    error: str | None = None


def compile_object(
    source: Path,
    output: Path,
    flags: list[str],
    *,
    compiler: str,
    root: Path,
) -> CompileResult:

    output.parent.mkdir(parents=True, exist_ok=True)
    depfile = output.with_suffix(".d")

    command = [
        compiler,
        *flags,
        "-MMD",
        "-MF", str(depfile),
        "-MT", "object",
        "-c", str(source),
        "-o", str(output),
    ]
    
    printed_command = [
        compiler,
        *flags,
        "-MMD",
        "-MF", str(depfile.relative_to(root)),
        "-MT", "object",
        "-c", str(source.relative_to(root)),
        "-o", str(output.relative_to(root)),
    ]

    result = CompileResult(source.relative_to(root), " ".join(printed_command))

    try:
        process = subprocess.run(
            command, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, errors="replace",
        )
    except OSError as error:
        result.error = f"Could not start compiler for {result.source}: {error}"
        return result

    result.diagnostics = process.stdout
    if process.returncode != 0:
        output.unlink(missing_ok=True)
        depfile.unlink(missing_ok=True)
        result.error = f"{result.source} failed to compile (exit code {process.returncode})"
    return result


def compile_sources(
    compilation_tasks: list[tuple[Path, Path, list[str]]],
    *,
    compiler: str,
    root: Path,
    build_started: float,
    show_commands: bool=False
) -> None:
    total = len(compilation_tasks)
    jobs = min(len(compilation_tasks), os.process_cpu_count() or 1)
    jobs_label = "job" if jobs == 1 else "jobs"
    log.build(f"Starting {jobs} {jobs_label}", num=None)
    tasks = iter(compilation_tasks)
    completed = 0
    first_error = None

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        active = {
            pool.submit(compile_object, *task, compiler=compiler, root=root)
            for task in islice(tasks, jobs)
        }
        while active:
            finished, active = wait(active, return_when=FIRST_COMPLETED)
            for future in finished:
                result = future.result()
                completed += 1
                log.build(f"{"Failed" if result.error else "Compiled"} {result.source}", num=completed, denom=total)
                if show_commands:
                    log.log(Color.paint(result.command, Color.GRAY), prefix="COMMAND", color=Color.GRAY)
                if result.diagnostics:
                    print(result.diagnostics, end="" if result.diagnostics.endswith("\n") else "\n")
                if result.error and first_error is None:
                    first_error = result.error

            if first_error is None:
                active.update(
                    pool.submit(compile_object, *task, compiler=compiler, root=root)
                    for task in islice(tasks, len(finished))
                )

    if first_error is not None:
        log.error(f"{first_error} (build elapsed {perf_counter() - build_started:.2f}s)")

def needs_rebuild(output: Path, *dependencies: Path) -> bool:
    if not output.exists():
        return True

    modified = output.stat().st_mtime_ns

    return any(
        not dep.exists()
        or dep.stat().st_mtime_ns > modified
        for dep in dependencies
    )


def read_dependencies(depfile: Path) -> list[Path] | None:
    try:
        content = depfile.read_text()
    except (OSError, UnicodeError) as error:
        log.warning(f"Could not read dependency file {depfile}: {error}")
        return None
    content = content.replace("\\\n", " ")
    _, separator, content = content.partition(":")
    if not separator or not content.strip():
        log.warning(f"Invalid dependency file: {depfile}")
        return None
    paths = re.findall(r"(?:\\ |[^\s])+", content)

    return [
        Path(path.replace("\\ ", " "))
        for path in paths
    ]


def needs_recompile(object_file: Path, source: Path, *, root: Path) -> bool:
    depfile = object_file.with_suffix(".d")

    if not object_file.exists() or not depfile.exists():
        return True

    dependencies = read_dependencies(depfile)
    if dependencies is None:
        return True

    return needs_rebuild(object_file, source, *(root / path for path in dependencies))

def link_objects(
    objects: list[Path],
    output: Path,
    flags: list[str],
    *,
    compiler: str,
    root: Path,
    build_started: float,
    show_commands: bool=False
) -> None:

    output.parent.mkdir(parents=True, exist_ok=True)

    command = [
        compiler,
        *map(str, objects),
        *flags,
        "-o", str(output)
    ]

    if show_commands:
        printed_command = [
            compiler,
            *(str(obj.relative_to(root)) for obj in objects),
            *flags,
            "-o", str(output.relative_to(root))
        ]

        log.log(Color.paint(" ".join(printed_command), Color.GRAY), prefix="COMMAND", color=Color.GRAY)


    try:
        result = subprocess.run(command, cwd=root)
    except OSError as error:
        log.error(
            f"Could not start linker for {output.name}: {error} "
            f"(build elapsed {perf_counter() - build_started:.2f}s)"
        )
    if result.returncode != 0:
        log.error(
            f"Linking failed for {output.name} (exit code {result.returncode}, "
            f"build elapsed {perf_counter() - build_started:.2f}s)"
        )


class Project:
    DEFAULT_PROFILE = "debug"

    def __init__(
        self,
        name: str,
        version: str="0.1.0",
        *,
        standard: int = 23,
        root: str | Path = ".",
        build_dir: str = "build",
        show_commands=False,
        clear_output=False
    ):
        self.name = name
        self.version = version
        self.compiler = "clang++"
        self.show_commands = show_commands
        self.clear_output = clear_output

        self.root = Path(root).resolve()
        self.build_dir = self.root / build_dir

        self.build_config = BuildConfig(standard=standard)


        self.profiles: dict[str, dict] = {
            "debug": {"optimization": "none", "debug": True},
            "release": {"optimization": "speed", "debug": False},
        }
        
        self._active_build_dir: ContextVar[Path | None] = ContextVar("active_build_dir", default=None)

        self._before_build: list[Callable] = []
        self._after_build: list[Callable] = []

        self.platform = platform.system().lower()

    @property
    def windows(self) -> bool:
        return self.platform == "windows"

    @property
    def linux(self) -> bool:
        return self.platform == "linux"

    @property
    def macos(self) -> bool:
        return self.platform == "darwin"

    def configure(
        self,
        *,
        sources: str | list[str] | None = None,
        includes: list[str] | None = None,
        definitions: list[str] | None = None,
        standard: int | None = None,
        warnings: WARNING_LEVEL | None = None,
        warnings_as_errors: bool | None = None,
        optimization: OPTIMIZATION_LEVEL | None = None,
        debug: bool | None = None,
        color: bool | None = None,
        pedantic: bool | None = None,
        exceptions: bool | None = None,
        rtti: bool | None = None,
        sanitizer: list[str] | None = None,
        compile_flags: list[str] | None = None,
        libraries: list[str] | None = None,
        directories: list[str] | None = None,
        linker_flags: list[str] | None = None,
        static: bool | None = None,
        output: str | None = None
    ):
        options = {
            "sources": sources,
            "includes": includes,
            "definitions": definitions,
            "standard": standard,
            "warnings": warnings,
            "warnings_as_errors": warnings_as_errors,
            "optimization": optimization,
            "debug": debug,
            "color": color,
            "pedantic": pedantic,
            "exceptions": exceptions,
            "rtti": rtti,
            "sanitizer": sanitizer,
            "compile_flags": compile_flags,
            "libraries": libraries,
            "directories": directories,
            "linker_flags": linker_flags,
            "static": static,
            "output": output,
        }
        overrides = {key: value for key, value in options.items() if value is not None}
        self.build_config = replace(self.build_config, **normalize_build_options(overrides))

        return self

    def link_library(
        self,
        library: str | Path,
        *,
        includes: str | list[str] = (),
        system_libraries: list[str] = (),
    ):
        library_path = self.root / library
        if not library_path.is_file():
            log.error(f"Library file not found: {library_path}")

        config = self.build_config
        current_includes = (
            [config.includes] if isinstance(config.includes, str) else config.includes
        )

        return self.configure(
            includes=[*current_includes, *includes],
            directories=[str(library_path.parent), *config.directories],
            libraries=[library_path.stem, *config.libraries, *system_libraries],
        )

    def define(self, name: str, value=None):
        definition = name if value is None else f"{name}={value}"
        self.build_config.definitions.append(definition)
        return self

    def configure_debug(self, **options):
        return self.profile("debug", **options)

    def configure_release(self, **options):
        return self.profile("release", **options)

    def profile(self, name: str, **options):
        if not re.fullmatch(r"[A-Za-z0-9_-]+", name) or re.fullmatch(
            r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", name, re.IGNORECASE
        ):
            log.warning(f"Invalid profile name '{name}'")
            return self
        if name not in self.profiles and any(existing.casefold() == name.casefold() for existing in self.profiles):
            log.warning(f"Profile name '{name}' conflicts with an existing profile")
            return self

        overrides = normalize_build_options(options)
        self.profiles.setdefault(name, {}).update(overrides)
        return self

    def _profile_name(self, profile: str | None) -> str:
        name = self.DEFAULT_PROFILE if profile is None else profile
        if name not in self.profiles:
            log.error(f"Unknown build profile: {name}")
        return name

    def get_build_config(self, profile: str | None = None) -> BuildConfig:
        return replace(self.build_config, **self.profiles[self._profile_name(profile)])

    def get_build_dir(self, profile: str | None = None) -> Path:
        """Return a profile's output directory, using the active profile inside hooks."""
        active = self._active_build_dir.get()
        if profile is None and active is not None:
            return active
        return self.build_dir / self._profile_name(profile)

    def before_build(self, function: Callable):
        self._before_build.append(function)
        return function

    def after_build(self, function: Callable):
        self._after_build.append(function)
        return function

    def copy_assets(
        self,
        source: str | Path = "assets",
        destination: str | Path = "assets",
    ) -> None:
        source = self.root / source
        destination = self.get_build_dir() / destination

        try:
            if destination.resolve().is_relative_to(source.resolve()):
                log.error(f"Asset destination must be outside the source directory: {destination}")
            shutil.copytree(source, destination, dirs_exist_ok=True)
        except OSError as error:
            log.error(f"Could not copy assets from {source} to {destination}: {error}")

    def build(self, profile: str | None = None) -> Path:
        if self.clear_output: clear_screen()

        profile = self._profile_name(profile)
        build_dir = self.get_build_dir(profile)
        if build_dir.resolve() != self.build_dir.resolve() / profile:
            log.error(f"Profile directory must not redirect elsewhere: {build_dir}")
        active = self._active_build_dir.set(build_dir)
        try:
            return self._build(profile, build_dir)
        finally:
            self._active_build_dir.reset(active)

    def _executable_path(self, config: BuildConfig, build_dir: Path) -> Path:
        output_name = config.output or self.name.strip() or "main"
        executable = build_dir / output_name
        if self.windows and not config.output and executable.suffix.lower() != ".exe":
            executable = executable.with_name(executable.name + ".exe")
        output_path = executable.resolve()
        profile_dir = build_dir.resolve()
        if output_path == profile_dir or not output_path.is_relative_to(profile_dir):
            log.error(f"Executable output must be inside the profile directory: {executable}")
        return executable

    def _build(self, profile: str, build_dir: Path) -> Path:
        build_started = perf_counter()
        build_dir.mkdir(parents=True, exist_ok=True)

        for function in self._before_build:
            function()

        config = self.get_build_config(profile)
        executable = self._executable_path(config, build_dir)

        compiler = shutil.which(self.compiler)
        if compiler is None:
            log.error(f"Compiler not found: {self.compiler}")

        compiler = str(Path(compiler).absolute())

        sources_list = [config.sources] if isinstance(config.sources, str) else config.sources

        sources = sorted({
            file
            for pattern in sources_list
            for file in self.root.glob(pattern)
            if file.is_file()
        })

        if not sources:
            log.error("No sources found")

        compile_flags = get_compile_flags(config)
        linker_flags = get_linker_flags(config)

        # Build state

        state_file = build_dir / "state.json"
        previous = read_build_state(state_file)

        compiler_settings = {
            "compiler": compiler,
            "flags": compile_flags,
        }
        
        compiled_sources = previous.get("compiled_sources")
        if previous.get("compiler_settings") != compiler_settings or not isinstance(compiled_sources, list):
            compiled_sources = []
        compiled_sources = set(compiled_sources)

        outputs = previous.get("outputs")
        if not isinstance(outputs, dict):
            outputs = {}

        # Compilation

        objects = []
        compilation_tasks = []

        for source in sources:
            rel_path = source.relative_to(self.root)
            obj = build_dir / rel_path.with_suffix(".o")

            objects.append(obj)

            if str(source) not in compiled_sources or needs_recompile(obj, source, root=self.root):
                compilation_tasks.append((source, obj, compile_flags))
                compiled_sources.add(str(source))

        recompiled = bool(compilation_tasks)
        if recompiled:
            state_file.unlink(missing_ok=True)
            compile_sources(
                compilation_tasks, compiler=compiler, root=self.root, build_started=build_started, show_commands=self.show_commands
            )

        # Linking

        output_key = str(executable.resolve())
        link_state = {
            "compiler_settings": compiler_settings,
            "linker_flags": linker_flags,
            "objects": {str(obj): obj.stat().st_mtime_ns for obj in objects},
            "libraries": local_link_inputs(self.root, linker_flags),
        }

        # Link and write state

        needs_link = recompiled or not executable.exists() or outputs.get(output_key) != link_state
        if needs_link:
            state_file.unlink(missing_ok=True)
            log.log(executable.name, prefix="LINKING", color=Color.PINK)
            link_objects(
                objects, executable, linker_flags, compiler=compiler, root=self.root,
                build_started=build_started,
                show_commands=self.show_commands
            )
            outputs[output_key] = link_state
            state_file.write_text(
                json.dumps({
                    "compiler_settings": compiler_settings,
                    "compiled_sources": sorted(compiled_sources),
                    "outputs": outputs,
                }, indent=4),
                encoding="utf-8",
            )
        for function in self._after_build:
            function()

        elapsed = perf_counter() - build_started
        if needs_link:
            log.success(f"Build complete ({elapsed:.2f}s)")
        else:
            log.info(f"Executable is up to date")

        return executable

    def clean(self, profile: str | None = None) -> None:
        directory = self.build_dir if profile is None else self.get_build_dir(profile)
        base = self.build_dir.resolve()
        target = directory.resolve()
        if (
            base != self.root
            and base.is_relative_to(self.root)
            and target.is_relative_to(base)
            and (profile is None or target == base / profile)
            and directory.is_dir()
            and not self.build_dir.is_symlink()
            and not directory.is_symlink()
        ):
            try:
                shutil.rmtree(directory)
            except OSError as error:
                log.error(f"Could not clean {directory}: {error}")

    def run(self, profile: str | None = None) -> None:
        executable = self.build(profile)

        try:
            result = subprocess.run([str(executable)], cwd=self.root)
        except OSError as error:
            log.error(f"Could not run {executable.name}: {error}")
        except KeyboardInterrupt:
            print()
            log.log(prefix="Keyboard Interrupt", color=Color.ORANGE)
            return
        
        if result.returncode != 0:
            log.error(f"{executable.name} exited with code {result.returncode}")

    def debug(self, profile: str | None = None) -> None:
        profile = self._profile_name(profile)
        if not self.get_build_config(profile).debug:
            log.warning(f"Debug symbols are disabled in the '{profile}' profile")
        debugger = shutil.which("lldb")
        if debugger is None:
            log.error("Debugger not found: lldb")
        executable = self.build(profile)
        try:
            result = subprocess.run([debugger, "--", str(executable)], cwd=self.root)
        except OSError as error:
            log.error(f"Could not start LLDB: {error}")
        if result.returncode != 0:
            log.error(f"LLDB exited with code {result.returncode}")

    def configure_vscode(self, profile: str | None = None, *, script: str = "build.py") -> None:
        if not self.windows:
            log.error("VS Code configuration generation uses the Visual Studio Windows debugger")
        profile = self._profile_name(profile)
        config = self.get_build_config(profile)
        executable = self._executable_path(config, self.get_build_dir(profile)).resolve()
        if not config.debug:
            log.warning(f"Debug symbols are disabled in the '{profile}' profile")
        name = f"Debug {self.name.strip() or 'main'}"
        if profile != "debug":
            name += f" ({profile})"
        write_vscode_configuration(self.root, profile, name, executable, script)

    def cli(self):
        parser = argparse.ArgumentParser(
            prog="build.py",
            description=f"Build system for {self.name}"
        )

        parser.add_argument(
            "command",
            choices=["build", "run", "clean", "rebuild", "debug", "vscode"],
            default="build",
            nargs="?",
            help="Action to perform"
        )

        parser.add_argument(
            "profile",
            nargs="?",
            choices=list(self.profiles),
            help="Build profile",
        )

        args = parser.parse_args()

        match args.command:
            case "build":
                self.build(args.profile)

            case "run":
                self.run(profile=args.profile)

            case "clean":
                self.clean(args.profile)

            case "rebuild":
                self.clean(self._profile_name(args.profile))
                self.build(args.profile)

            case "debug":
                self.debug(profile=args.profile)

            case "vscode":
                self.configure_vscode(args.profile)

