"""PC engine <-> GitHub backup. When GITHUB_TOKEN and GITHUB_REPO are set in the PC's .env:
  * on start, the PC loads state/state.json from GitHub (signals the backup tracked while the PC was off)
  * every 5 minutes it uploads its own state with a heartbeat; while that heartbeat is fresh, the GitHub runs only
    refresh the dashboard (no alerts, no Telegram polling), so you never get the same alert twice
  * when the PC goes off, the heartbeat goes stale and GitHub takes over again within ~10 minutes
The token needs only 'Contents: read and write' on this one repository."""
import base64
import json
import time
import urllib.request

from app import config, db, statefile

PATH = "state/state.json"


def enabled():
    return bool(config.GITHUB_TOKEN and config.GITHUB_REPO)


def _api(method, body=None, raw=False):
    req = urllib.request.Request(f"https://api.github.com/repos/{config.GITHUB_REPO}/contents/{PATH}", method=method,
                                 data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": f"Bearer {config.GITHUB_TOKEN}",
                                          "Accept": "application/vnd.github.raw" if raw else "application/vnd.github+json",
                                          "User-Agent": "gold-ai-pro"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = r.read().decode()
    return data if raw else json.loads(data)


def pull():
    try:
        s = json.loads(_api("GET", raw=True))
        n = statefile.load(s, overwrite=True)
        print(f"[sync] loaded {n} signals from the GitHub backup")
        return n
    except Exception as e:
        print(f"[sync] could not load state from GitHub: {e}")
        return 0


def push():
    db.set_state("pc_engine", {"heartbeat": int(time.time()), "host": "pc"})
    doc = json.dumps(statefile.dump(), default=float, indent=0, sort_keys=True)
    for attempt in range(2):
        try:
            sha = _api("GET").get("sha")
            _api("PUT", {"message": "PC engine state", "sha": sha,
                         "content": base64.b64encode(doc.encode()).decode()})
            return True
        except Exception as e:
            err = e
    print(f"[sync] upload failed: {err}")
    return False


def pc_alive(state, max_age=600):
    hb = ((state or {}).get("pc_engine") or {}).get("heartbeat", 0)
    return time.time() - hb < max_age
