"""Regression checks for the MADK release artifacts, without invoking a package index."""

import io
import tarfile
import tomllib
import zipfile
from pathlib import Path

import pytest

from scripts.check_python_dist import check

ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
STEM = f"madk_core-{VERSION}"
LICENSE = (ROOT / "LICENSE").read_bytes()
HEADERS = (
    f"Metadata-Version: 2.4\nName: madk-core\nVersion: {VERSION}\n"
    "License-Expression: MIT\nLicense-File: LICENSE\n"
)


def packages(root, change=None, metadata=HEADERS, text=LICENSE):
    def entries(kind, prefix, header_path, license_path):
        headers = metadata if change == kind else HEADERS
        yield prefix + header_path, (headers + "\nLicense: example in README\n").encode()
        content = text if change == kind else LICENSE
        if content is not None:
            yield prefix + license_path, content

    with tarfile.open(root / f"{STEM}.tar.gz", "w:gz") as archive:
        for name, content in entries("source", f"{STEM}/", "PKG-INFO", "LICENSE"):
            member = tarfile.TarInfo(name)
            member.size = len(content)
            archive.addfile(member, io.BytesIO(content))
    with zipfile.ZipFile(root / f"{STEM}-py3-none-any.whl", "w") as archive:
        for name, content in entries("wheel", f"{STEM}.dist-info/", "METADATA", "licenses/LICENSE"):
            archive.writestr(name, content)


def test_release_pair_and_checkout_line_endings(tmp_path):
    packages(tmp_path, "wheel", text=LICENSE.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    check(tmp_path)


@pytest.mark.parametrize("kind", ["source", "wheel"])
@pytest.mark.parametrize(
    "metadata",
    [
        HEADERS.replace("madk-core", "another-package"),
        HEADERS.replace(f"Version: {VERSION}\n", "Version: 0.0.0.dev1\n"),
        HEADERS.replace("Metadata-Version: 2.4", "Metadata-Version: 2.3"),
        HEADERS.replace("License-Expression: MIT\n", ""),
        HEADERS.replace("MIT", "Apache-2.0"),
        HEADERS.replace("LICENSE", "other/LICENSE"),
        HEADERS + "License: MIT\n",
        HEADERS + "Classifier: License :: OSI Approved :: MIT License\n",
        HEADERS + "license-expression: MIT\n",
        HEADERS + "License-File: LICENSE\n",
    ],
)
def test_invalid_or_ambiguous_headers(tmp_path, kind, metadata):
    packages(tmp_path, kind, metadata=metadata)
    with pytest.raises(ValueError):
        check(tmp_path)


@pytest.mark.parametrize("kind", ["source", "wheel"])
@pytest.mark.parametrize("text", [None, b"MIT License\n", LICENSE + b"extra text"])
def test_missing_or_modified_license(tmp_path, kind, text):
    packages(tmp_path, kind, text=text)
    with pytest.raises(ValueError):
        check(tmp_path)


def test_missing_or_extra_artifact(tmp_path):
    packages(tmp_path)
    extra = tmp_path / "old.whl"
    extra.touch()
    with pytest.raises(ValueError, match="one wheel"):
        check(tmp_path)
    next(tmp_path.glob("*.tar.gz")).unlink()
    with pytest.raises(ValueError, match="one sdist"):
        check(tmp_path)


def test_duplicate_license_in_wheel(tmp_path):
    packages(tmp_path)
    with (
        zipfile.ZipFile(next(tmp_path.glob("*.whl")), "a") as archive,
        pytest.warns(UserWarning, match="Duplicate name"),
    ):
        archive.writestr(f"{STEM}.dist-info/licenses/LICENSE", LICENSE)
    with pytest.raises(ValueError, match="found 2"):
        check(tmp_path)
