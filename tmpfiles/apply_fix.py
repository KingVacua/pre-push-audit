import pathlib

k = pathlib.Path("plans/knowledge/ci-causes.md")
text = k.read_text()
old1 = (
    "P73 (K-88) failed each job with `has no permissions: block while the workflow sets a top-level list`; "
    "the blocks were restored with comments naming the step that needs the read scope. "
    "No write scope was unused, so the 65 reviewed findings stayed and are recorded in `data/permissions-audit.json`."
)
new1 = (
    "P73 (K-88) failed each job with `has no permissions: block while the workflow sets a top-level list`; "
    "the blocks were restored with comments describing the read scope each step needs "
    "(the `permissions-audit.yml` job comment names its checkout and audit steps). "
    "No write scope was unused, so the 65 reviewed findings stayed and are recorded in `data/permissions-audit.json`."
)
old2 = (
    "Updated `docs/permissions-audit.md` with the cut-then-prove method and ratchet, updated the permissions audit row in `docs/OPERATIONS.md`, "
    "and added comments naming needed steps in `weekly-audit.yml`. Restored the four repeated job-level read blocks after P73 failed and named their steps in comments; "
    "no write scope was cut and no other repository was edited."
)
new2 = (
    "Updated `docs/permissions-audit.md` with the cut-then-prove method and ratchet, updated the permissions audit row in `docs/OPERATIONS.md`, "
    "and kept the existing permission comments on the restored job blocks. Restored the four repeated job-level read blocks after P73 failed "
    "(the `permissions-audit.yml` job comment names its checkout and audit steps); no write scope was cut and no other repository was edited."
)
if old1 not in text or old2 not in text:
    raise SystemExit("K-177 text to replace was not found")
k.write_text(text.replace(old1, new1, 1).replace(old2, new2, 1))

doc = pathlib.Path("docs/permissions-audit.md")
text = doc.read_text()
old3 = (
    "   workflow sets a top-level list; if that check fails, restore the block and\n"
    "   put a comment beside it naming the step that needs the scope. A job block"
)
new3 = (
    "   workflow sets a top-level list; if that check fails, restore the block and\n"
    "   add or keep a comment beside it naming the step that needs the scope. A job block"
)
if old3 not in text:
    raise SystemExit("permissions-audit doc sentence was not found")
doc.write_text(text.replace(old3, new3, 1))
