# /// script
# requires-python = ">=3.9"
# dependencies = ["httpx"]
# ///
"""
IB-Follows.py

Adds everybody you watch (follow) on Inkbunny to queue.txt, so IB-Backup.py can back them up.

Usage:   uv run IB-Follows.py      (or double-click IB-Follows.bat)

- Uses the same credentials.txt as IB-Backup.py (username= / password=).
- Never removes or changes anything already in queue.txt: it only appends the names that
  are not there yet. Comparison ignores upper/lower case.
- A name you commented out on purpose (a line like "# some_user") is treated as "skip this
  one" and is NOT added again.
- If queue.txt doesn't exist, it is created with the default settings
  (download files: yes, update saved: no) and the names below them.
"""

import re
import sys
from datetime import date
from pathlib import Path

import httpx

BASE = "https://inkbunny.net/"
HERE = Path(__file__).resolve().parent
CREDENTIALS_FILE = HERE / "credentials.txt"
QUEUE_FILE = HERE / "queue.txt"

QUEUE_TEMPLATE = (
    "# Line 1: download the files too (images, documents...)?  yes or no\n"
    "yes\n"
    "# Line 2: update submissions that are already saved?  yes or no\n"
    "#   no  = nothing already saved is touched (fast; only NEW submissions are added)\n"
    "#   yes = description/tags/info are re-read and rewritten, and files added later are downloaded\n"
    "#         (files already on disk are never downloaded again; delete one to get it again)\n"
    "no\n"
    "# Then one Inkbunny username per line. Lines starting with # are ignored.\n"
    "# A profile link (https://inkbunny.net/name) also works.\n")
YES_NO = ("yes", "y", "true", "1", "no", "n", "false", "0")


def read_credentials():
    if not CREDENTIALS_FILE.exists():
        sys.exit(f"{CREDENTIALS_FILE.name} not found. Fill in username= and password= "
                 f"(same file IB-Backup.py uses) and run again.")
    data = {}
    for line in CREDENTIALS_FILE.read_text(encoding="utf-8-sig").splitlines():
        if "=" not in line or line.lstrip().startswith("#"):
            continue
        key, value = line.split("=", 1)          # split on the FIRST "=" only
        data[key.strip().lower()] = value
    user, password = data.get("username", ""), data.get("password", "")
    if not user or not password or user.startswith("YOUR_"):
        sys.exit(f"Please fill in username= and password= in {CREDENTIALS_FILE.name}.")
    return user, password


def fetch_watchlist(user, password):
    with httpx.Client(base_url=BASE, timeout=60, follow_redirects=True,
                      headers={"User-Agent": "IB-Follows/1.0"}) as c:
        d = c.post("api_login.php", data={"username": user, "password": password}).json()
        if "sid" not in d:
            sys.exit(f"Login failed: {d.get('error_message', 'unknown error')}\n"
                     f"Check credentials.txt and that 'Enable API Access' is on in your "
                     f"Inkbunny Account Settings (https://inkbunny.net/account.php#misc).")
        r = c.post("api_watchlist.php", data={"sid": d["sid"], "orderby": "alphabetical",
                                              "output_mode": "json"}).json()
    if isinstance(r, dict) and "error_message" in r:
        sys.exit(f"Could not read the watchlist: {r['error_message']}")
    watches = r.get("watches", []) if isinstance(r, dict) else []
    if isinstance(watches, dict):                 # tolerate {"watch": [...]} wrapping
        watches = watches.get("watch", [])
    if isinstance(watches, dict):
        watches = [watches]
    names = [str(w.get("username", "")).strip() for w in watches if isinstance(w, dict)]
    return [n for n in names if n]


def main():
    user, password = read_credentials()
    print(f"Reading the watchlist of {user}...")
    followed = fetch_watchlist(user, password)
    print(f"  {len(followed)} users followed.")
    if not followed:
        sys.exit("The watchlist came back empty, nothing to add.")

    text = QUEUE_FILE.read_bytes().decode("utf-8-sig") if QUEUE_FILE.exists() else ""   # bytes: keep CRLF
    eol = "\r\n" if "\r\n" in text else "\n"
    rows = [l.strip() for l in text.splitlines() if l.strip() and not l.strip().startswith("#")]

    if len(rows) < 2:                              # missing/empty queue: start from the template
        if rows:
            sys.exit(f"{QUEUE_FILE.name} looks incomplete (it needs the two yes/no lines first). "
                     f"Delete it and run again to start from the default.")
        text, eol = QUEUE_TEMPLATE, "\n"
        rows = ["yes", "no"]
    elif rows[0].lower().split("=")[-1].strip() not in YES_NO or \
            rows[1].lower().split("=")[-1].strip() not in YES_NO:
        sys.exit(f"The first two lines of {QUEUE_FILE.name} must be yes or no. "
                 f"I didn't change anything.")

    def clean(u):
        return u.rstrip("/").split("/")[-1].lstrip("@").strip().lower()

    have = {clean(u) for u in rows[2:]}
    skipped = {m.group(1).lower() for l in text.splitlines()
               if (m := re.match(r"^\s*#\s*@?(\S+)\s*$", l))}     # "# name" = left out on purpose
    new = [n for n in followed if n.lower() not in have and n.lower() not in skipped]

    if not new:
        print(f"Nothing new: all {len(followed)} followed users are already in "
              f"{QUEUE_FILE.name} (or commented out).")
        return
    if text and not text.endswith(("\n", "\r\n")):
        text += eol
    text += f"# added from your watchlist on {date.today().isoformat()}{eol}"
    text += eol.join(new) + eol
    QUEUE_FILE.write_text(text, encoding="utf-8", newline="")
    print(f"Added {len(new)} new user(s) to {QUEUE_FILE.name}; "
          f"{len(followed) - len(new)} were already there or commented out.")


if __name__ == "__main__":
    main()
