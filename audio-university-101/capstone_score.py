# capstone_score.py: score one vendor's output against the answer key
# labels.csv:  file,truth,pred,status      truth/pred use your decision labels
import csv, sys
from collections import Counter, defaultdict

if len(sys.argv) < 2:
    print(
        "Usage: python audio-university-101/capstone_score.py <labels_csv>",
        file=sys.stderr,
    )
    raise SystemExit(2)
rows = list(csv.DictReader(open(sys.argv[1])))
ok = [r for r in rows if r["status"] == "ok"]
failed = [r for r in rows if r["status"] != "ok"]

classes = sorted({r["truth"] for r in ok})
recall = {}
for c in classes:
    tp = sum(1 for r in ok if r["truth"] == c and r["pred"] == c)
    n = sum(1 for r in ok if r["truth"] == c)
    recall[c] = tp / n if n else 0.0
uar = sum(recall.values()) / len(classes)

f1s = []
for c in classes:
    tp = sum(1 for r in ok if r["truth"] == c and r["pred"] == c)
    fp = sum(1 for r in ok if r["truth"] != c and r["pred"] == c)
    fn = sum(1 for r in ok if r["truth"] == c and r["pred"] != c)
    p = tp / (tp + fp) if tp + fp else 0.0
    rc = recall[c]
    f1s.append(2 * p * rc / (p + rc) if p + rc else 0.0)

print("scored:", len(ok), "| failed (counted separately):", len(failed))
print("accuracy: %.3f" % (sum(r["truth"] == r["pred"] for r in ok) / len(ok)))
print("UAR: %.3f" % uar)
print("macro-F1: %.3f" % (sum(f1s) / len(f1s)))
for c in classes:
    print("  recall %-8s %.3f" % (c, recall[c]))

by = defaultdict(list)
for r in ok:
    by[r.get("condition", "all")].append(r["truth"] == r["pred"])
for cond, hits in sorted(by.items()):
    print("condition %-12s n=%d accuracy %.3f" % (cond, len(hits), sum(hits) / len(hits)))
