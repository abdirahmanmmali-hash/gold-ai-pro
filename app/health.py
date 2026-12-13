"""Health check (GitHub Actions, hourly): alert on Telegram if the signal runs keep failing, stopped running,
or the price data froze while gold is trading. Read-only; uses the repository's own Actions history."""
import json
import os
import pathlib
import time
import urllib.request
from datetime import datetime, timezone

from app import notify

ROOT = pathlib.Path(__file__).resolve().parent.parent


def gold_is_open(t=None):
    """Gold trades Sunday 22:00 UTC to Friday 21:00 UTC with a daily break 21:00-22:00 UTC (approximate, winter)."""
    t = t or datetime.now(timezone.utc)
    wd, h = t.weekday(), t.hour
    if wd == 5 or (wd == 6 and h < 22) or (wd == 4 and h >= 21):
        return False
    return h != 21


def runs(repo, token, workflow="gold.yml", n=6):
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/actions/workflows/{workflow}/runs?per_page={n}",
                                 headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
    return json.load(urllib.request.urlopen(req, timeout=20)).get("workflow_runs", [])


def problems(run_list, state, now=None, market_open=True):
    now = now or time.time()
    out = []
    done = [r for r in run_list if r.get("status") == "completed" and r.get("conclusion") in ("success", "failure")]
    if len(done) >= 3 and all(r["conclusion"] == "failure" for r in done[:3]):
        out.append(f"the last 3 signal runs failed ({done[0].get('html_url', '')})")
    if market_open:
        ok = [r for r in done if r["conclusion"] == "success"]
        last_ok = max((datetime.fromisoformat(r["updated_at"].replace("Z", "+00:00")).timestamp() for r in ok), default=0)
        if now - last_ok > 45 * 60:
            out.append(f"no successful run for {int((now - last_ok) / 60) if last_ok else 'over 60'} minutes "
                       "(GitHub may be delayed or the schedule was switched off)")
        h = (state or {}).get("health") or {}
        if h.get("candle") and now - h["candle"] > 40 * 60:
            out.append(f"price data is {int((now - h['candle']) / 60)} minutes old (data source problem); "
                       "do not trade on the signals until this clears")
    return out


def main():
    repo, token = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GH_TOKEN")
    try:
        state = json.loads((ROOT / "state" / "state.json").read_text()).get("state", {})
    except Exception:
        state = {}
    try:
        rl = runs(repo, token) if repo and token else []
    except Exception as e:
        print("[health] could not read Actions history:", e); rl = []
    p = problems(rl, state, market_open=gold_is_open())
    if p:
        notify.send("⚠️ GOLD AI health check:\n- " + "\n- ".join(p)
                    + "\nCheck GitHub > Actions. Signals may be missing or late until this is fixed.",
                    subject="GOLD AI health problem")
    print("[health]", "; ".join(p) or "all good")


if __name__ == "__main__":
    main()
