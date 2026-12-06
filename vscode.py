import json
from pathlib import Path

from .logger import log


def read_configuration(path: Path) -> dict:
    try:
        content = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}

    try:
        document = json.loads(content)
    except ValueError as error:
        log.error(f"Could not read {path} as JSON: {error}")
    if not isinstance(document, dict):
        log.error(f"Expected a JSON object in {path}")
    return document


def update_entry(document: dict, section: str, key: str, entry: dict, path: Path) -> None:
    entries = document.setdefault(section, [])
    if not isinstance(entries, list):
        log.error(f"Expected a list for '{section}' in {path}")

    for existing in entries:
        if isinstance(existing, dict) and existing.get(key) == entry[key]:
            existing.update(entry)
            return
    entries.append(entry)


def write_vscode_configuration(
    root: Path, profile: str, name: str, executable: Path, script: str
) -> None:
    directory = root / ".vscode"
    launch_path = directory / "launch.json"
    tasks_path = directory / "tasks.json"
    settings_path = directory / "settings.json"
    workspace = "${workspaceFolder}"
    program = (
        f"{workspace}/{executable.relative_to(root).as_posix()}"
        if executable.is_relative_to(root)
        else executable.as_posix()
    )
    task_label = f"Build {profile}"

    try:
        launch = read_configuration(launch_path)
        tasks = read_configuration(tasks_path)
        settings = read_configuration(settings_path)

        launch.setdefault("version", "0.2.0")
        update_entry(launch, "configurations", "name", {
            "name": name,
            "type": "cppvsdbg",
            "request": "launch",
            "program": program,
            "cwd": workspace,
            "preLaunchTask": task_label,
            "internalConsoleOptions": "openOnSessionStart",
        }, launch_path)

        tasks.setdefault("version", "2.0.0")
        update_entry(tasks, "tasks", "label", {
            "label": task_label,
            "type": "process",
            "command": "python",
            "args": [script, "build", profile],
            "options": {"cwd": workspace},
            "problemMatcher": [],
        }, tasks_path)

        settings.setdefault("debug.openDebug", "openOnSessionStart")
        directory.mkdir(exist_ok=True)
        for path, document in ((launch_path, launch), (tasks_path, tasks), (settings_path, settings)):
            path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    except (OSError, UnicodeError) as error:
        log.error(f"Could not update VS Code configuration: {error}")

    log.success(f"Configured VS Code launch '{name}'")
