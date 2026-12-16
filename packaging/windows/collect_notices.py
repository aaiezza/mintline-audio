"""Keep the license notices for components shipped with the Windows build."""

import shutil
import sys
from importlib.metadata import distribution
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[2]
NOTICE_NAMES = ("license", "copying", "copyright", "notice")


def runtime_dependencies():
    pending = ["mintline-audio"]
    seen = set()
    while pending:
        name = canonicalize_name(pending.pop())
        if name in seen:
            continue
        seen.add(name)
        installed = distribution(name)
        for item in installed.requires or ():
            requirement = Requirement(item)
            if requirement.marker is None or requirement.marker.evaluate():
                pending.append(requirement.name)
        if name != "mintline-audio":
            yield installed


def bundle_notices(destination):
    shutil.copytree(Path(__file__).with_name("notices"), destination, dirs_exist_ok=True)
    shutil.copy2(Path(sys.base_prefix) / "LICENSE.txt", destination / "CPython.txt")
    components = [f"CPython {sys.version.split()[0]}", "PortAudio", "OpenSSL", "Tcl/Tk"]
    for installed in (*runtime_dependencies(), distribution("pyinstaller")):
        name = installed.metadata["Name"]
        components.append(f"{name} {installed.version}")
        files = [
            path
            for path in installed.files or ()
            if not path.is_absolute()
            and ".." not in path.parts
            and ("licenses" in path.parts or path.name.lower().startswith(NOTICE_NAMES))
        ]
        if not files and not canonicalize_name(name).startswith("winrt-"):
            raise RuntimeError(f"No license notice found in the {name} wheel")
        for path in files:
            source = installed.locate_file(path)
            if source.is_file():
                output = destination / canonicalize_name(name) / path
                output.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, output)
    (destination / "Components.txt").write_text(
        "\n".join(sorted(components)) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    bundle_notices(ROOT / "dist" / "mintline-audio" / "Third-party notices")
