#!/usr/bin/env python3
import base64
import io
import pathlib
import shutil
import tarfile

root = pathlib.Path(".")
payload = root / "tmpfiles" / "sandbox_payload.tgz.b64"
raw = base64.b64decode("".join(payload.read_text().split()))
with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
    archive.extractall(root)
entry_path = root / "tmpfiles" / "k179.md"
entry = entry_path.read_text()
causes = root / "plans" / "knowledge" / "ci-causes.md"
text = causes.read_text()
if "(K-179)" not in text:
    if not text.endswith("\n"):
        text += "\n"
    text += "\n" + entry
    causes.write_text(text)
shutil.rmtree(root / "tmpfiles")
