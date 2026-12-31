#!/usr/bin/env python3
import base64
import io
import pathlib
import shutil
import tarfile

root = pathlib.Path(".")
parts = sorted((root / "tmpfiles").glob("payload_part_*.txt"))
expected = {"payload_part_01.txt", "payload_part_02.txt", "payload_part_03.txt", "payload_part_04.txt"}
if {path.name for path in parts} != expected:
    raise SystemExit("waiting for all four payload parts")
raw = base64.b64decode("".join("".join(path.read_text().split()) for path in parts))
with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
    members = [item for item in archive.getmembers() if item.name != ".github/workflows/customer-sandbox.yml"]
    archive.extractall(root, members=members)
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
