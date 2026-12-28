# SPDX-FileCopyrightText: 2026 APS Conecta
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Downloads the App release of each own and fork app at the tag aps/pins.json gives it, proves it, and unpacks it under
<folder>/<app id>.

A release is proven before anything is unpacked: the app key signed its SHA256SUMS, which hold its tarball's checksum,
and the tarball holds only the app's folder, at the version its tag names. One release that fails the proof stops the
build, naming the repo and the tag; a download the host refused or dropped says that it «did not answer», and
retry-refused.sh runs this again. APPS_BASE, when set, replaces https://github.com as the place releases are
downloaded from.

Usage: apps.py <pins file> <app key> <folder>
"""

import base64
import hashlib
import http.client
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ask_again import ask_again

ED25519 = bytes.fromhex(
    "302a300506032b6570032100"
)  # the DER prefix of an Ed25519 public key


class Refused(Exception):
    """An App release that is not what the app key vouches for."""


def signed(key, sums, signature):
    """Whether the app key signed SHA256SUMS, as openssl checks it. A signify key or signature is a comment line, then
    base64: the algorithm and the key's number (10 bytes), then the Ed25519 key or signature."""
    try:
        public = base64.b64decode(key.splitlines()[1], validate=True)
        signature = base64.b64decode(
            signature.decode("ascii").splitlines()[1], validate=True
        )
    except (IndexError, ValueError):
        return False
    with tempfile.TemporaryDirectory() as tmp:
        files = {name: Path(tmp, name) for name in ("key", "signature", "sums")}
        files["key"].write_bytes(ED25519 + public[10:])
        files["signature"].write_bytes(signature[10:])
        files["sums"].write_bytes(sums)
        return (
            subprocess.run(
                ["openssl", "pkeyutl", "-verify", "-pubin", "-keyform", "DER"]
                + ["-inkey", files["key"], "-rawin", "-in", files["sums"]]
                + ["-sigfile", files["signature"]],
                capture_output=True,
                check=False,
            ).returncode
            == 0
        )


def version(tarball, app):
    """The version the tarball's own info.xml declares, when the tarball holds only files and folders (no link) under
    the app's folder, with no `..`; else None. Nothing is unpacked."""
    try:
        with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:gz") as tar:
            for member in tar.getmembers():
                parts = member.name.split("/")
                if (
                    not (member.isfile() or member.isdir())
                    or parts[0] != app
                    or ".." in parts
                ):
                    return None
            return (
                ET.parse(tar.extractfile(f"{app}/appinfo/info.xml"))
                .findtext("version", "")
                .strip()
            )
    except (tarfile.TarError, OSError, EOFError, KeyError, ET.ParseError, TypeError):
        return None


def download(repo, tag, name):
    base = os.environ.get("APPS_BASE", "https://github.com")
    with urllib.request.urlopen(
        f"{base}/{repo}/releases/download/{tag}/{name}"
    ) as response:
        return response.read()


def proven(key, repo, tag):
    """The app's tarball at the tag, once the app key vouches for it and it holds only the app at that
    version."""
    sums = download(repo, tag, "SHA256SUMS")
    if not signed(key, sums, download(repo, tag, "SHA256SUMS.minisig")):
        raise Refused(f"{repo} {tag}: the app key did not sign its SHA256SUMS")
    packages = [
        line.split("  ", 1)
        for line in sums.decode(errors="replace").splitlines()
        if line.endswith(".tar.gz")
    ]
    if len(packages) != 1:
        raise Refused(
            f"{repo} {tag}: its SHA256SUMS name {len(packages)} tarballs, not one"
        )
    checksum, package = packages[0]
    app, tarball = package.removesuffix(".tar.gz"), download(repo, tag, package)
    if hashlib.sha256(tarball).hexdigest() != checksum:
        raise Refused(f"{repo} {tag}: its tarball is not the one its SHA256SUMS name")
    if tag != f"v{version(tarball, app)}":
        raise Refused(f"{repo} {tag}: its tarball is not only {app} at that version")
    return tarball


def main(pins, key, folder):
    key = Path(key).read_text(encoding="ascii")
    for app in json.loads(Path(pins).read_text(encoding="utf-8")):
        if app["source"] == "store":
            continue
        repo, tag = app["repo"], app["tag"]
        try:
            tarball = proven(key, repo, tag)
        except Refused as failure:
            print(f"::error::{failure}", file=sys.stderr)
            return 1
        except (OSError, http.client.HTTPException) as failure:
            said = f"::error::{repo} {tag}: {failure}"
            if ask_again(failure):
                said = f"ERROR: {repo} {tag}: its host did not answer: {failure}"
            print(said, file=sys.stderr)
            return 1
        with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:gz") as tar:
            tar.extractall(folder, filter="data")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
