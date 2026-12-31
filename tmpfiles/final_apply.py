#!/usr/bin/env python3
import base64
import io
import pathlib
import shutil
import tarfile

root = pathlib.Path(".")
parts = sorted((root / "tmpfiles").glob("final_part_*.txt"))
expected = {"final_part_01.txt", "final_part_02.txt", "final_part_03.txt", "final_part_04.txt"}
if {path.name for path in parts} != expected:
    raise SystemExit("waiting for all four final payload parts")
raw = base64.b64decode("".join("".join(path.read_text().split()) for path in parts))
with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as archive:
    members = [item for item in archive.getmembers() if not item.name.startswith(".github/workflows/")]
    archive.extractall(root, members=members)
entry = (root / "tmpfiles" / "k180.md").read_text()
causes = root / "plans" / "knowledge" / "ci-causes.md"
text = causes.read_text()
if "(K-180)" not in text:
    if not text.endswith("\n"):
        text += "\n"
    text += "\n" + entry
    causes.write_text(text)
shutil.rmtree(root / "tmpfiles")
