"""Reaplica as regras atuais (scorer + filtro de expert) às ofertas salvas, sem nova coleta."""
import json, sqlite3, sys
from bot.scorer import score_and_classify_offer
from bot.meta_collector import is_probable_expert
from bot.worker import day_index

db = sqlite3.connect("data/offer_radar_bot.db"); db.row_factory = sqlite3.Row
dry = "--dry" in sys.argv
changes = []
for r in db.execute("select * from offers").fetchall():
    d = dict(r)
    snaps = db.execute("select captured_at, active_ads_count from offer_snapshots where offer_id=? order by id", (d["id"],)).fetchall()
    days = {day_index(snaps[0]["captured_at"], s["captured_at"]) for s in snaps} if snaps else set()
    done = max(days, default=0)
    if not dry:
        db.execute("update offers set monitoring_days_count=? where id=?", (done, d["id"]))
    first = snaps[0]["active_ads_count"] if snaps else None
    prev = snaps[-1]["active_ads_count"] if snaps else None
    expert = bool(d["has_real_expert_face"]) or is_probable_expert(d["advertiser_name"], d["page_like_count"] or 0, [])
    data = {**d, "has_real_expert_face": expert,
            "competitors": json.loads(d["competitors_json"]) if d.get("competitors_json") else []}
    total, br, cat, why = score_and_classify_offer(data, days, first, prev, False)
    if (cat, int(expert)) != (d["category"], int(bool(d["has_real_expert_face"]))):
        changes.append((d["advertiser_name"], d["category"], cat, d["score_total"], total, expert, why))
        if not dry:
            db.execute("update offers set category=?, score_total=?, score_breakdown_json=?, discard_or_sat_reason=?, has_real_expert_face=? where id=?",
                       (cat, total, json.dumps(br, ensure_ascii=False), why, int(expert), d["id"]))
if not dry: db.commit()
for c in changes: print(c[0][:30], "|", c[1], "->", c[2], "| nota", c[3], "->", c[4], "| expert" if c[5] else "")
print("alteradas:", len(changes), "de", db.execute("select count(*) from offers").fetchone()[0])
