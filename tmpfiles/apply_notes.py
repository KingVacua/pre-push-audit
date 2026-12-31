from pathlib import Path
import shutil

root = Path(".")
causes = root / "plans" / "knowledge" / "ci-causes.md"
text = causes.read_text()
for number in ("181", "182"):
    entry = (root / "tmpfiles" / ("k" + number + ".md")).read_text()
    if ("K-" + number) not in text:
        if not text.endswith("\n"):
            text += "\n"
        text += "\n" + entry
causes.write_text(text)
docs = root / "docs" / "customer-sandbox.md"
old = "The temporary helper `.github/workflows/__apply_sandbox.yml` moved this branch\ntree once. It is now a no-op and is ready to delete after merge."
new = "The temporary helper `.github/workflows/__apply_sandbox.yml` moved this branch\ntree and ran the pre-merge proof runs because GitHub dispatch only sees\nworkflows on the default branch. It is now a no-op and is ready to delete after\nmerge."
content = docs.read_text()
if old in content:
    docs.write_text(content.replace(old, new))
shutil.rmtree(root / "tmpfiles")
