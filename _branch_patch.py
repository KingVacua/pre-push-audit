import glob

namespace = {"__name__": "__main__"}
for path in sorted(glob.glob("_branch_patch_*.py")):
    with open(path, encoding="utf-8") as handle:
        exec(compile(handle.read(), path, "exec"), namespace)
