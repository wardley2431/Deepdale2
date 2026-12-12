"""Build a complete, readable plain-text source installer with no dependencies."""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import re
import stat
import tempfile


SOURCE_DIRECTORIES = (
    ".github/workflows", "accounts", "audit", "catalogue", "config", "docs", "live_quiz", "services", "static",
    "templates", "tests", "tools", "training", "theory", "wsg",
)
ROOT_FILES = (
    ".dockerignore", ".env.example", ".gitattributes", ".gitignore", "Dockerfile",
    "docker-compose.yml", "entrypoint.sh", "manage.py", "README.md", "requirements.txt", "pi-setup.sh",
)
SKIP_DIRECTORIES = {
    ".git", ".packages", "__pycache__", ".venv", "venv", "env", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", "node_modules", "media", "private_media",
    "test_media", "screenshots", "staticfiles", "tmp", "temp", "output", "backups",
    "credentials",
}
SKIP_FILE = re.compile(
    r"(^\.env.*|\.env(?:[._-].*)?$|\.(?:py[co]|sqlite3?(?:[-.].*)?|db|log|sql|dump|"
    r"tar|gz|tgz|bz2|xz|zip|7z|rar|pdf|bak|pem|key|pfx|p12)$|^\.coverage(?:\..*)?$)",
    re.IGNORECASE,
)

HEADER = r'''# DEEPDALE 2 -- complete application source as readable plain text.
# This is Python source in a .txt file, not an archive or encoded binary payload.
# Requires Python 3.10+ to reconstruct the application. Uses standard library only.
# Run: python DEEPDALE2_COMPLETE.txt --destination "C:\path\to\deepdale2"
# The destination must not exist; its parent directory must exist.
# Inspect: python DEEPDALE2_COMPLETE.txt --list
# Check installed source: python DEEPDALE2_COMPLETE.txt --destination "C:\path\to\deepdale2" --verify
# This creates source files only. It does not start the application, install
# dependencies, download anything, or transfer existing credentials/data.
# An offline Docker host needs Docker/Compose and the matching prepared web and
# PostgreSQL images already available. See the reconstructed docs/TRANSFER.md.
# Keep this complete file unchanged when transferring it as plain text.

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path, PurePosixPath
import stat
import sys
import tempfile

# Each record contains the relative path, SHA256, byte count and full UTF8 text.
# Backslashes, triple quotation marks and carriage returns are escaped where
# required by Python syntax; reconstruction restores the exact original bytes.
FILES = [
'''

RUNTIME = r''']


def checked_payload():
    result = []
    names = set()
    reserved = {"CON", "PRN", "AUX", "NUL"}
    reserved.update("COM" + str(number) for number in range(1, 10))
    reserved.update("LPT" + str(number) for number in range(1, 10))
    for relative, expected_hash, expected_size, text in FILES:
        path = PurePosixPath(relative)
        if (not relative or not path.parts or path.is_absolute() or "\\" in relative
                or ":" in relative or path.as_posix() != relative
                or any(character in '<>"|?*' or ord(character) < 32 for character in relative)
                or any(part in {".", "..", ""} for part in path.parts)
                or any(part.endswith((".", " ")) for part in path.parts)
                or any(part.split(".")[0].upper() in reserved for part in path.parts)):
            raise ValueError("Unsafe embedded path: " + relative)
        if relative.casefold() in names:
            raise ValueError("Duplicate embedded path: " + relative)
        names.add(relative.casefold())
        content = text.encode("utf-8")
        if len(content) != expected_size or hashlib.sha256(content).hexdigest() != expected_hash:
            raise ValueError("Embedded content failed verification: " + relative)
        result.append((path.parts, content, expected_hash))
    for parts, content, expected_hash in result:
        for length in range(1, len(parts)):
            if "/".join(parts[:length]).casefold() in names:
                raise ValueError("Embedded path conflicts with a source file: " + "/".join(parts))
    return result


def check_plain_path(path):
    # lstat detects dangling links too; Windows junctions use REPARSE_POINT.
    for component in reversed((path, *path.parents)):
        try:
            details = component.lstat()
        except FileNotFoundError:
            continue
        if (stat.S_ISLNK(details.st_mode)
                or getattr(details, "st_file_attributes", 0) & 0x400):
            raise ValueError("Refusing a symbolic link or junction: " + str(component))


def exists_without_following(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def verify_destination(destination, payload):
    check_plain_path(destination)
    if not destination.is_dir():
        raise ValueError("Verification destination is not a directory: " + str(destination))
    for parts, content, expected_hash in payload:
        path = destination.joinpath(*parts)
        check_plain_path(path)
        if not path.is_file():
            raise ValueError("Missing source file: " + str(path))
        actual = path.read_bytes()
        if len(actual) != len(content) or hashlib.sha256(actual).hexdigest() != expected_hash:
            raise ValueError("Source file failed verification: " + str(path))
    print("Verified", len(payload), "source files in", destination)


def install(destination, payload):
    check_plain_path(destination)
    if exists_without_following(destination):
        raise ValueError("Destination already exists; choose a new folder: " + str(destination))
    if not destination.parent.is_dir():
        raise ValueError("Destination parent must already exist: " + str(destination.parent))
    staging = Path(tempfile.mkdtemp(prefix="." + destination.name + ".install-", dir=destination.parent))
    try:
        for parts, content, expected_hash in payload:
            path = staging.joinpath(*parts)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as source_file:
                source_file.write(content)
        verify_destination(staging, payload)
        check_plain_path(destination)
        if exists_without_following(destination):
            raise ValueError("Destination appeared during installation: " + str(destination))
        # Windows refuses to rename over an existing destination. Both paths
        # share the same parent/filesystem so the completed directory is renamed.
        staging.rename(destination)
    except Exception:
        print("Installation failed; staging files retained at:", staging, file=sys.stderr)
        raise
    print("Created DEEPDALE 2 at", destination)
    print("Read docs/TRANSFER.md before deployment. Source files only; Docker images are not included.")


def main():
    parser = argparse.ArgumentParser(description="Reconstruct complete DEEPDALE 2 source from this text file.")
    parser.add_argument("--destination", default="./deepdale2", help="New source directory (default: ./deepdale2)")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--list", action="store_true", help="List embedded source files without writing")
    modes.add_argument("--verify", action="store_true", help="Verify source files at an existing destination without writing")
    args = parser.parse_args()
    payload = checked_payload()  # All embedded names and bytes are checked before any writes.
    if args.list:
        for parts, content, expected_hash in payload:
            print("/".join(parts), len(content), expected_hash)
        print("Complete source files:", len(payload))
        return
    destination = Path(os.path.abspath(args.destination))
    if args.verify:
        verify_destination(destination, payload)
    else:
        install(destination, payload)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        print("ERROR:", error, file=sys.stderr)
        sys.exit(1)
'''


def check_plain_path(path: Path) -> None:
    for component in reversed((path, *path.parents)):
        try:
            details = component.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(details.st_mode) or getattr(details, "st_file_attributes", 0) & 0x400:
            raise ValueError(f"Refusing a symbolic link or junction: {component}")


def source_files(root: Path):
    def walk(directory: Path):
        for path in sorted(directory.iterdir(), key=lambda item: item.name):
            if path.relative_to(root).as_posix() in {"docs/CONTRACT.md", "docs/IMPLEMENTATION_REPORT.md"}:
                continue
            if path.name.lower() in SKIP_DIRECTORIES:
                continue
            if path.name != ".env.example" and SKIP_FILE.search(path.name):
                continue
            check_plain_path(path)
            if path.is_dir():
                yield from walk(path)
            elif stat.S_ISREG(path.stat().st_mode):
                yield path
            else:
                raise ValueError(f"Unsupported source file: {path}")

    for name in ROOT_FILES:
        path = root / name
        check_plain_path(path)
        if not path.is_file():
            raise ValueError(f"Required source file is missing: {path}")
        yield path
    for name in SOURCE_DIRECTORIES:
        directory = root / name
        check_plain_path(directory)
        yield from walk(directory)


def text_literal(content: bytes) -> str:
    text = content.decode("utf-8")
    text = text.replace("\\", "\\\\").replace('"""', r'\"\"\"').replace("\r", r"\r")
    for number in (*range(0, 9), 11, 12, *range(14, 32)):
        text = text.replace(chr(number), "\\x" + format(number, "02x"))
    # Boundary newlines prevent trailing quotes from meeting the closing delimiter.
    return '"""\n' + text + '\n"""[1:-1]'


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", default="DEEPDALE2_COMPLETE.txt", help="Safe .txt filename under output/transfer")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}\.txt", args.name, re.IGNORECASE):
        parser.error("--name must be a simple .txt filename, without any path")
    reserved = {"CON", "PRN", "AUX", "NUL"} | {prefix + str(number) for prefix in ("COM", "LPT") for number in range(1, 10)}
    if args.name.split(".")[0].upper() in reserved:
        parser.error("--name cannot be a reserved Windows device name")
    root = Path(os.path.abspath(__file__)).parent.parent
    output_root = root / "output" / "transfer"
    check_plain_path(output_root)
    output_root.mkdir(parents=True, exist_ok=True)
    destination = output_root / args.name
    check_plain_path(destination)
    records = []
    count = 0
    for path in sorted(source_files(root), key=lambda item: item.relative_to(root).as_posix()):
        content = path.read_bytes()
        relative = path.relative_to(root).as_posix()
        digest = hashlib.sha256(content).hexdigest()
        records.append(f"    # FILE: {relative}\n    ({relative!r}, {digest!r}, {len(content)},\n{text_literal(content)}),\n")
        count += 1
    complete_source = HEADER + "".join(records) + RUNTIME
    compile(complete_source, args.name, "exec")
    # Validate embedded literals before publishing the installer, without executing
    # the application or invoking the installer's CLI.
    namespace = {"__name__": "deepdale2_source_validation"}
    exec(compile(complete_source, args.name, "exec"), namespace)
    namespace["checked_payload"]()
    with tempfile.NamedTemporaryFile(mode="wb", prefix=".pending-", suffix=".txt", dir=output_root, delete=False) as pending:
        pending.write(complete_source.encode("utf-8"))
        pending_path = Path(pending.name)
    check_plain_path(destination)
    os.replace(pending_path, destination)
    print("Complete text file:", destination)
    print("Source files:", count)
    print("SHA256:", hashlib.sha256(destination.read_bytes()).hexdigest())
    print("Source only: dependencies or matching Docker images must be prepared separately.")


if __name__ == "__main__":
    main()
