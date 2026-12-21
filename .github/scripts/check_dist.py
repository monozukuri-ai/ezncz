"""Check the release bundle against the tagged checkout before publishing."""

import json
import re
import subprocess
import sys
import tarfile
import zipfile
from email.parser import BytesParser
from pathlib import Path

import tomllib
from packaging.tags import parse_tag
from packaging.utils import parse_wheel_filename
from packaging.version import Version

ROOT = Path(__file__).resolve().parents[2]
PLATFORMS = {
    "linux-x86_64": r"(?:manylinux2014|manylinux_2_17)_x86_64",
    "linux-arm64": r"(?:manylinux2014|manylinux_2_17)_aarch64",
    "macos-x86_64": r"macosx_\d+_\d+_x86_64",
    "macos-arm64": r"macosx_\d+_\d+_arm64",
    "windows-x86_64": "win_amd64",
    "windows-arm64": "win_arm64",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_files(names, expected, label):
    files = set(names)
    require(len(files) == len(names), f"{label}: duplicate entry")
    require(
        files == expected,
        f"{label}: missing {sorted(expected - files)}, extra {sorted(files - expected)}",
    )


def check_metadata(data, version):
    meta = BytesParser().parsebytes(data)
    require(meta["Name"] == "ezncz" and meta["Version"] == str(version), "name/version")
    require(meta["Requires-Python"] == ">=3.10", "Python requirement")
    require(meta["License-Expression"] == "MIT", "license expression")
    require(meta.get_all("License-File") == ["LICENSE"], "license declaration")


def check_wheel(path, version, sources):
    name, release, build, tags = parse_wheel_filename(path.name)
    require(name == "ezncz" and release == version and not build, path.name)
    require(all((t.interpreter, t.abi) == ("cp310", "abi3") for t in tags), path.name)
    platforms = [
        key
        for key, pattern in PLATFORMS.items()
        if all(re.fullmatch(pattern, t.platform) for t in tags)
    ]
    require(len(platforms) == 1, f"unexpected platform in {path.name}")
    platform = platforms[0]
    info = f"ezncz-{version}.dist-info/"
    with zipfile.ZipFile(path) as wheel:
        suffix = "pyd" if platform.startswith("windows") else "so"
        native = {
            n
            for n in wheel.namelist()
            if re.fullmatch(r"ezncz/_core(?:\.abi3)?\." + suffix, n)
        }
        require(len(native) == 1, f"native extension in {path.name}")
        metadata = {
            "METADATA",
            "WHEEL",
            "RECORD",
            "entry_points.txt",
            "licenses/LICENSE",
        }
        check_files(
            wheel.namelist(),
            set(sources) | native | {info + n for n in metadata},
            path.name,
        )
        for source, content in sources.items():
            require(wheel.read(source) == content, f"{path.name}: {source}")
        require(
            wheel.read(info + "licenses/LICENSE") == (ROOT / "LICENSE").read_bytes(),
            path.name,
        )
        check_metadata(wheel.read(info + "METADATA"), version)
        header = BytesParser().parsebytes(wheel.read(info + "WHEEL"))
        declared = {t for field in header.get_all("Tag", []) for t in parse_tag(field)}
        require(declared == tags, f"filename and WHEEL tags differ in {path.name}")
    return platform


def check_tar(path, prefix, sources, generated):
    """Only package-manager-generated files may differ from the checkout."""
    with tarfile.open(path) as archive:
        members = []
        for entry in archive:
            if not entry.isdir():
                require(
                    entry.isfile() and entry.name.startswith(prefix + "/"), entry.name
                )
                members.append(entry.name[len(prefix) + 1 :])
        check_files(members, set(sources) | generated, path.name)

        def read(name):
            return archive.extractfile(f"{prefix}/{name}").read()

        for name, content in sources.items():
            require(read(name) == content, f"{path.name}: {name}")
        return {name: read(name) for name in generated}


def check_crate(path, version, sources):
    core = {
        p.removeprefix("crates/ezncz-core/"): data
        for p, data in sources.items()
        if p.startswith("crates/ezncz-core/")
    }
    core["Cargo.toml.orig"] = core.pop("Cargo.toml")
    core["README.md"] = sources["README.md"]
    files = check_tar(
        path, path.stem, core, {"Cargo.toml", "Cargo.lock", ".cargo_vcs_info.json"}
    )
    package = tomllib.loads(files["Cargo.toml"].decode())["package"]
    require(
        (package["name"], package["version"], package["license"])
        == ("ezncz-core", version, "MIT"),
        "crate identity or license",
    )
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True)
    vcs = json.loads(files[".cargo_vcs_info.json"])["git"]
    require(vcs["sha1"] == commit.strip() and not vcs.get("dirty"), "crate revision")


def check_sdist(path, version, sources):
    # Maturin moves the workspace README beside the core manifest.
    manifest = "crates/ezncz-core/Cargo.toml"
    expected = dict(sources)
    expected["crates/ezncz-core/README.md"] = sources["README.md"]
    original = tomllib.loads(expected.pop(manifest).decode())
    original["package"]["readme"] = "README.md"
    files = check_tar(path, f"ezncz-{version}", expected, {manifest, "PKG-INFO"})
    require(tomllib.loads(files[manifest].decode()) == original, manifest)
    check_metadata(files["PKG-INFO"], version)


def main(directory):
    inputs = [
        "crates",
        "src/ezncz",
        "tests",
        "docs",
        "scripts",
        "examples/browser",
        "Cargo.toml",
        "Cargo.lock",
        "README.md",
        "LICENSE",
        "pyproject.toml",
        "uv.lock",
    ]
    tracked = subprocess.check_output(
        ["git", "ls-files", "-z", "--", *inputs], cwd=ROOT
    )
    sources = {p: (ROOT / p).read_bytes() for p in tracked.decode().split("\0") if p}
    workspace = tomllib.loads(sources["Cargo.toml"].decode())["workspace"]
    version = workspace["package"]["version"]
    py_version = Version(version)
    crate = directory / f"ezncz-core-{version}.crate"
    sdist = directory / f"ezncz-{py_version}.tar.gz"
    check_crate(crate, version, sources)
    check_sdist(sdist, py_version, sources)
    python_files = {
        p.removeprefix("src/"): data
        for p, data in sources.items()
        if p.startswith("src/ezncz/")
    }
    wheels = sorted(directory.glob("*.whl"))
    platforms = [check_wheel(w, py_version, python_files) for w in wheels]
    check_files(platforms, set(PLATFORMS), "wheel platforms")
    viewer = directory / "ezncz-viewer.html"
    html = viewer.read_text(encoding="utf-8")
    require('atob("AGFzbQ' in html and "@@" not in html, "embedded WASM")
    require(sources["LICENSE"].decode() in html, "viewer license")
    check_files(
        list(directory.iterdir()),
        set(wheels) | {viewer, sdist, crate},
        "release bundle",
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
