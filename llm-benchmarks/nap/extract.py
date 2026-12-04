"""Freeze production nap-check inputs (exact crops) for the GX10 crib benchmark. Read-only on Lookout data."""
import json, sqlite3, sys, time, hashlib
sys.path.insert(0, "/app")
from contextlib import closing
from PIL import Image
import naps, store

OUT = "/out"
db = sqlite3.connect("file:/eval/naps.db?mode=ro", uri=True)
T = lambda d, hm: time.mktime(time.strptime(f"{d} {hm}", "%Y-%m-%d %H:%M"))
GROUPS = [
    # (group, cam, day, start, end, truth_child, approved_by_note)
    ("empty_crib_1203", "claire", "2026-12-03", "16:00", "18:10", False,
     "Brad 2026-12-03: the 5:35 PM crib nap was fake; Claire napped in the basement that day"),
    ("crib_nap_1202", "claire", "2026-12-02", "10:45", "12:20", True,
     "Brad 2026-12-03: crib nap ~10:30-12:38 on Dec 2 is right (window trimmed 15 min inside each edge)"),
]
cases = []
for group, cam, day, a, b, truth, note in GROUPS:
    spot = naps.SPOTS[cam]
    lo, hi = T(day, a), T(day, b)
    for path, table in (("thumb", "thumb_answers"), ("full", "full_answers")):
        rows = [(ts, json.loads(x)) for ts, x in db.execute(
            f"SELECT ts, answer FROM {table} WHERE cam=? AND ts BETWEEN ? AND ? AND answer!='null' ORDER BY ts", (cam, lo, hi))]
        prod_child = lambda j: bool(j["child_present"] and not j["adult_present"])
        if path == "full" and not truth:
            wrong = [r for r in rows if prod_child(r[1])]
            rest = [r for r in rows if not prod_child(r[1])]
            pick = wrong + rest[::3]
        else:
            pick = rows[::2]
        for ts, ans in sorted(pick):
            if path == "thumb":
                with closing(store.connect(readonly=True)) as idx:
                    row = idx.execute("SELECT file FROM thumbs WHERE cam=? AND ts=?", (cam, ts)).fetchone()
                if not row:
                    print("no thumb", cam, ts); continue
                jpg = naps.crop_jpeg(Image.open(store.ROOT / row[0]), spot["box"], 1.0, naps.MARGIN)
            else:
                jpg = naps.full_frame(cam, ts)
                if jpg is None:
                    print("no full frame", cam, ts); continue
            cid = f"{group}-{path}-{time.strftime('%H%M%S', time.localtime(ts))}"
            open(f"{OUT}/{cid}.jpg", "wb").write(jpg)
            cases.append({"id": cid, "group": group, "camera": cam, "path": path, "ts": int(ts),
                          "local_time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)),
                          "image": f"{cid}.jpg", "image_sha256": hashlib.sha256(jpg).hexdigest(),
                          "expected_child": truth, "truth_status": "approved", "truth_note": note,
                          "spot": {"what": spot["what"]},
                          "production_qwen36_answer": ans,
                          "tags": ["production_false_positive"] if (not truth and prod_child(ans)) else
                                  ["production_miss"] if (truth and not prod_child(ans)) else []})
json.dump({"prompt_template": naps.prompt({"what": "{what}"}), "answer_schema": naps.ANSWER_SCHEMA,
           "request": {"temperature": 0, "max_tokens": 160}, "cases": cases},
          open(f"{OUT}/manifest.json", "w"), indent=1)
print(len(cases), "cases")
