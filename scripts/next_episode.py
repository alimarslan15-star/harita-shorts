"""Prints id=... and path=... for the next episode not listed in done.txt (or the one given as argument)."""
import glob, os, sys
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
done = set()
if os.path.exists(os.path.join(root, "done.txt")):
    done = {l.strip() for l in open(os.path.join(root, "done.txt"), encoding="utf-8") if l.strip()}
want = (sys.argv[1] if len(sys.argv) > 1 else "").strip()
for p in sorted(glob.glob(os.path.join(root, "episodes", "*.json"))):
    eid = os.path.splitext(os.path.basename(p))[0]
    if (want and eid == want) or (not want and eid not in done):
        print(f"id={eid}"); print(f"path=episodes/{eid}.json"); break
else:
    print("id="); print("path=")
