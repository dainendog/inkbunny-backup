# /// script
# requires-python = ">=3.9"
# dependencies = ["httpx", "aria2>=0.0.1b0"]
# ///
"""
IB-Backup (the program itself)

People using the tool never need to open this file. They fill in the .txt files in the main
folder and double-click the numbered .bat files, which run this program like this:

    uv run app/IB-Backup.py backup      <- "1 - Back up.bat"
    uv run app/IB-Backup.py follows     <- "2 - Add everyone I follow.bat"

Advanced use from a terminal (in the main folder):
    uv run app/IB-Backup.py backup some_username     back up just that user, ignoring the list
    uv run app/IB-Backup.py gallery                  rebuild the gallery pages only

What it saves, for every submission of every user in "Who to back up.txt":

    Backups/<username>/
        Gallery.html                       open it to browse the backup in your browser
        <number> - <title>/
            <number> - <title>.txt         description, story text, tags and details
            info.json                      everything the site says about it
            <the files>                    images, documents, videos (original quality)
            thumbnail - ....jpg            only when the author uploaded a custom thumbnail

Rules it always follows:
  - It only READS from Inkbunny. It never changes anything on the site.
  - It never overwrites or deletes anything already saved on your computer.
  - Running it again continues where it stopped and only adds what is new.
"""

import html
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlparse

import httpx

BASE = "https://inkbunny.net/"
REFERER = "https://inkbunny.net"     # Inkbunny only serves files to requests that come "from" the site
APP_DIR = Path(__file__).resolve().parent
ROOT = APP_DIR.parent                 # the folder the person actually sees

LOGIN_FILE = ROOT / "Login.txt"
OLD_LOGIN_FILE = ROOT / "credentials.txt"      # older name, still accepted
WHO_FILE = ROOT / "Who to back up.txt"
OPTIONS_FILE = ROOT / "Options.txt"
OLD_QUEUE_FILE = ROOT / "queue.txt"            # older format, converted automatically
BACKUP_DIR = ROOT / "Backups"
OLD_BACKUP_DIR = ROOT / "output"               # older name, renamed automatically
LOG_FILE = ROOT / "Log.txt"
ARIA2_LOG = APP_DIR / "aria2-log.txt"
ALL_GALLERY = BACKUP_DIR / "Gallery - everyone.html"
TEXT_NAME = "post.txt"                 # the text file inside every submission folder
LAST_FILE = "Last backup.txt"          # in each person's folder: when and what was saved

META_WORKERS = 3          # parallel requests for submission details
BATCH = 100               # most submissions the site returns per request
LOG_MAX = 5_000_000       # bytes; a bigger log is moved to "Log (old).txt"
LOW_DISK_GB = 5           # warn when less than this is free on the drive
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")

# The person's own lines start under this line in "Who to back up.txt".
BELOW = "======= WRITE THE USERNAMES BELOW THIS LINE ======="
BELOW_LINE = re.compile(r"^\s*=+\s*WRITE THE USERNAMES BELOW THIS LINE\s*=+\s*$", re.I)


# ================================================================== text file templates
LOGIN_TEMPLATE = """\
# Your Inkbunny login. Write it right after the = sign, with no extra spaces.
# This file stays on your computer. It is only sent to Inkbunny, to log in.
#
# Your account also needs "Enable API Access" turned on (only once), here:
#   https://inkbunny.net/account.php#misc
#
username=
password=
"""

WHO_TEMPLATE = f"""\
WHO TO BACK UP
==============

Write the Inkbunny usernames you want to back up, one per line, under the line below.
It can be you, or anyone else.

  - A profile link works too, for example:  https://inkbunny.net/someone
  - Upper and lower case don't matter.
  - To skip someone for now without deleting the name, put a # in front of it:
        # someone
    A name with # in front is also never added back by "2 - Add everyone I follow.bat".
  - "2 - Add everyone I follow.bat" adds the people you follow to the end of this list.

Example (this one is just to look at, it is not used because it is above the line):
    some_artist
    https://inkbunny.net/another_artist
    # someone_i_skip_for_now

{BELOW}

"""

OPTIONS_TEMPLATE = """\
# OPTIONS
# You usually don't need to change anything here.
# Only change what comes after the = sign. Lines starting with # are just notes.

# Download the pictures and other files too?
#   yes = everything (pictures, documents, videos...)
#   no  = only the texts and details (fast, uses almost no space)
download_files = yes

# Look again at submissions you already have?
#   no  = only NEW submissions are added. Nothing already saved is touched. (fast)
#   yes = descriptions and details are read again and their text files rewritten,
#         and files the author added later are downloaded.
#   Files already on your computer are never downloaded again either way.
update_saved = no

# Also save the custom thumbnail, when the author uploaded one?
custom_thumbnails = yes

# Make a "Gallery.html" page for each user, to browse the backup in your browser?
make_gallery = yes

# ---- Advanced: only change these if you know why ----

# How many files are downloaded at the same time. Lower it (for example to 8)
# if downloads keep failing.
downloads_at_once = 20

# yes = keep Inkbunny's formatting codes like [b] and [url=...] in the saved text,
#       exactly as on the site.
# no  = turn them into plain text.
keep_bbcode = yes

# yes = use the fast downloader (aria2). no = use the simple one.
fast_downloads = yes
"""

TEMPLATES = {LOGIN_FILE: LOGIN_TEMPLATE, WHO_FILE: WHO_TEMPLATE, OPTIONS_FILE: OPTIONS_TEMPLATE}

DEFAULTS = {"download_files": "yes", "update_saved": "no", "custom_thumbnails": "yes",
            "make_gallery": "yes", "downloads_at_once": "20", "keep_bbcode": "yes",
            "fast_downloads": "yes"}


# ================================================================== small helpers
class Stop(Exception):
    """A problem the person can fix; shown as a plain message, without technical details."""


def stop(message):
    raise Stop(message)


def say(text=""):
    print(text, flush=True)


def nl(text):
    return (text or "").replace("\r\n", "\n").replace("\r", "\n")


def read_text(path):
    """Reads a text file saved by Notepad, whatever encoding it chose."""
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return nl(raw.decode(enc))
        except UnicodeDecodeError:
            pass
    return nl(raw.decode("utf-8", "replace"))


def write_text(path, text):
    """Text files the person opens: Windows line breaks, UTF-8."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(nl(text).replace("\n", "\r\n"), encoding="utf-8", newline="")


def safe_name(name, limit=100):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name or "").strip(" .")
    name = re.sub(r"\s+", " ", name)[:limit].strip(" .")
    return name or "untitled"


def clean_user(u):
    """'https://inkbunny.net/Someone/' or '@Someone' -> 'Someone'."""
    return u.strip().rstrip("/").split("/")[-1].lstrip("@").strip()


def ask_yes_no(question, default=True):
    hint = "Y/n" if default else "y/N"
    try:
        answer = input(f"{question} [{hint}]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        return default
    if not answer:
        return default
    return answer in ("y", "yes")


def open_in_explorer(path):
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(path))                      # noqa: S606 (opens the folder/page)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception:
        say(f"(Open it yourself: {path})")


def fmt(n):
    return f"{n:,}"


def count(n, word, many=None):
    """count(1, "file") -> "1 file", count(3, "file") -> "3 files"."""
    return f"{fmt(n)} {word if n == 1 else (many or word + 's')}"


# ================================================================== log
class Tee:
    """Shows text on screen and also writes it to Log.txt with the time.
    Progress lines (that rewrite themselves on screen) only go to the screen."""
    def __init__(self, stream, fh):
        self._stream, self._fh, self._start = stream, fh, True

    def write(self, text):
        try:
            self._stream.write(text)
        except Exception:
            pass
        if text.startswith("\r"):
            return len(text)
        try:
            for part in text.splitlines(keepends=True):
                if self._start:
                    self._fh.write(datetime.now().strftime("%H:%M:%S "))
                self._fh.write(part)
                self._start = part.endswith("\n")
        except Exception:
            pass
        return len(text)

    def log_only(self, text):
        try:
            self._fh.write(datetime.now().strftime("%H:%M:%S ") + text.rstrip("\n") + "\n")
        except Exception:
            pass

    def flush(self):
        try:
            self._stream.flush()
            self._fh.flush()
        except Exception:
            pass

    def __getattr__(self, name):
        return getattr(self._stream, name)


def log_only(text):
    """Details for Log.txt that would only confuse people on screen."""
    if isinstance(sys.stdout, Tee):
        sys.stdout.log_only(text)


def progress(text):
    """A line that keeps rewriting itself on screen (not written to the log)."""
    try:
        sys.stdout.write("\r" + text.ljust(70))
        sys.stdout.flush()
    except Exception:
        pass


def setup_logging(action):
    for st in (sys.stdout, sys.stderr):
        try:
            st.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    try:
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > LOG_MAX:
            LOG_FILE.replace(ROOT / "Log (old).txt")
        fh = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
    except Exception:
        return
    sys.stdout, sys.stderr = Tee(sys.stdout, fh), Tee(sys.stderr, fh)
    log_only("=" * 60)
    log_only(f"IB-Backup {action} started {datetime.now():%Y-%m-%d %H:%M:%S}")
    log_only(f"Python {platform.python_version()} on {platform.platform()}, httpx {httpx.__version__}")


# ================================================================== the person's files
def migrate_old_files():
    """Moves things from the older version of the tool to the new names, once."""
    notes = []
    if OLD_BACKUP_DIR.is_dir() and not BACKUP_DIR.exists():
        try:
            OLD_BACKUP_DIR.rename(BACKUP_DIR)
            notes.append('Your "output" folder is now called "Backups". Nothing inside was changed.')
        except OSError:
            pass
    if OLD_LOGIN_FILE.exists() and not LOGIN_FILE.exists():
        try:
            text = read_text(OLD_LOGIN_FILE)
            data = dict(l.split("=", 1) for l in text.split("\n") if "=" in l and not l.startswith("#"))
            user = data.get("username", "").strip()
            if user and not user.startswith("YOUR_"):
                write_text(LOGIN_FILE, LOGIN_TEMPLATE.replace("username=\n", f"username={user}\n")
                           .replace("password=\n", f"password={data.get('password', '')}\n"))
                OLD_LOGIN_FILE.unlink()
                notes.append('Your login was moved from "credentials.txt" to "Login.txt".')
        except Exception:
            pass
    if OLD_QUEUE_FILE.exists() and not WHO_FILE.exists():
        try:
            rows = [l.strip() for l in read_text(OLD_QUEUE_FILE).split("\n")]
            active = [l for l in rows if l and not l.startswith("#")]
            flags, names = active[:2], active[2:]
            examples = ("# some_username", "# another_username")
            skipped = [l for l in rows if re.match(r"^#\s*@?[\w.-]+$", l) and l not in examples]
            write_text(WHO_FILE, WHO_TEMPLATE + "\n".join(names + skipped) + "\n")
            if len(flags) == 2 and not OPTIONS_FILE.exists():
                yes = ("yes", "y", "true", "1")
                opts = OPTIONS_TEMPLATE.replace(
                    "download_files = yes", f"download_files = {'yes' if flags[0].lower() in yes else 'no'}"
                ).replace("update_saved = no", f"update_saved = {'yes' if flags[1].lower() in yes else 'no'}")
                write_text(OPTIONS_FILE, opts)
            OLD_QUEUE_FILE.replace(ROOT / "queue (old, already converted).txt")
            notes.append('Your list from "queue.txt" was moved to "Who to back up.txt".')
        except Exception:
            pass
    for n in notes:
        say(n)
    if notes:
        say()


def ensure_files():
    """Re-creates any of the person's files that went missing. Returns their names."""
    created = []
    for path, template in TEMPLATES.items():
        if not path.exists():
            write_text(path, template)
            created.append(path.name)
    return created


def read_login():
    path = LOGIN_FILE if LOGIN_FILE.exists() else OLD_LOGIN_FILE
    data = {}
    for line in read_text(path).split("\n"):
        if "=" not in line or line.lstrip().startswith("#"):
            continue
        key, value = line.split("=", 1)            # split on the FIRST = only
        data[key.strip().lower()] = value          # the password is kept exactly as typed
    user = data.get("username", "").strip()
    password = data.get("password", "")
    if not user or not password or user.startswith("YOUR_"):
        stop(f'Please open "{path.name}" and write your Inkbunny username and password '
             f"after the = signs. Then double-click the .bat file again.")
    return user, password


def read_options():
    opts = dict(DEFAULTS)
    if OPTIONS_FILE.exists():
        for line in read_text(OPTIONS_FILE).split("\n"):
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                opts[k.strip().lower()] = v.strip()

    def yes_no(key):
        v = opts.get(key, DEFAULTS[key]).lower()
        if v in ("yes", "y", "true", "1"):
            return True
        if v in ("no", "n", "false", "0"):
            return False
        stop(f'In "{OPTIONS_FILE.name}", {key} must be yes or no (it says: {v!r}).')

    try:
        workers = int(opts.get("downloads_at_once", "20"))
    except ValueError:
        stop(f'In "{OPTIONS_FILE.name}", downloads_at_once must be a number (for example 20).')
    return {"files": yes_no("download_files"), "update": yes_no("update_saved"),
            "thumbs": yes_no("custom_thumbnails"), "gallery": yes_no("make_gallery"),
            "keep_bbcode": yes_no("keep_bbcode"), "aria2": yes_no("fast_downloads"),
            "workers": max(1, min(workers, 32))}


def who_lines():
    """(all lines, index of the first line below the marker) of the list file."""
    lines = read_text(WHO_FILE).split("\n")
    for i, line in enumerate(lines):
        if BELOW_LINE.match(line):
            return lines, i + 1
    return lines, 0                                    # marker deleted: use the whole file


def read_who():
    lines, start = who_lines()
    users, seen = [], set()
    for line in lines[start:]:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        u = clean_user(line)
        if u and u.lower() not in seen:
            seen.add(u.lower())
            users.append(u)
    return users


# ================================================================== talking to Inkbunny
class IB:
    def __init__(self, username, password):
        self.client = httpx.Client(base_url=BASE, timeout=60, follow_redirects=True,
                                   headers={"User-Agent": "IB-Backup/2.0"})
        self.username, self.password = username, password
        self.sid, self.mask = None, ""

    def login(self):
        try:
            d = self.client.post("api_login.php", data={"username": self.username,
                                                        "password": self.password}).json()
        except httpx.HTTPError:
            stop("I could not reach Inkbunny. Check your internet connection and try again.")
        except ValueError:
            stop("Inkbunny gave an unexpected answer. The site may be down; try again later.")
        if "sid" not in d:
            log_only(f"login refused: {d}")
            stop(f"Inkbunny did not accept the login: {d.get('error_message', 'unknown reason')}\n"
                 f"Check:\n"
                 f'  - the username and password in "{LOGIN_FILE.name}" (no extra spaces at the end)\n'
                 f'  - that "Enable API Access" is turned on: https://inkbunny.net/account.php#misc')
        self.sid, self.mask = d["sid"], str(d.get("ratingsmask", ""))
        self.password = None                            # not needed anymore

    def call(self, endpoint, params, tries=4):
        last = None
        for attempt in range(tries):
            try:
                d = self.client.post(endpoint, data={"sid": self.sid, **params}).json()
                if isinstance(d, dict) and "error_message" in d:
                    raise RuntimeError(d["error_message"])
                return d
            except Exception as e:                      # network hiccup, odd answer, site error
                last = e
                log_only(f"{endpoint} attempt {attempt + 1} failed: {e}")
                time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(str(last))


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
        progress(f"  Looking for submissions... {fmt(len(ids))} found")
        page += 1
    progress("")
    sys.stdout.write("\r")
    log_only(f"{target}: {len(ids)} submissions found")
    return list(dict.fromkeys(ids))


# ================================================================== saving submissions
def plain_bbcode(text):
    """Inkbunny formatting codes -> plain text (used when keep_bbcode = no, and in the gallery)."""
    text = nl(text)
    text = re.sub(r"\[url=([^\]]+)\](.*?)\[/url\]", r"\2 (\1)", text, flags=re.I | re.S)
    text = re.sub(r"\[url\](.*?)\[/url\]", r"\1", text, flags=re.I | re.S)
    text = re.sub(r"\[(?:name|iconname|nameicon)\](.*?)\[/(?:name|iconname|nameicon)\]",
                  r"\1", text, flags=re.I | re.S)
    text = re.sub(r"\[\w*thumb\](\d+)\[/\w*thumb\]", r"https://inkbunny.net/s/\1", text, flags=re.I)
    text = re.sub(r"\[hr\]", "\n" + "-" * 40 + "\n", text, flags=re.I)
    tags = ("b|i|u|s|q|left|center|right|justify|sub|sup|large|small|color|size|font|bg|"
            "t|spoiler|quote|code|list|\\*|bullet|indent|ol|ul|li")
    return re.sub(rf"\[/?(?:{tags})(?:=[^\]]*)?\]", "", text, flags=re.I).strip()


def build_text(s, keep_bbcode):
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
    conv = (lambda t: nl(t).strip()) if keep_bbcode else plain_bbcode
    desc, story = conv(s.get("description", "")), conv(s.get("writing", ""))
    if desc:
        parts.append("=== DESCRIPTION ===\n" + desc)
    if story:
        parts.append("=== STORY ===\n" + story)
    return "\n\n".join(parts) + "\n"


def thumb_ext(url):
    suffix = Path(urlparse(url).path).suffix.lower()
    return suffix if suffix in (".jpg", ".jpeg", ".png", ".gif", ".webp") else ".jpg"


def custom_thumb(d):
    """URL of the thumbnail the author uploaded, for a submission or a file (else None).
    A thumbnail is custom when its address differs from the automatic ("_noncustom") one."""
    for size in ("huge", "large", "medium"):
        url, auto = d.get(f"thumbnail_url_{size}"), d.get(f"thumbnail_url_{size}_noncustom")
        if url and auto:
            return url if url != auto else None
    return None


def file_names(s, folder):
    """[(file entry, path on disk)] for a submission's files, in page order."""
    used, out = set(), []
    files = s.get("files", [])
    for i, f in enumerate(files, 1):
        url = f.get("file_url_full")
        if not url:
            continue
        name = safe_name(f.get("file_name") or f"file_{f.get('file_id', i)}", 150)
        if len(files) > 1:                               # keep page order (comics, series)
            plain, numbered = name, f"{i:02d} - {name}"
            # a name already on disk wins, so a submission that gained files later
            # doesn't get its first file renamed and downloaded twice
            name = plain if ((folder / plain).exists() and not (folder / numbered).exists()) else numbered
        if name in used:
            name = f"{f.get('file_id', i)} - {name}"
        used.add(name)
        out.append((f, folder / name))
    return out


def make_jobs(s, folder, thumbs):
    """Download jobs (address, destination) for one submission's files (and custom thumbnails)."""
    pairs = file_names(s, folder)
    jobs = [(f["file_url_full"], path) for f, path in pairs]
    names = [(f, path.name) for f, path in pairs]
    if thumbs:
        seen = set()
        for f, name in names:                            # custom thumbnail of each file
            u = custom_thumb(f)
            if u and u not in seen:
                seen.add(u)
                jobs.append((u, folder / f"thumbnail - {safe_name(Path(name).stem, 120)}{thumb_ext(u)}"))
        u = custom_thumb(s)                              # custom thumbnail of the submission
        if u and u not in seen:
            jobs.append((u, folder / f"thumbnail - custom{thumb_ext(u)}"))
    return jobs


def write_once(path, text, overwrite=False):
    if overwrite or not path.exists():
        path.write_text(text, encoding="utf-8", newline="\n")


def existing_submissions(outdir):
    """{submission number: folder} for submissions already saved (info.json marks it complete)."""
    found = {}
    for folder in outdir.iterdir():
        m = re.match(r"(\d+) - ", folder.name)
        if m and folder.is_dir() and (folder / "info.json").exists():
            found[m.group(1)] = folder
    return found


def process_batch(ib, ids, outdir, opts, saved):
    """Fetches details, writes the folder + txt + json (only what is missing); returns download jobs."""
    d = ib.call("api_submissions.php", {"submission_ids": ",".join(ids),
                                        "show_description": "yes", "show_writing": "yes",
                                        "show_pools": "yes"})
    jobs = []
    for s in d.get("submissions", []):
        sid = str(s["submission_id"])
        folder = saved.get(sid) or outdir / f"{sid} - {safe_name(s.get('title'))}"
        folder.mkdir(parents=True, exist_ok=True)
        rename_old_text(folder)
        write_once(folder / TEXT_NAME, build_text(s, opts["keep_bbcode"]), opts["update"])
        write_once(folder / "info.json", json.dumps(s, ensure_ascii=False, indent=2), opts["update"])
        if opts["files"]:
            jobs += make_jobs(s, folder, opts["thumbs"])
    return jobs


def rename_old_text(folder):
    """Older versions named the text file like the folder; it is now always post.txt."""
    old, new = folder / f"{folder.name}.txt", folder / TEXT_NAME
    if old.exists() and not new.exists():
        try:
            old.replace(new)
        except OSError:
            pass


def save_avatar(outdir, refresh=False):
    """Saves the person's avatar as avatar.<ext> in their folder (taken from any saved info.json)."""
    have = [p for p in outdir.glob("avatar.*") if p.suffix.lower() in IMAGE_EXT]
    if have and not refresh:
        return
    url = None
    for info in sorted(outdir.glob("*/info.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:20]:
        try:
            s = json.loads(info.read_text(encoding="utf-8"))
        except Exception:
            continue
        url = s.get("user_icon_url_large") or s.get("user_icon_url_medium") or s.get("user_icon_url_small")
        if url:
            break
    if not url:
        return
    tmp = outdir / "avatar.download"
    tmp.unlink(missing_ok=True)
    if download((url, tmp), None) != "ok":
        log_only(f"avatar for {outdir.name} could not be downloaded: {url}")
        return
    for p in have:
        p.unlink(missing_ok=True)
    tmp.replace(outdir / f"avatar{thumb_ext(url)}")


def avatar_of(outdir):
    return next((p for p in sorted(outdir.glob("avatar.*")) if p.suffix.lower() in IMAGE_EXT), None)


def last_backup(outdir):
    """The date line from Last backup.txt, or ''."""
    try:
        first = read_text(outdir / LAST_FILE).split("\n")[0]
        return first.split(":", 1)[1].strip() if first.lower().startswith("last backup") else ""
    except Exception:
        return ""


DATE_RE = re.compile(r"(\d{4})-(\d\d)-(\d\d)[ T](\d\d):(\d\d)(?::(\d\d))?(?:\.\d+)?\s*(?:([+-])(\d\d):?(\d\d)?)?")


def site_time(text):
    """'2026-01-05 20:57:44.65+00' (the site's format) -> seconds since 1970, or None."""
    m = DATE_RE.search(text or "")
    if not m:
        return None
    y, mo, d, h, mi = (int(x) for x in m.groups()[:5])
    sec = int(m.group(6) or 0)
    off = (int(m.group(8) or 0) * 3600 + int(m.group(9) or 0) * 60) * (-1 if m.group(7) == "-" else 1)
    try:
        return datetime(y, mo, d, h, mi, sec, tzinfo=timezone.utc).timestamp() - off
    except ValueError:
        return None


def set_time(path, when):
    """Sets the 'Date modified' Windows shows, when it is different."""
    try:
        if when and path.exists() and abs(path.stat().st_mtime - when) > 1:
            os.utime(path, (when, when))
    except OSError as e:
        log_only(f"could not set the date of {path}: {e}")


def apply_dates(folder):
    """Gives a submission folder and its files the dates they have on Inkbunny:
    each file the day it was uploaded, post.txt and info.json the day the submission was
    published, and the folder the day its newest file was uploaded (or published)."""
    try:
        s = json.loads((folder / "info.json").read_text(encoding="utf-8"))
    except Exception:
        return
    published = site_time(s.get("create_datetime"))
    newest = site_time(s.get("last_file_update_datetime")) or published
    for f, path in file_names(s, folder):
        when = site_time(f.get("create_datetime")) or published
        set_time(path, when)
        stem = safe_name(path.stem, 120)
        for thumb in folder.glob(f"thumbnail - {glob_escape(stem)}.*"):
            set_time(thumb, when)
    for thumb in folder.glob("thumbnail - custom.*"):
        set_time(thumb, published)
    for name in (TEXT_NAME, "info.json"):
        set_time(folder / name, published)
    set_time(folder, newest)                            # last: changing files inside resets it


def glob_escape(text):
    return re.sub(r"([\[\]*?])", r"[\1]", text)


def jobs_from_saved(folder, thumbs):
    try:
        s = json.loads((folder / "info.json").read_text(encoding="utf-8"))
    except Exception:
        return []
    return make_jobs(s, folder, thumbs)


# ================================================================== downloading
_local = threading.local()


def _client():
    """One connection per worker, reused for every file, so small files download faster."""
    c = getattr(_local, "client", None)
    if c is None:
        c = _local.client = httpx.Client(timeout=httpx.Timeout(30, read=180), follow_redirects=True,
                                         headers={"User-Agent": "IB-Backup/2.0", "Referer": REFERER})
    return c


def is_done(path):
    """Downloaded = exists, isn't empty, and aria2 isn't still working on it."""
    return path.exists() and path.stat().st_size > 0 and not Path(str(path) + ".aria2").exists()


def private(url):
    return "/private_files/" in url or "/private_thumbnails/" in url


def download(job, sid, tries=3):
    url, path = job
    if is_done(path):
        return "ok"
    part = path.with_name(path.name + ".part")
    last = None
    for attempt in range(tries):
        try:
            params = {"sid": sid} if private(url) else None
            with _client().stream("GET", url, params=params) as r:
                r.raise_for_status()
                with open(part, "wb") as fh:
                    for chunk in r.iter_bytes(1 << 16):
                        fh.write(chunk)
            part.replace(path)
            return "ok"
        except Exception as e:
            last = e
            _local.client = None                        # drop a possibly broken connection
            time.sleep(2 * (attempt + 1))
    part.unlink(missing_ok=True)
    return f"{last}  {url}"


def find_aria2():
    """Command that runs aria2: the copy uv installs, else one on the computer, else None."""
    try:
        r = subprocess.run([sys.executable, "-m", "aria2c", "--version"],
                           capture_output=True, timeout=30)
        if r.returncode == 0:
            log_only("aria2: " + r.stdout.decode(errors="replace").splitlines()[0])
            return [sys.executable, "-m", "aria2c"]
    except Exception:
        pass
    for cand in (shutil.which("aria2c"), APP_DIR / "aria2c.exe"):
        if cand and Path(cand).exists():
            return [str(cand)]
    return None


def run_aria2(aria2, jobs, workdir, sid, workers, done_before, total):
    """Downloads with aria2 while showing one progress line. Returns the jobs still missing."""
    listing = workdir / "aria2-list.txt"
    with open(listing, "w", encoding="utf-8", newline="\n") as f:
        for url, path in jobs:
            if sid and private(url):
                url += ("&" if "?" in url else "?") + f"sid={sid}"
            f.write(f"{url}\n  dir={path.parent}\n  out={path.name}\n")
    cmd = [*aria2, f"--input-file={listing}", f"--max-concurrent-downloads={workers}",
           "--max-connection-per-server=1", "--split=1",
           "--continue=true", "--auto-file-renaming=false", "--allow-overwrite=false",
           "--file-allocation=none", "--max-tries=3", "--retry-wait=3",
           "--connect-timeout=30", "--timeout=120",
           "--user-agent=IB-Backup/2.0", f"--referer={REFERER}",
           "--enable-color=false", f"--log={ARIA2_LOG}", "--log-level=warn",
           "--console-log-level=error", "--summary-interval=0", "--download-result=hide",
           "--quiet=true"]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        while proc.poll() is None:
            time.sleep(1)
            done = done_before + sum(1 for _, p in jobs if is_done(p))
            progress(f"  Downloading: {fmt(done)} of {fmt(total)} files")
    except KeyboardInterrupt:
        proc.terminate()
        raise
    finally:
        listing.unlink(missing_ok=True)
    return [j for j in jobs if not is_done(j[1])]


def download_files(ib, aria2, jobs, outdir, workers):
    """Downloads every file not already there. Returns the list of failures."""
    total = len(jobs)
    pending = [j for j in jobs if not is_done(j[1])]
    done_before = total - len(pending)
    if not pending:
        say(f"  All {fmt(total)} files are already saved.")
        return []
    say(f"  {count(total, 'file')}: {fmt(done_before)} already saved, {fmt(len(pending))} to download.")
    todo = pending
    if aria2:
        todo = run_aria2(aria2, pending, outdir, ib.sid, workers, done_before, total)
        if todo:
            log_only(f"{len(todo)} file(s) not finished by aria2, retrying with the simple downloader")
    failed = []
    if todo:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            done = total - len(todo)
            for res in pool.map(lambda j: download(j, ib.sid), todo):
                if res == "ok":
                    done += 1
                else:
                    failed.append(res)
                progress(f"  Downloading: {fmt(done)} of {fmt(total)} files")
    progress(f"  Downloading: {fmt(total - len(failed))} of {fmt(total)} files")
    say()
    return failed


# ================================================================== gallery pages
GALLERY_CSS = """
:root{color-scheme:dark;--bg:#181818;--surface:#222222;--surface-2:#1d1d1d;--border:#333333;
--text:#ece6df;--muted:#a59e96;--accent:#d0843c;--on-accent:#ffffff}
*{box-sizing:border-box}
body{margin:0;font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Oxygen-Sans,Ubuntu,Cantarell,"Helvetica Neue",sans-serif;
background:var(--bg);color:var(--text)}
header{position:sticky;top:0;background:rgba(24,24,24,.94);backdrop-filter:blur(6px);padding:14px 20px;
border-bottom:1px solid var(--border);display:flex;gap:14px;align-items:center;flex-wrap:wrap;z-index:2}
h1{font-size:20px;margin:0}.count{color:var(--muted)}
input{flex:1;min-width:200px;padding:8px 12px;border-radius:6px;border:1px solid var(--border);
background:var(--surface);color:inherit;font:inherit}
input:focus{outline:none;border-color:var(--accent)}
main{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:16px;padding:20px}
.card{background:var(--surface);border:1px solid var(--border);border-radius:12px;overflow:hidden;display:flex;
flex-direction:column;text-decoration:none;color:inherit;transition:border-color .15s}
.card:hover{border-color:var(--accent)}
.pic{aspect-ratio:1;background:var(--surface-2);display:flex;align-items:center;justify-content:center;
color:var(--muted);font-size:13px;text-transform:uppercase;letter-spacing:.05em}
.pic img{width:100%;height:100%;object-fit:cover}
.info{padding:10px 12px}.title{font-weight:600;overflow-wrap:anywhere}
.meta{color:var(--muted);font-size:12.5px;margin-top:2px}
.desc{color:#cfc8c0;font-size:13px;margin-top:6px;display:-webkit-box;-webkit-line-clamp:3;
-webkit-box-orient:vertical;overflow:hidden}
.links{display:flex;gap:12px;padding:0 12px 10px;font-size:13px}
.links a{color:var(--accent);text-decoration:none}.links a:hover{text-decoration:underline}
.avatar{width:44px;height:44px;border-radius:50%;object-fit:cover;flex:none;background:var(--border)}
.person{flex-direction:row;align-items:center;gap:12px;padding:12px}.person .info{padding:0}
.person .avatar{width:56px;height:56px}
.blank{display:flex;align-items:center;justify-content:center;font-weight:700;color:var(--on-accent);
background:var(--accent);font-size:22px}
.back{color:var(--accent);text-decoration:none;font-size:14px;padding:6px 12px;border:1px solid var(--border);
border-radius:6px;white-space:nowrap}.back:hover{border-color:var(--accent)}
.pic{position:relative}
.pages{position:absolute;right:8px;bottom:8px;background:rgba(24,24,24,.85);color:var(--text);
border:1px solid var(--border);border-radius:6px;padding:2px 8px;font-size:12px;text-transform:none;letter-spacing:0}
.lb{position:fixed;inset:0;background:rgba(12,12,12,.95);display:none;flex-direction:column;z-index:10}
.lb.on{display:flex}
.lb-bar{display:flex;align-items:center;gap:16px;padding:12px 18px;border-bottom:1px solid var(--border)}
.lb-t{font-weight:600;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.lb-n{color:var(--muted)}
.lb-open{color:var(--accent);text-decoration:none;font-size:14px}.lb-open:hover{text-decoration:underline}
.lb button{background:var(--surface);color:var(--text);border:1px solid var(--border);border-radius:6px;
cursor:pointer;font:inherit}
.lb button:hover{border-color:var(--accent);color:var(--accent)}
.lb-x{width:36px;height:36px;font-size:16px}
.lb-stage{flex:1;display:flex;align-items:center;justify-content:center;gap:14px;padding:16px;min-height:0}
.lb-stage img{max-width:calc(100vw - 150px);max-height:100%;object-fit:contain;cursor:pointer}
.lb-prev,.lb-next{width:48px;height:64px;font-size:34px;line-height:1;flex:none}
.lb.one .lb-prev,.lb.one .lb-next{visibility:hidden}.lb.one .lb-stage img{cursor:default}
@media (max-width:600px){.lb-stage img{max-width:calc(100vw - 110px)}.lb-prev,.lb-next{width:36px}}
.hide{display:none}footer{color:var(--muted);padding:4px 20px 28px;font-size:13px;line-height:1.7}
footer a{color:var(--accent);text-decoration:none}footer a:hover{text-decoration:underline}
"""

CREDIT = ('Saved with <a href="https://github.com/dainendog/inkbunny-backup" target="_blank" '
          'rel="noopener">IB-Backup</a>, created by <a href="https://dainendog.com" target="_blank" '
          'rel="noopener">Dainen the Dog</a>.')


def footer(instructions):
    return f"<footer>{instructions}<br>{CREDIT}</footer>"


GALLERY_JS = """
const q=document.getElementById('q'),cards=[...document.querySelectorAll('.card')],c=document.getElementById('n');
q.addEventListener('input',()=>{const t=q.value.toLowerCase();let n=0;
cards.forEach(e=>{const s=!t||e.dataset.s.includes(t);e.classList.toggle('hide',!s);if(s)n++});
c.textContent=n+' of '+cards.length});
/* Viewer: shows every picture of a submission, with arrows to go through the pages. */
const lb=document.getElementById('lb'),lbImg=lb.querySelector('img'),lbN=lb.querySelector('.lb-n'),
lbT=lb.querySelector('.lb-t'),lbO=lb.querySelector('.lb-open');let pics=[],at=0;
function show(i){at=(i+pics.length)%pics.length;lbImg.src=pics[at];lbO.href=pics[at];
lbN.textContent=pics.length>1?(at+1)+' / '+pics.length:'';lb.classList.toggle('one',pics.length<2);
if(pics.length>1){new Image().src=pics[(at+1)%pics.length]}}
function shut(){lb.classList.remove('on');lbImg.removeAttribute('src');document.body.style.overflow=''}
document.querySelectorAll('.pic[data-pics]').forEach(a=>a.addEventListener('click',e=>{
e.preventDefault();pics=JSON.parse(a.dataset.pics);lbT.textContent=a.dataset.title;
lb.classList.add('on');document.body.style.overflow='hidden';show(0)}));
lb.querySelector('.lb-prev').onclick=e=>{e.stopPropagation();show(at-1)};
lb.querySelector('.lb-next').onclick=e=>{e.stopPropagation();show(at+1)};
lb.querySelector('.lb-x').onclick=shut;
lb.addEventListener('click',e=>{if(e.target===lb||e.target.classList.contains('lb-stage'))shut()});
lbImg.addEventListener('click',e=>{e.stopPropagation();if(pics.length>1)show(at+1)});
document.addEventListener('keydown',e=>{if(!lb.classList.contains('on'))return;
if(e.key==='Escape')shut();else if(e.key==='ArrowRight')show(at+1);else if(e.key==='ArrowLeft')show(at-1)});
"""

VIEWER_HTML = (
    '<div id="lb" class="lb"><div class="lb-bar"><span class="lb-t"></span><span class="lb-n"></span>'
    '<a class="lb-open" target="_blank" rel="noopener">Open file</a><button class="lb-x" title="Close (Esc)">&#10005;</button></div>'
    '<div class="lb-stage"><button class="lb-prev" title="Previous (left arrow)">&#8249;</button><img alt="">'
    '<button class="lb-next" title="Next (right arrow)">&#8250;</button></div></div>')


def rel(path, base):
    """Link from base folder to path, safe for the browser."""
    return "/".join(quote(p) for p in path.relative_to(base).parts)


def page_order(path):
    """'2 - x.png' before '10 - x.png' (numbers compared as numbers)."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", path.name)]


def build_gallery(outdir, username):
    """Writes Gallery.html in the user's folder from the saved submissions."""
    cards = []
    for folder in sorted(outdir.iterdir(), key=lambda p: -int(re.match(r"(\d+)", p.name).group(1))
                         if re.match(r"\d+ - ", p.name) else 0):
        info = folder / "info.json"
        if not (folder.is_dir() and info.exists()):
            continue
        try:
            s = json.loads(info.read_text(encoding="utf-8"))
        except Exception:
            continue
        files = sorted((p for p in folder.iterdir() if p.is_file()), key=page_order)
        thumbs = [p for p in files if p.name.startswith("thumbnail - ") and p.suffix.lower() in IMAGE_EXT]
        images = [p for p in files if p.suffix.lower() in IMAGE_EXT and not p.name.startswith("thumbnail - ")]
        pic = (thumbs or images or [None])[0]
        txt = folder / TEXT_NAME if (folder / TEXT_NAME).exists() else next((p for p in files if p.suffix == ".txt"), None)
        first = images[0] if images else next((p for p in files if p.suffix.lower() not in
                                               (".txt", ".json") and not p.name.startswith("thumbnail - ")), None)
        title = s.get("title") or "untitled"
        desc = plain_bbcode(s.get("description", ""))[:300]
        date = (s.get("create_datetime") or "")[:10]
        kind = s.get("type_name") or ""
        tags = " ".join(k.get("keyword_name", "") for k in s.get("keywords", []))
        search = html.escape(f"{title} {desc} {tags} {kind}".lower(), quote=True)
        n_files = len(s.get("files", []))
        pages = (f'<span class="pages">{len(images)} pictures</span>' if len(images) > 1 else "")
        img = (f'<img loading="lazy" src="{rel(pic, outdir)}" alt="">{pages}' if pic
               else html.escape(kind or "no picture"))
        main_link = rel(first, outdir) if first else rel(folder, outdir) + "/"
        viewer = ""
        if images:                                     # pictures open in the viewer, in page order
            pics = json.dumps([rel(p, outdir) for p in images])
            viewer = (f' data-pics="{html.escape(pics, quote=True)}"'
                      f' data-title="{html.escape(title, quote=True)}"')
        links = [f'<a href="{rel(folder, outdir)}/">Folder</a>']
        if txt:
            links.append(f'<a href="{rel(txt, outdir)}">Text</a>')
        links.append(f'<a href="https://inkbunny.net/s/{s.get("submission_id")}">Inkbunny</a>')
        cards.append(
            f'<div class="card" data-s="{search}"><a class="pic" href="{main_link}"{viewer}>{img}</a>'
            f'<div class="info"><div class="title">{html.escape(title)}</div>'
            f'<div class="meta">{html.escape(date)} · {html.escape(kind)}'
            f'{f" · {n_files} files" if n_files > 1 else ""}</div>'
            f'<div class="desc">{html.escape(desc)}</div></div>'
            f'<div class="links">{"".join(links)}</div></div>')
    av, last = avatar_of(outdir), last_backup(outdir)
    avatar_html = f'<img class="avatar" src="{rel(av, outdir)}" alt="">' if av else ""
    last_html = f'<span class="count">Last backup: {html.escape(last)}</span>' if last else ""
    page = (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{html.escape(username)} - IB-Backup</title><style>{GALLERY_CSS}</style></head><body>'
            f'<header><a class="back" href="../{quote(ALL_GALLERY.name)}">&#8249; All backups</a>'
            f'{avatar_html}<h1>{html.escape(username)}</h1>'
            f'<span class="count" id="n">{count(len(cards), "submission")}</span>{last_html}'
            f'<input id="q" type="search" placeholder="Search titles, descriptions and tags"></header>'
            f'<main>{"".join(cards)}</main>'
            + footer('Click a picture to see all the pictures of that submission (use the arrows or the '
                     'arrow keys to go through them), "Folder" to see everything saved for it, or '
                     '"Inkbunny" to open it on the site.')
            + VIEWER_HTML + f'<script>{GALLERY_JS}</script></body></html>')
    (outdir / "Gallery.html").write_text(page, encoding="utf-8")
    return len(cards)


def build_all_gallery():
    """A small page in Backups/ linking to every user's gallery."""
    users = sorted((p for p in BACKUP_DIR.iterdir() if (p / "Gallery.html").exists()),
                   key=lambda p: p.name.lower())
    items = []
    for p in users:
        av, last = avatar_of(p), last_backup(p)
        pic = (f'<img class="avatar" src="{quote(p.name)}/{quote(av.name)}" alt="">' if av
               else f'<span class="avatar blank">{html.escape(p.name[:1].upper())}</span>')
        n = sum(1 for x in p.iterdir() if (x / "info.json").exists())
        items.append(f'<a class="card person" href="{quote(p.name)}/Gallery.html">{pic}<div class="info">'
                     f'<div class="title">{html.escape(p.name)}</div>'
                     f'<div class="meta">{count(n, "submission")}</div>'
                     + (f'<div class="meta">Last backup: {html.escape(last)}</div>' if last else "")
                     + '</div></a>')
    items = "".join(items)
    page = (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>IB-Backup</title>'
            f'<style>{GALLERY_CSS}main{{grid-template-columns:repeat(auto-fill,minmax(240px,1fr))}}</style>'
            f'</head><body><header><h1>Your backups</h1><span class="count">{count(len(users), 'person', 'people')}</span>'
            f'</header><main>{items}</main>'
            + footer("Click a name to open that person's gallery.") + '</body></html>')
    ALL_GALLERY.write_text(page, encoding="utf-8")


# ================================================================== backing up one user
def backup_user(ib, aria2, target, opts):
    """Saves one user. Returns (submissions, new submissions, failed files)."""
    say(f"\n=== {target} ===")
    ids = list_submission_ids(ib, target)
    if not ids:
        say("  No submissions found. Check the spelling of the name (or this user has none, or\n"
            "  hides them from your account's rating settings).")
        return 0, 0, 0
    outdir = BACKUP_DIR / safe_name(target)
    outdir.mkdir(parents=True, exist_ok=True)

    saved = existing_submissions(outdir)
    for folder in saved.values():
        rename_old_text(folder)
    new_ids = [i for i in ids if i not in saved]
    fetch = ids if opts["update"] else new_ids
    say(f"  {count(len(ids), 'submission')}: {fmt(len(ids) - len(new_ids))} already saved, {fmt(len(new_ids))} new.")

    jobs = []
    if opts["files"] and not opts["update"]:
        for i in ids:
            if i in saved:
                jobs += jobs_from_saved(saved[i], opts["thumbs"])   # finish earlier, interrupted runs
    batches = [fetch[i:i + BATCH] for i in range(0, len(fetch), BATCH)]
    if batches:
        done = 0
        with ThreadPoolExecutor(max_workers=META_WORKERS) as pool:
            for j in pool.map(lambda b: process_batch(ib, b, outdir, opts, saved), batches):
                jobs += j
                done += 1
                progress(f"  Reading details: {min(done * BATCH, len(fetch))} of {len(fetch)}")
        progress(f"  Reading details: {len(fetch)} of {len(fetch)}")
        say()

    failed = download_files(ib, aria2, jobs, outdir, opts["workers"]) if opts["files"] else []
    failed_file = outdir / "Failed downloads.txt"
    if failed:
        write_text(failed_file, "These files could not be downloaded. Run the backup again to retry them.\n\n"
                   + "\n".join(failed))
        for line in failed[:10]:
            log_only("failed: " + line[:300])
        say(f"  {count(len(failed), 'file')} could not be downloaded. Run the backup again later to retry them.")
    else:
        failed_file.unlink(missing_ok=True)

    for folder in existing_submissions(outdir).values():
        apply_dates(folder)
    try:
        save_avatar(outdir, refresh=opts["update"])
    except Exception as e:
        log_only(f"avatar for {target} failed: {e!r}")
    saved_now = len(existing_submissions(outdir))
    write_text(outdir / LAST_FILE,
               f"Last backup: {datetime.now():%Y-%m-%d %H:%M}\n"
               f"Submissions found on Inkbunny: {len(ids)}\n"
               f"Submissions saved in this folder: {saved_now}\n"
               f"New this time: {len(new_ids)}\n"
               f"Files that could not be downloaded: {len(failed)}\n")
    if opts["gallery"]:
        try:
            build_gallery(outdir, target)
        except Exception as e:
            log_only(f"gallery for {target} failed: {e!r}")
    return len(ids), len(new_ids), len(failed)


def low_disk_warning():
    try:
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(BACKUP_DIR).free / 1024 ** 3
    except Exception:
        return True
    if free >= LOW_DISK_GB:
        return True
    say(f"\nWarning: only {free:.1f} GB free on this drive. A big backup may not fit.")
    return ask_yes_no("Continue anyway?", default=False)


# ================================================================== the actions
def login():
    user, password = read_login()
    ib = IB(user, password)
    say("Logging in to Inkbunny...")
    ib.login()
    say(f"Logged in as {user}.")
    if ib.mask and set(ib.mask) != {"1"}:
        say("Note: your account hides some ratings (Mature or Adult), so submissions with those\n"
            "      ratings will NOT be saved. Turn them on in your Inkbunny settings if you want them.")
    return ib


def action_backup(args):
    created = ensure_files()
    opts = read_options()
    users = [clean_user(args[0])] if args else read_who()
    if LOGIN_FILE.name in created:
        stop(f'Welcome! I created "{LOGIN_FILE.name}" and the other files you need.\n'
             f'First, open "0 - START HERE.txt": it explains everything in a few steps.')
    read_login()                                          # first step of the guide: the login
    if not users:
        stop(f'There is nobody to back up yet. Open "{WHO_FILE.name}" and write at least one\n'
             f'Inkbunny username under the line, then double-click "1 - Back up.bat" again.\n'
             f'(Or double-click "2 - Add everyone I follow.bat" to fill it in for you.)')
    say(f"People to back up: {fmt(len(users))}   "
        f"Files: {'yes' if opts['files'] else 'only texts'}   "
        f"Update what is saved: {'yes' if opts['update'] else 'no'}")
    if opts["files"] and not low_disk_warning():
        return say("Cancelled. Nothing was downloaded.")
    ib = login()
    aria2 = find_aria2() if (opts["files"] and opts["aria2"]) else None
    log_only(f"options: {opts}, downloader: {'aria2' if aria2 else 'simple'}")

    summary = []
    for u in users:
        try:
            summary.append((u,) + backup_user(ib, aria2, u, opts))
        except RuntimeError as e:                          # one bad user must not stop the list
            log_only(f"{u}: {e!r}\n{traceback.format_exc()}")
            say(f"  Inkbunny did not answer as expected for {u}. Skipped; try again later.")
            summary.append((u, 0, 0, -1))
    if opts["gallery"]:
        try:
            build_all_gallery()
        except Exception as e:
            log_only(f"all-users gallery failed: {e!r}")

    say("\n" + "=" * 60)
    say("DONE")
    for u, total, new, failed in summary:
        if failed < 0:
            note = "could not be read this time"
        elif total == 0:
            note = "no submissions found"
        else:
            note = f"{count(total, 'submission')}, {fmt(new)} new" + (f", {count(failed, 'file')} failed" if failed else "")
        say(f"  {u}: {note}")
    if any(f > 0 for *_, f in summary):
        say("\nSome files failed. Just run the backup again later: it only retries what is missing.")
    say(f'\nEverything is in the "{BACKUP_DIR.name}" folder.')
    if opts["gallery"]:
        say(f'Open "{ALL_GALLERY.name}" there to browse your backups in the browser.')
    if ask_yes_no("\nOpen the Backups folder now?", default=True):
        open_in_explorer(BACKUP_DIR)


def action_follows(args):
    created = ensure_files()
    if LOGIN_FILE.name in created:
        stop(f'Welcome! I created "{LOGIN_FILE.name}" and the other files you need.\n'
             f'First, open "0 - START HERE.txt": it explains everything in a few steps.')
    ib = login()
    say("Reading the list of people you follow...")
    try:
        r = ib.call("api_watchlist.php", {"orderby": "alphabetical", "output_mode": "json"})
    except RuntimeError as e:
        stop(f"Inkbunny did not send the list of people you follow ({e}). Try again later.")
    watches = r.get("watches", []) if isinstance(r, dict) else []
    if isinstance(watches, dict):
        watches = watches.get("watch", [])
    if isinstance(watches, dict):
        watches = [watches]
    followed = [str(w.get("username", "")).strip() for w in watches if isinstance(w, dict)]
    followed = [n for n in followed if n]
    if not followed:
        return say("You don't follow anyone yet, so there is nothing to add.")

    lines, start = who_lines()
    have, skipped = set(), set()
    for line in lines[start:]:
        line = line.strip()
        m = re.match(r"^#\s*(\S+)\s*$", line)
        if m:
            skipped.add(clean_user(m.group(1)).lower())    # "# name" = left out on purpose
        elif line:
            have.add(clean_user(line).lower())
    new = list(dict.fromkeys(n for n in followed if n.lower() not in have and n.lower() not in skipped))
    say(f"You follow {count(len(followed), 'person', 'people')}.")
    if not new:
        return say(f'All of them are already in "{WHO_FILE.name}" (or skipped with #). Nothing to add.')
    text = "\n".join(lines).rstrip("\n")
    text += f"\n\n# added from the people you follow, {datetime.now():%Y-%m-%d}\n" + "\n".join(new) + "\n"
    write_text(WHO_FILE, text)
    say(f'Added {count(len(new), "person", "people")} to "{WHO_FILE.name}".')
    say("Tip: a full backup of many people can use a lot of disk space. Open the list and put a #\n"
        "in front of anyone you don't want, before you double-click \"1 - Back up.bat\".")
    if ask_yes_no("\nOpen the list now?", default=True):
        open_in_explorer(WHO_FILE)


def action_gallery(args):
    if not BACKUP_DIR.is_dir():
        stop("There are no backups yet.")
    for p in sorted(BACKUP_DIR.iterdir()):
        if p.is_dir() and any((x / "info.json").exists() for x in p.iterdir() if x.is_dir()):
            for folder in existing_submissions(p).values():
                apply_dates(folder)
            try:
                save_avatar(p)
            except Exception as e:
                log_only(f"avatar for {p.name} failed: {e!r}")
            say(f"{p.name}: {count(build_gallery(p, p.name), 'submission')}")
    build_all_gallery()
    open_in_explorer(ALL_GALLERY)


ACTIONS = {"backup": action_backup, "follows": action_follows, "gallery": action_gallery}


def main():
    args = sys.argv[1:]
    action = args[0].lower() if args else "backup"
    if action not in ACTIONS:
        action, args = "backup", args                    # "IB-Backup.py someuser" still works
    else:
        args = args[1:]
    setup_logging(action)
    try:
        migrate_old_files()
        ACTIONS[action](args)
    except Stop as e:
        say(f"\n{e}")
        log_only(f"stopped: {e}")
    except KeyboardInterrupt:
        say("\n\nStopped. Nothing is lost: run it again and it continues where it stopped.")
    except Exception:
        log_only(traceback.format_exc())
        say("\n\nSomething unexpected went wrong. Nothing already saved was lost.\n"
            f'Please send the file "{LOG_FILE.name}" (in the main folder) to whoever gave you this tool.\n'
            "It does not contain your password.")


if __name__ == "__main__":
    main()
