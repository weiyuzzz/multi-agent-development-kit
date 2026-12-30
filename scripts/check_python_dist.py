"""Check the two local MADK release artifacts without extracting or installing them."""

import argparse
import re
import tarfile
import tomllib
import zipfile
from email.parser import BytesHeaderParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _one(items, what):
    if len(items) != 1:
        raise ValueError(f"Expected exactly one {what}, found {len(items)}")
    return items[0]


def _metadata(raw, version):
    headers = BytesHeaderParser().parsebytes(raw)
    version_header = _one(headers.get_all("Metadata-Version", []), "Metadata-Version")
    if not re.fullmatch(r"2\.[0-9]+", version_header) or int(version_header[2:]) < 4:
        raise ValueError("Expected Metadata-Version 2.4 or a later 2.x version")
    expected = {
        "Name": "madk-core",
        "Version": version,
        "License-Expression": "MIT",
        "License-File": "LICENSE",
    }
    if (
        headers.defects
        or "License" in headers
        or any(value.startswith("License ::") for value in headers.get_all("Classifier", []))
    ):
        raise ValueError("Malformed metadata or obsolete license declaration")
    for field, value in expected.items():
        if headers.get_all(field) != [value]:
            raise ValueError(f"Expected exactly one {field} matching {value}")


def _license(raw, original):
    if not original or raw.replace(b"\r\n", b"\n") != original.replace(b"\r\n", b"\n"):
        raise ValueError("License text differs from the repository LICENSE")


def check(directory):
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    version = project["version"]
    stem = f"madk_core-{version}"
    original = (ROOT / "LICENSE").read_bytes()
    source = _one(list(directory.glob("*.tar.gz")), "sdist")
    wheel = _one(list(directory.glob("*.whl")), "wheel")
    if source.name != f"{stem}.tar.gz" or wheel.name != f"{stem}-py3-none-any.whl":
        raise ValueError("Distribution filenames do not match the current MADK version")

    with tarfile.open(source, "r:gz") as archive:

        def read(name):
            path = f"{stem}/{name}"
            member = _one([m for m in archive if m.name == path], path)
            if not member.isfile():
                raise ValueError(f"Expected a regular file at {path}")
            with archive.extractfile(member) as stream:
                return stream.read()

        _metadata(read("PKG-INFO"), version)
        _license(read("LICENSE"), original)

    with zipfile.ZipFile(wheel) as archive:
        info = f"{stem}.dist-info/"
        names = archive.namelist()
        metadata = _one([n for n in names if n.endswith(".dist-info/METADATA")], "wheel metadata")
        if metadata != info + "METADATA":
            raise ValueError("Unexpected wheel metadata directory")
        _metadata(archive.read(metadata), version)
        license_path = info + "licenses/LICENSE"
        _one([n for n in names if n == license_path], license_path)
        _license(archive.read(license_path), original)

    print(f"Verified {source.name} and {wheel.name} against the MIT license in LICENSE")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    try:
        check(parser.parse_args().directory)
    except (OSError, ValueError, tarfile.TarError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"Distribution check failed: {exc}\n")
