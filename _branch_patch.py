import glob
import subprocess
import sys

for path in sorted(glob.glob("_branch_patch_*.py")):
    subprocess.run([sys.executable, path], check=True)
