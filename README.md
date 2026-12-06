# BobTheBuilder

BobTheBuilder is a Python-configured build tool for C++ executables. It discovers sources from glob patterns, tracks header dependencies, compiles changed files in parallel, and links when the executable needs updating.

## Install

Use Python 3.13 or newer and make sure `clang++` is on your PATH. On Windows, Clang also needs access to a compatible linker and C++ standard library.

From this repository's root:

```powershell
python -m pip install --user -e .
```

Inside a virtual environment, use `python -m pip install -e .`.

## Build a project

Create `build.py` in your C++ project's root:

```python
from BobTheBuilder import Project

project = Project(name="Hello", version="0.1.0", show_commands=True)
project.configure(sources="src/**/*.cpp", includes=["include"])

if __name__ == "__main__":
    project.cli()
```

Create `src/main.cpp`:

```cpp
#include <iostream>

int main() {
    std::cout << "Hello from BobTheBuilder!\n";
}
```

Run these commands from your project root:

| Command | Action |
| --- | --- |
| `python build.py` | Build the default debug profile. |
| `python build.py build release` | Build an optimized release. |
| `python build.py run` | Build and run the debug executable. |
| `python build.py rebuild debug` | Clean and rebuild the debug profile. |
| `python build.py clean debug` | Remove the debug build output. |
| `python build.py debug` | Build and launch LLDB, which must be on your PATH. |
| `python build.py vscode` | Generate VS Code build and launch configurations for the Windows debugger. |

The debug and release profiles write to `build/debug` and `build/release` respectively. Compile progress counts finished compiler jobs, then a separate line marks linking. An unchanged build reports that the executable is up to date.

## Add a custom profile

Add this before the `project.cli()` call in `build.py`:

```python
project.profile("checked", warnings="normal", warnings_as_errors=True)
```

Build it with `python build.py build checked`. Use `project.configure_debug(...)` and `project.configure_release(...)` to customize the built-in profiles.
