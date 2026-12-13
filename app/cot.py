"""What the big players hold: CFTC Commitments of Traders for COMEX gold (contract 088691), from the CFTC's free
public API. Published every Friday for the previous Tuesday. We use the 'managed money' group (hedge funds/CTAs)."""
import json
import subprocess
import time
import urllib.parse
import urllib.request

from app import db

URL = "https://publicreporting.cftc.gov/resource/72hh-3qpy.json"   # Disaggregated, futures only
CODE = "088691"


def _get(url):
    try:
        return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "gold-ai-pro"}), timeout=20).read().decode()
    except Exception:
        r = subprocess.run(["curl", "-sS", "-f", "--max-time", "20", url], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(r.stderr.strip() or "curl failed")
        return r.stdout


def parse(rows):
    """rows: newest first. -> summary dict."""
    pts = []
    for r in rows:
        try:
            pts.append((r["report_date_as_yyyy_mm_dd"][:10], int(float(r["m_money_positions_long_all"])),
                        int(float(r["m_money_positions_short_all"])), int(float(r["open_interest_all"]))))
        except (KeyError, ValueError, TypeError):
            continue
    if len(pts) < 10:
        raise RuntimeError("not enough COT rows")
    pts.sort()
    nets = [l - s for _, l, s, _ in pts]
    date, l, s, oi = pts[-1]
    hist = nets[-156:]
    pct = 100 * sum(1 for x in hist if x <= nets[-1]) / len(hist)
    return {"date": date, "long": l, "short": s, "net": nets[-1], "change": nets[-1] - nets[-2],
            "net_pct_oi": round(100 * nets[-1] / oi, 1) if oi else None, "pctile": round(pct, 1), "weeks": len(hist),
            "history": [[d, n] for (d, *_), n in zip(pts[-52:], nets[-52:])]}


def refresh(max_age_h=12):
    """Fetch at most every `max_age_h` hours. Never raises."""
    if time.time() - float(db.get_state("cot_at") or 0) < max_age_h * 3600:
        return db.get_state("cot")
    db.set_state("cot_at", time.time())
    q = urllib.parse.urlencode({"cftc_contract_market_code": CODE, "$order": "report_date_as_yyyy_mm_dd DESC",
                                "$limit": 170})
    try:
        c = parse(json.loads(_get(f"{URL}?{q}")))
        db.set_state("cot", c)
        print(f"[cot] {c['date']}: managed money net {c['net']:+,} ({c['pctile']:.0f}th percentile)")
        return c
    except Exception as e:
        print(f"[cot] unavailable: {e}")
        return db.get_state("cot")
