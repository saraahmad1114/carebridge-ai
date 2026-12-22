import json
from main import KB, retrieve

data = json.load(open("eval_dataset.json"))
hits_at_1 = hits_at_5 = rr = 0
for case in data:
    ids = [r["id"] for r in retrieve(case["query"], KB, k=5)]
    if ids and ids[0] == case["expected"]: hits_at_1 += 1
    if case["expected"] in ids:
        hits_at_5 += 1; rr += 1 / (ids.index(case["expected"]) + 1)
    print(case["expected"], "->", ids)
n = len(data)
print(f"\nCases: {n} (synthetic)  Recall@1={hits_at_1/n:.3f}  Recall@5={hits_at_5/n:.3f}  MRR={rr/n:.3f}")
print("Caveat: tiny synthetic set against a 12-doc synthetic KB; not a clinical quality claim.")
