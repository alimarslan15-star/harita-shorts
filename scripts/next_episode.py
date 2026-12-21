"""Prints id=... and path=... for the next episode not listed in done.txt (or the one given as argument)."""
import glob, os, sys
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
done = set()
if os.path.exists(os.path.join(root, "done.txt")):
    done = {l.strip() for l in open(os.path.join(root, "done.txt"), encoding="utf-8") if l.strip()}
failed = set()
if os.path.exists(os.path.join(root, "failed.txt")):   # episodes that crashed once are skipped (fix and remove the line to retry)
    failed = {l.strip() for l in open(os.path.join(root, "failed.txt"), encoding="utf-8") if l.strip()}
manual = set()
if os.path.exists(os.path.join(root, "manual.txt")):   # manually published episodes: never picked automatically
    manual = {l.strip() for l in open(os.path.join(root, "manual.txt"), encoding="utf-8") if l.strip()}
want = (sys.argv[1] if len(sys.argv) > 1 else "").strip()
for p in sorted(glob.glob(os.path.join(root, "episodes", "*.json"))):
    eid = os.path.splitext(os.path.basename(p))[0]
    if (want and eid == want) or (not want and eid not in done and eid not in failed and eid not in manual):
        print(f"id={eid}"); print(f"path=episodes/{eid}.json"); break
else:
    print("id="); print("path=")
