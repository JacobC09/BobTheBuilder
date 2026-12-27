# BobTheBuilder

BobTheBuilder is a project meta-build system for C/C++. Focused on simplicity because CMAKE and all the other ones are overcomplicated and genuinely suck. 
Like why are making an entirely new file format CMake, theres no point, just means I can't make my own build scripts. 

Put a `build.py` next to your C++ sources. Use it to choose which files to compile, set compiler and linker options, and run ordinary Python alongside the build.

## Install

You’ll need Python 3.13 or newer and `clang++` on your PATH. On Windows, Clang also needs a working C++ toolchain and linker. The `debug` command requires `lldb` on your PATH.

```powershell
git clone https://github.com/JacobC09/BobTheBuilder.git
cd BobTheBuilder
python -m pip install --user -e .
```

In a virtual environment, use `python -m pip install -e .`.

## vcpkg dependencies

With vcpkg on your PATH or `VCPKG_ROOT` set to its installation directory, list
the packages you need in `build.py`:

```python
project.configure(vcpkg_packages=["raylib"], libraries=["raylib"])
```

Build or run as usual. JakeBuild installs missing packages automatically before compiling.
JakeBuild generates the manifest and shares one project-local installation
between profiles with the same package list and target and host triplets. To install the
dependencies for a profile ahead of time, run `python build.py deps <profile>`.

JakeBuild selects a target triplet from the compiler target. Set
`vcpkg_triplet="x64-windows-static"` to override it, for example.
vcpkg chooses the host triplet for build-time tools. If your setup needs a
specific host triplet, add `vcpkg_host_triplet="x64-windows"` to `project.configure(...)`.

JakeBuild adds the installed header and library search paths for the active
profile. Use `libraries` or `linker_flags` for compiled libraries and
`definitions` for any macros a package requires.
For versioned library filenames, a pattern such as `boost_json-*.lib` in
`libraries` must match exactly one file in the active vcpkg library directory.

## Example `build.py`

Bare Bones Implimentation

```python
from BobTheBuilder import Project

project = Project(name="HelloWorldApp")
project.configure(sources="*.cpp")

project.cli()

```


More Complicated Set Up

```python
from BobTheBuilder import Project
from pathlib import Path

project = Project(
    name="MyApp",
    version="0.1.0",
    root=Path(__file__).resolve().parent,   # Resolve project paths from this script.
    build_dir="build",                      # Each profile gets its own subdirectory.
    show_commands=True,                     # Print compiler commands as jobs finish.
    clear_output=False,                     # Set True to clear the terminal first.
)

project.compiler = "clang++"  # Compiler executable name or path.

project.configure(
    # Find C++ sources recursively under src/, relative to the project root.
    sources=["src/**/*.cpp"],

    # Header search paths (-I). Add the directory containing zlib.h so
    # your code can use #include <zlib.h>.
    includes=["include", "vendor/zlib/include"],

    # Preprocessor definitions (-D). NOMINMAX disables the min/max macros
    # from Windows headers so they don't interfere with std::min and std::max.
    definitions=["APP_FEATURE=1", "WIN32_LEAN_AND_MEAN", "NOMINMAX"],

    output="myapp",            # Executable name inside the profile's build directory.
    standard=23,               # Compile as C++23 (-std=c++23).
    warnings="strict",         # Available: none, normal, strict, everything.
    warnings_as_errors=False,  # Set True to make compiler warnings fail the build (-Werror).
    optimization="debug",      # Available: none, debug, balanced, speed, size, minimum_size.
    debug=True,                # Generate debug symbols (-g).
    color=True,                # Enable colored compiler diagnostics.
    pedantic=False,            # Set True to add -Wpedantic. Strict warnings already include it.
    exceptions=True,           # Set False to disable C++ exceptions (-fno-exceptions).
    rtti=True,                 # Set False to disable runtime type information (-fno-rtti).
    sanitizer=[],              # Use ["address"] to detect memory errors if ASan is installed.

    # Extra compiler arguments. Put each argument in its own list item.
    compile_flags=[
        "-Wshadow",  # Warn when a declaration hides another variable.
    ],

    # Libraries to link (-l). Use the library name without the .lib suffix.
    libraries=[
        "ws2_32",  # Windows Winsock API.
        "zlib",    # Use "zlibstatic" instead if your file is named zlibstatic.lib.
    ],

    # Library search paths (-L). Put the compiled .lib files here.
    directories=[
        "vendor/zlib/lib",
    ],

    # Extra arguments for the link step. This example targets Windows lld-link.
    linker_flags=[
        "-Wl,/MAP:myapp.map",  # Write a link map with symbol names and addresses.
        # To link a specific file, add its path here and remove its name from libraries:
        # "vendor/zlib/lib/zlibstatic.lib",
    ],

    # Set True to request static linking where the toolchain supports it.
    # You can still link a specific static library with this set to False.
    static=False,
)

# Link libraries
project.link_library(
    "vendor/raylib/lib/raylib.lib",
    includes=["vendor/raylib/include"],
    system_libraries=["opengl32", "gdi32", "winmm", "user32", "shell32"],
)


project.define("APP_VERSION_MAJOR", 1)  # Adds -D APP_VERSION_MAJOR=1.

# Override settings for the built-in profiles.
project.configure_debug(warnings="strict")
project.configure_release(optimization="speed", debug=False)

# Add a profile you can select with `python build.py run checked`.
project.profile("checked", debug=True, warnings_as_errors=True)


@project.before_build
def prepare_build():
    # Runs before compilation. Use this for generated headers or other inputs.
    print(f"Preparing build in {project.get_build_dir()}")


@project.after_build
def copy_runtime_assets():
    # Runs after a successful build, including when the executable is current.
    # Copies the folder into the active profile's output directory.
    if (project.root / "assets").is_dir():
        project.copy_assets("assets", "assets")


if __name__ == "__main__":
    project.cli()
```

Debug builds go in `build/debug/` and release builds go in `build/release/`.

## Commands

| Command | Action |
| --- | --- |
| `python build.py` | Build the default debug profile. |
| `python build.py build release` | Build an optimized release. |
| `python build.py run` | Build and run the debug executable. |
| `python build.py rebuild debug` | Clean and rebuild the debug profile. |
| `python build.py clean debug` | Remove the debug build output. |
| `python build.py debug` | Build and launch LLDB. |
| `python build.py format` | Format the default profile's configured C/C++ sources and project headers in place. |
| `python build.py vscode` | Generate VS Code build and launch configurations for the Windows debugger. |

Formatting requires `clang-format` on PATH and uses the applicable
`.clang-format` file. Pass a profile name to format that profile's files.

