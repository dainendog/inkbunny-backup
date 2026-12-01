# /// script
# requires-python = ">=3.9"
# dependencies = ["httpx", "aria2>=0.0.1b0"]
# ///
"""
IB-Backup.py

Saves every submission of an Inkbunny user in its own folder:

    output/<username>/<submission id> - <title>/
        <submission id> - <title>.txt   description, story text, tags and details
        info.json                       everything the API says about it (raw)
        <all the files>                 images, documents, videos... (original quality)
        thumbnail - ....jpg             only when the artist uploaded a custom thumbnail

Usage:
    uv run IB-Backup.py            (asks for the username and what to download)
    uv run IB-Backup.py someuser

Login: fill in credentials.txt next to this script:
        username=YourLogin
        password=Your pass&word!with#symbols
Everything after the first "=" is the value, so symbols are fine (no quotes,
and no extra space at the end of the line). The account needs "Enable API Access"
turned on in Inkbunny Account Settings.

Faster downloads: uv installs the "aria2" package (it bundles aria2c) automatically and the
script uses it for the files. If aria2c can't be found it falls back to plain Python.
Set USE_ARIA2 = False to force plain Python.

Safe to run again: files already downloaded (same name) are skipped, so an
interrupted run just continues, and new submissions get added.
"""

import json
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
from datetime import datetime
from urllib.parse import urlparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

BASE = "https://inkbunny.net/"
REFERER = "https://inkbunny.net"   # the API docs require this referrer on file requests
HERE = Path(__file__).resolve().parent
CREDENTIALS_FILE = HERE / "credentials.txt"
OUTPUT_DIR = HERE / "output"

META_WORKERS = 3       # parallel API requests (each fetches up to 100 submissions)
DOWNLOAD_WORKERS = 20  # parallel file downloads
THUMBNAILS = "custom"   # "custom" = also save thumbnails the artist uploaded themselves; "off" = don't
USE_ARIA2 = True       # use aria2c for the files when it is found (else plain Python)
BATCH = 100
CLEAN_BBCODE = False   # False = keep Inkbunny's [b]...[/b] codes as they are; True = turn them into plain text
TEMPLATE = "username=YOUR_INKBUNNY_USERNAME\npassword=YOUR_INKBUNNY_PASSWORD\n"
QUEUE_FILE = HERE / "queue.txt"
LOG_FILE = HERE / "log.txt"           # everything shown on screen is also saved here
ARIA2_LOG = HERE / "aria2-log.txt"    # aria2's own warnings/errors
LOG_MAX = 5_000_000                   # bytes; a bigger log is moved to log-old.txt
QUEUE_TEMPLATE = (
    "# Line 1: download the files too (images, documents...)?  yes or no\n"
    "yes\n"
    "# Line 2: update submissions that are already saved?  yes or no\n"
    "#   no  = nothing already saved is touched (fast; only NEW submissions are added)\n"
    "#   yes = description/tags/info are re-read and rewritten, and files added later are downloaded\n"
    "#         (files already on disk are never downloaded again; delete one to get it again)\n"
    "no\n"
    "# Then one Inkbunny username per line. Lines starting with # are ignored.\n"
    "# A profile link (https://inkbunny.net/name) also works.\n"
    "# some_username\n"
    "# another_username\n")


# ------------------------------------------------------------------ log
class Tee:
    """Shows text on screen and also writes it to the log file, with a time stamp per line."""
    def __init__(self, stream, fh):
        self._stream, self._fh, self._start = stream, fh, True

    def write(self, text):
        try:
            self._stream.write(text)
        except Exception:
            pass
        try:
            for part in text.splitlines(keepends=True):
                if self._start:
                    self._fh.write(datetime.now().strftime("%H:%M:%S "))
                self._fh.write(part)
                self._start = part.endswith(("\n", "\r"))
        except Exception:
            pass
        return len(text)

    def flush(self):
        try:
            self._stream.flush()
            self._fh.flush()
        except Exception:
            pass

    def __getattr__(self, name):
        return getattr(self._stream, name)


def setup_logging():
    try:
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > LOG_MAX:
            LOG_FILE.replace(HERE / "log-old.txt")
        fh = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
    except Exception:
        return
    for st in (sys.stdout, sys.stderr):           # never crash on a character the console can't show
        try:
            st.reconfigure(errors="replace")
        except Exception:
            pass
    sys.stdout, sys.stderr = Tee(sys.stdout, fh), Tee(sys.stderr, fh)
    print("=" * 60)
    print(f"IB-Backup started {datetime.now():%Y-%m-%d %H:%M:%S}")
    print(f"Python {platform.python_version()} on {platform.platform()}, httpx {httpx.__version__}")
    print(f"Settings: DOWNLOAD_WORKERS={DOWNLOAD_WORKERS}, META_WORKERS={META_WORKERS}, USE_ARIA2={USE_ARIA2}")


# ------------------------------------------------------------------ credentials
def read_credentials():
    if not CREDENTIALS_FILE.exists():
        CREDENTIALS_FILE.write_text(TEMPLATE, encoding="utf-8")
        sys.exit(f"I created {CREDENTIALS_FILE.name} next to the script.\n"
                 f"Open it, fill in your username and password, save it and run again.")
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


# ------------------------------------------------------------------ API
class IB:
    def __init__(self, username, password):
        self.client = httpx.Client(base_url=BASE, timeout=60, follow_redirects=True,
                                   headers={"User-Agent": "IB-Backup/1.0"})
        self.username, self.password = username, password
        self.sid, self.mask = None, ""

    def login(self):
        r = self.client.post("api_login.php", data={"username": self.username,
                                                    "password": self.password})
        d = r.json()
        if "sid" not in d:
            sys.exit(f"Login failed: {d.get('error_message', 'unknown error')}\n"
                     f"Check credentials.txt and that 'Enable API Access' is on in your "
                     f"Inkbunny Account Settings (https://inkbunny.net/account.php#misc).")
        self.sid, self.mask = d["sid"], str(d.get("ratingsmask", ""))
        self.password = None

    def call(self, endpoint, params, tries=4):
        last = None
        for attempt in range(tries):
            try:
                d = self.client.post(endpoint, data={"sid": self.sid, **params}).json()
                if isinstance(d, dict) and "error_message" in d:
                    raise RuntimeError(d["error_message"])
                return d
            except Exception as e:
                last = e
                time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"{endpoint} failed: {last}")


def list_submission_ids(ib, target):
    ids, rid, page, pages = [], None, 1, 1
    while page <= pages:
        if rid is None:
            d = ib.call("api_search.php", {"username": target, "submissions_per_page": 100,
                                           "get_rid": "yes", "submission_ids_only": "yes",
                                           "scraps": "both", "page": 1})
            rid = d.get("rid")
        else:
            d = ib.call("api_search.php", {"rid": rid, "page": page, "submissions_per_page": 100,
                                           "submission_ids_only": "yes"})
        pages = int(d.get("pages_count", 1) or 1)
        ids += [str(s["submission_id"]) for s in d.get("submissions", [])]
        print(f"  search page {page}/{pages}  ({len(ids)} found)")
        page += 1
    return list(dict.fromkeys(ids))


# ------------------------------------------------------------------ text helpers
def clean_bbcode(text):
    if not CLEAN_BBCODE or not text:
        return text or ""
    text = text.replace("\r\n", "\n")
    text = re.sub(r"\[url=([^\]]+)\](.*?)\[/url\]", r"\2 (\1)", text, flags=re.I | re.S)
    text = re.sub(r"\[url\](.*?)\[/url\]", r"\1", text, flags=re.I | re.S)
    text = re.sub(r"\[(?:name|iconname|nameicon)\](.*?)\[/(?:name|iconname|nameicon)\]",
                  r"\1", text, flags=re.I | re.S)
    text = re.sub(r"\[\w*thumb\](\d+)\[/\w*thumb\]", r"https://inkbunny.net/s/\1", text, flags=re.I)
    text = re.sub(r"\[hr\]", "\n" + "-" * 40 + "\n", text, flags=re.I)
    tags = ("b|i|u|s|q|left|center|right|justify|sub|sup|large|small|color|size|font|bg|"
            "t|spoiler|quote|code|list|\\*|bullet|indent|ol|ul|li")
    return re.sub(rf"\[/?(?:{tags})(?:=[^\]]*)?\]", "", text, flags=re.I).strip()


def safe_name(name, limit=100):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name or "").strip(" .")
    name = re.sub(r"\s+", " ", name)[:limit].strip(" .")
    return name or "untitled"


def build_text(s):
    sid = s.get("submission_id")
    tags = ", ".join(k.get("keyword_name", "") for k in s.get("keywords", []) if k.get("keyword_name"))
    head = [f"Title: {s.get('title', '')}",
            f"URL: https://inkbunny.net/s/{sid}",
            f"Author: {s.get('username', '')}",
            f"Type: {s.get('type_name', '')}",
            f"Rating: {s.get('rating_name', '')}",
            f"Date: {s.get('create_datetime', '')}",
            f"Files: {len(s.get('files', []))}"]
    if tags:
        head.append(f"Tags: {tags}")
    parts = ["\n".join(head)]
    desc, story = clean_bbcode(s.get("description", "")), clean_bbcode(s.get("writing", ""))
    if desc:
        parts.append("=== DESCRIPTION ===\n" + desc)
    if story:
        parts.append("=== STORY ===\n" + story)
    return "\n\n".join(parts) + "\n"


# ------------------------------------------------------------------ work
def thumb_ext(url):
    suffix = Path(urlparse(url).path).suffix.lower()
    return suffix if suffix in (".jpg", ".jpeg", ".png", ".gif", ".webp") else ".jpg"


def custom_thumb(d):
    """URL of the thumbnail the artist uploaded, for a submission or a file entry (else None).
    A thumbnail is custom when its URL differs from the automatic ("_noncustom") one."""
    for size in ("huge", "large", "medium"):
        url, auto = d.get(f"thumbnail_url_{size}"), d.get(f"thumbnail_url_{size}_noncustom")
        if url and auto:
            return url if url != auto else None
    return None


def make_jobs(s, folder):
    """Download jobs (url, destination) for one submission's files (and custom thumbnails)."""
    jobs, used, names = [], set(), []
    files = s.get("files", [])
    for i, f in enumerate(files, 1):
        url = f.get("file_url_full")
        if not url:
            continue
        name = safe_name(f.get("file_name") or f"file_{f.get('file_id', i)}", 150)
        if len(files) > 1:                           # keep page order (comics, series)
            plain, numbered = name, f"{i:02d} - {name}"
            # a name already on disk wins, so a submission that gained files later
            # doesn't get its first file renamed and downloaded twice
            name = plain if ((folder / plain).exists() and not (folder / numbered).exists()) else numbered
        if name in used:
            name = f"{f.get('file_id', i)} - {name}"
        used.add(name)
        names.append((f, name))
        jobs.append((url, folder / name))

    if THUMBNAILS == "custom":
        seen = set()
        for f, name in names:                        # custom thumbnail of each file
            u = custom_thumb(f)
            if u and u not in seen:
                seen.add(u)
                jobs.append((u, folder / f"thumbnail - {safe_name(Path(name).stem, 120)}{thumb_ext(u)}"))
        u = custom_thumb(s)                          # custom thumbnail of the submission itself
        if u and u not in seen:
            jobs.append((u, folder / f"thumbnail - custom{thumb_ext(u)}"))
    return jobs


def write_once(path, text, overwrite=False):
    """Write a text file unless it already exists (unless overwrite is True)."""
    if overwrite or not path.exists():
        path.write_text(text, encoding="utf-8", newline="\n")


def existing_submissions(outdir):
    """{submission id: folder} for folders already saved (a complete info.json is the marker)."""
    found = {}
    for folder in outdir.iterdir():
        m = re.match(r"(\d+) - ", folder.name)
        if m and folder.is_dir() and (folder / "info.json").exists():
            found[m.group(1)] = folder
    return found


def process_batch(ib, ids, outdir, want_files, update=False, saved=None):
    """Fetch metadata, write the folder + txt + json (only what is missing); return download jobs."""
    d = ib.call("api_submissions.php", {"submission_ids": ",".join(ids),
                                        "show_description": "yes", "show_writing": "yes",
                                        "show_pools": "yes"})
    jobs = []
    for s in d.get("submissions", []):
        sid_ = str(s["submission_id"])
        folder = (saved or {}).get(sid_) or outdir / f"{sid_} - {safe_name(s.get('title'))}"
        folder.mkdir(parents=True, exist_ok=True)
        txt = next(folder.glob("* - *.txt"), None) if update else None   # keep the existing name
        write_once(txt or folder / f"{folder.name}.txt", build_text(s), update)
        write_once(folder / "info.json", json.dumps(s, ensure_ascii=False, indent=2), update)  # last = "complete" marker
        if want_files:
            jobs += make_jobs(s, folder)
    return jobs


def jobs_from_saved(folder):
    """Rebuild the download jobs of an already saved submission from its info.json."""
    try:
        s = json.loads((folder / "info.json").read_text(encoding="utf-8"))
    except Exception:
        return []
    return make_jobs(s, folder)


_local = threading.local()


def _client():
    """One connection pool per worker thread, reused for every file (keep-alive),
    so small files don't each pay for a new HTTPS handshake."""
    c = getattr(_local, "client", None)
    if c is None:
        c = _local.client = httpx.Client(timeout=httpx.Timeout(30, read=180),
                                         follow_redirects=True,
                                         headers={"User-Agent": "IB-Backup/1.0",
                                                  "Referer": REFERER})
    return c


def download(job, sid, tries=3):
    url, path = job
    if is_done(path):
        return "skipped"
    part = path.with_name(path.name + ".part")
    last = None
    for attempt in range(tries):
        try:
            params = {"sid": sid} if ("/private_files/" in url or "/private_thumbnails/" in url) else None   # sid only for private files
            with _client().stream("GET", url, params=params) as r:
                r.raise_for_status()
                with open(part, "wb") as fh:
                    for chunk in r.iter_bytes(1 << 16):
                        fh.write(chunk)
            part.replace(path)
            return "ok"
        except Exception as e:
            last = e
            _local.client = None                              # drop a possibly broken connection
            time.sleep(2 * (attempt + 1))
    part.unlink(missing_ok=True)
    return f"FAILED ({last}): {url}"


def find_aria2():
    """Command (list) that runs aria2c: the 'aria2' package installed by uv (python -m aria2c),
    else aria2c on PATH, else aria2c(.exe) next to this script. None = use plain Python."""
    if not USE_ARIA2:
        return None
    try:
        r = subprocess.run([sys.executable, "-m", "aria2c", "--version"],
                           capture_output=True, timeout=30)
        if r.returncode == 0:
            return [sys.executable, "-m", "aria2c"]
    except Exception:
        pass
    for cand in (shutil.which("aria2c"), HERE / "aria2c.exe", HERE / "aria2c"):
        if cand and Path(cand).exists():
            return [str(cand)]
    return None


def is_done(path):
    """A file counts as downloaded if it exists, isn't empty and has no aria2 control file."""
    return path.exists() and path.stat().st_size > 0 and not Path(str(path) + ".aria2").exists()


def run_aria2(aria2, jobs, workdir, sid=None):
    """Download all pending jobs with one aria2c run. Returns the jobs still not done."""
    pending = [j for j in jobs if not is_done(j[1])]
    if not pending:
        return []
    listing = workdir / "aria2-list.txt"
    with open(listing, "w", encoding="utf-8", newline="\n") as f:
        for url, path in pending:
            if sid and ("/private_files/" in url or "/private_thumbnails/" in url):                 # private files need the session
                url += ("&" if "?" in url else "?") + f"sid={sid}"
            f.write(f"{url}\n  dir={path.parent}\n  out={path.name}\n")
    cmd = [*aria2, f"--input-file={listing}",
           f"--max-concurrent-downloads={DOWNLOAD_WORKERS}",
           "--max-connection-per-server=1", "--split=1",       # many small files: parallel files, not parts
           "--continue=true", "--auto-file-renaming=false", "--allow-overwrite=false",
           "--file-allocation=none", "--max-tries=3", "--retry-wait=3",
           "--connect-timeout=30", "--timeout=120",
           "--user-agent=IB-Backup/1.0", f"--referer={REFERER}",
           "--enable-color=false", f"--log={ARIA2_LOG}", "--log-level=warn",
           "--console-log-level=warn", "--summary-interval=10", "--download-result=hide"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace")
    for line in proc.stdout:                                     # aria2's progress: screen + log
        print(line, end="")
    proc.wait()
    listing.unlink(missing_ok=True)
    return [j for j in pending if not is_done(j[1])]


def read_queue():
    """queue.txt: line 1 yes/no (download files?), line 2 yes/no (update saved?), then usernames."""
    rows = [l.strip() for l in QUEUE_FILE.read_text(encoding="utf-8-sig").splitlines()]
    rows = [l for l in rows if l and not l.startswith("#")]
    if not rows:
        return None, False, []
    yes, no = ("yes", "y", "true", "1"), ("no", "n", "false", "0")
    flags = []
    for n, row in enumerate(rows[:2], 1):
        v = row.lower().split("=")[-1].strip()
        if v not in yes + no:
            sys.exit(f"Line {n} of {QUEUE_FILE.name} must be yes or no (see the comments in the file), "
                     f"not: {row}")
        flags.append(v in yes)
    if len(flags) < 2:
        flags.append(False)
    want_files, update = flags
    users, seen = [], set()
    for u in rows[2:]:
        u = u.rstrip("/").split("/")[-1].lstrip("@").strip()
        if u and u.lower() not in seen:
            seen.add(u.lower())
            users.append(u)
    return want_files, update, users


def download_files(ib, aria2, jobs, outdir):
    """Download every job not already in place; returns the number of failures."""
    total = len(jobs)
    pending = [j for j in jobs if not is_done(j[1])]
    print(f"  {total} files, {total - len(pending)} already there, {len(pending)} to download")
    if not pending:
        return 0
    todo = pending
    if aria2:
        print(f"  downloading with aria2 ({DOWNLOAD_WORKERS} at a time)...")
        todo = run_aria2(aria2, pending, outdir, ib.sid)
        if todo:
            print(f"  {len(todo)} file(s) not finished by aria2, retrying them with Python...")
    else:
        print(f"  downloading with Python ({DOWNLOAD_WORKERS} at a time)"
              f"{'' if not USE_ARIA2 else ' (aria2c not found)'}...")
    failed = []
    if todo:
        with ThreadPoolExecutor(max_workers=DOWNLOAD_WORKERS) as pool:
            for n, res in enumerate(pool.map(lambda j: download(j, ib.sid), todo), 1):
                if res not in ("ok", "skipped"):
                    failed.append(res)
                if n % 20 == 0 or n == len(todo):
                    print(f"    {n}/{len(todo)}")
    failed_file = outdir / "failed.txt"
    if failed:
        failed_file.write_text("\n".join(failed), encoding="utf-8")
        print(f"  {len(failed)} failed, listed in {failed_file}. Run again to retry them.")
        for line in failed[:10]:                       # the reason goes into the log too
            print("    " + line[:300])
        if len(failed) > 10:
            print(f"    ... and {len(failed) - 10} more (see failed.txt)")
    else:
        failed_file.unlink(missing_ok=True)
    return len(failed)


def backup_user(ib, aria2, target, want_files, update=False):
    """Save one user. Returns (submissions, new submissions, failed files)."""
    print(f"\n=== {target} ===")
    ids = list_submission_ids(ib, target)
    if not ids:
        print("  No submissions found (check the spelling of the username).")
        return 0, 0, 0
    outdir = OUTPUT_DIR / safe_name(target)
    outdir.mkdir(parents=True, exist_ok=True)

    saved = existing_submissions(outdir)
    new_ids = [i for i in ids if i not in saved]
    fetch = ids if update else new_ids              # update = ask the API about everything again
    print(f"  {len(ids)} submissions: {len(ids) - len(new_ids)} already saved, {len(new_ids)} new"
          f"{' (updating saved ones too)' if update else ''}")

    jobs = []
    if want_files and not update:
        for i in ids:
            if i in saved:
                jobs += jobs_from_saved(saved[i])       # finish files of earlier/interrupted runs
    batches = [fetch[i:i + BATCH] for i in range(0, len(fetch), BATCH)]
    with ThreadPoolExecutor(max_workers=META_WORKERS) as pool:
        for n, j in enumerate(pool.map(lambda b: process_batch(ib, b, outdir, want_files, update, saved), batches), 1):
            jobs += j
            print(f"  details {n}/{len(batches)} done")

    failed = download_files(ib, aria2, jobs, outdir) if want_files else 0
    print(f"  Folder: {outdir}")
    return len(ids), len(new_ids), failed


def main():
    user, password = read_credentials()

    # Where do the usernames come from?
    if len(sys.argv) > 1:                                  # uv run IB-Backup.py name [text]
        users = [sys.argv[1].strip()]
        want_files = not (len(sys.argv) > 2 and sys.argv[2].lower() in ("text", "no", "n"))
        update = len(sys.argv) > 3 and sys.argv[3].lower() in ("update", "yes", "y")
    else:
        if not QUEUE_FILE.exists():
            QUEUE_FILE.write_text(QUEUE_TEMPLATE, encoding="utf-8")
            print(f"I created {QUEUE_FILE.name}: put the usernames there to download several at once.")
        want_files, update, users = read_queue()
        if not users:
            name = input("Inkbunny username to download (or fill in queue.txt and run again): ").strip()
            if not name:
                sys.exit("No username given.")
            users = [name]
            want_files = input("Download the files too (images, documents...)? [Y/n]: ").strip().lower() not in ("n", "no")
            update = False

    ib = IB(user, password)
    ib.login()
    print(f"Logged in as {user}. {len(users)} user(s) in the queue, "
          f"files: {'yes' if want_files else 'no'}, update saved: {'yes' if update else 'no'}.")
    if ib.mask and set(ib.mask) != {"1"}:
        print("Note: your account hides some rating levels (Mature/Adult), so those submissions "
              "won't appear.\n      Turn them on in Inkbunny Account Settings > Ratings for everything.")

    aria2 = find_aria2() if want_files else None
    if aria2:
        try:
            v = subprocess.run([*aria2, "--version"], capture_output=True, text=True, timeout=30).stdout
            print("Downloader: " + (v.splitlines()[0] if v else "aria2"))
        except Exception:
            print("Downloader: aria2 (version unknown)")
    elif want_files:
        print("Downloader: plain Python (aria2 not available)")
    summary = []
    for u in users:
        try:
            summary.append((u,) + backup_user(ib, aria2, u, want_files, update))
        except Exception as e:                            # one bad user must not stop the queue
            print(f"  ERROR with {u}: {e}")
            summary.append((u, 0, 0, -1))

    print("\n=== Summary ===")
    for u, total, new, failed in summary:
        note = "ERROR (see above)" if failed < 0 else f"{total} submissions, {new} new" + (f", {failed} files failed" if failed else "")
        print(f"  {u}: {note}")


if __name__ == "__main__":
    setup_logging()
    try:
        main()
    except SystemExit as e:
        if isinstance(e.code, str):
            print(f"\nStopped: {e.code}")
            sys.exit(1)
        raise
    except KeyboardInterrupt:
        print("\nInterrupted (Ctrl+C). Run again to continue where it stopped.")
    except Exception:
        traceback.print_exc()
        print("\nUNEXPECTED ERROR (details above). Please send the file log.txt to whoever made the script.")
        sys.exit(1)
    finally:
        print(f"Finished {datetime.now():%Y-%m-%d %H:%M:%S}. Log: {LOG_FILE}")
