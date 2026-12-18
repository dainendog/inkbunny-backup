# /// script
# requires-python = ">=3.9"
# dependencies = ["httpx", "aria2>=0.0.1b0; sys_platform != 'darwin'"]
# ///
"""
IB-Backup (the program itself)

People using the tool never need to open this file. They fill in the .txt files in the main
folder and double-click the numbered files (.bat on Windows; .sh or .command in the
"For Linux and Mac" folder), which run this program like this:

    uv run app/IB-Backup.py backup      <- "1 - Back up"
    uv run app/IB-Backup.py follows     <- "2 - Add everyone I follow"

On a Mac the aria2 package is not available, so files are downloaded with the simple
downloader (or with aria2c, if it is installed on the computer, for example with Homebrew).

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

import hashlib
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
from urllib.parse import quote, unquote, urlparse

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
VIDEO_EXT = (".mp4", ".webm", ".m4v", ".mov", ".ogv")          # videos the browser can play
OTHER_VIDEO = (".swf", ".flv", ".avi", ".wmv", ".mkv", ".mpg", ".mpeg")
AUDIO_EXT = (".mp3", ".ogg", ".oga", ".wav", ".m4a", ".flac", ".aac")
DOC_EXT = (".pdf", ".txt", ".doc", ".docx", ".rtf", ".odt", ".epub", ".htm", ".html")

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
    A name with # in front is also never added back by "2 - Add everyone I follow".
  - "2 - Add everyone I follow" adds the people you follow to the end of this list.
  - Renamed accounts are usually found by themselves. If the tool asks you to, you can
    also write the old and the new name with a > between them, like this:
        OldName > NewName
    The backup is then made under the new name, and a folder with the old name is joined to it.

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
    """'https://inkbunny.net/Someone/' or '@Someone' -> 'Someone'.
    For a line 'OldName > NewName' it gives the new name."""
    u = u.split(">")[-1]
    return u.strip().rstrip("/").split("/")[-1].lstrip("@").strip()


def old_name_of(line):
    """'OldName > NewName' -> 'OldName' (else ''). Several old names are kept as 'Old1|Old2'."""
    if ">" not in line:
        return ""
    return "|".join(clean_user(x) for x in line.split(">")[0].split("|") if clean_user(x))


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
             f"after the = signs. Then run \"1 - Back up\" again.")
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


RENAMED_NOTE = re.compile(r"^#\s*(.+?)\s*\(renamed to\s+([^)\s]+)\s*\)\s*$", re.I)


def read_who():
    """The names in the list, each once. A name can carry older names of the same artist, from
    lines like "OldName > NewName" or notes like "# OldName (renamed to NewName)"; they come back
    as "Old1|Old2 > NewName", so folders under those older names are joined to the new one."""
    lines, start = who_lines()
    names, order, olds = {}, [], {}

    def add_old(new_key, old):
        old = clean_user(old)
        if old and old.lower() != new_key and old.lower() not in (o.lower() for o in olds.get(new_key, [])):
            olds.setdefault(new_key, []).append(old)

    for line in lines[start:]:
        st = line.strip()
        if not st:
            continue
        if st.startswith("#"):
            m = RENAMED_NOTE.match(st)
            if m:
                for o in m.group(1).split(">"):
                    add_old(clean_user(m.group(2)).lower(), o)
            continue
        u = clean_user(st)
        if not u:
            continue
        key = u.lower()
        if key not in names:
            names[key] = u
            order.append(key)
        if ">" in st:
            add_old(key, old_name_of(st))
    return [("|".join(olds[k]) + " > " if olds.get(k) else "") + names[k] for k in order]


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


def list_submission_ids(ib, target, user_id=None):
    ids, rid, page, pages = [], None, 1, 1
    who = {"user_id": user_id} if user_id else {"username": target}
    while page <= pages:
        if rid is None:
            d = ib.call("api_search.php", {**who, "submissions_per_page": 100,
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
    for f, path in pairs:                               # used to recognise files the person already has
        sums = {str(m).lower() for m in (f.get("full_file_md5"), f.get("initial_file_md5")) if m}
        FILE_INFO[str(path)] = (str(f.get("file_name") or ""), sums)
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


# ================================================================== files from other downloaders
# People who already backed someone up with another program (IBDownloader2, gallery-dl...)
# usually have all the files loose in one folder per artist. If they put that folder in
# Backups/ under the artist's name, the files are moved into the right submission folders
# instead of being downloaded again.

FILE_INFO = {}       # str(destination) -> (file name on the site, {MD5 checksums from the site})
OWN_FILES = {"gallery.html", "last backup.txt", "failed downloads.txt", "aria2-list.txt"}
NOT_FOUND = "0 - Not found on Inkbunny"   # loose files that match no submission end up here


def loose_files(outdir, include_not_found=True):
    """Files in the person's folder that are not inside one of our submission folders.
    include_not_found: also the ones already put in "0 - Not found on Inkbunny" (so a post that
    shows up again, for example after turning on more ratings, gets its file back)."""
    found = []
    for root, dirs, files in os.walk(outdir):
        here = Path(root)
        if here == outdir:
            dirs[:] = [d for d in dirs if not re.match(r"\d+ - ", d)
                       or (include_not_found and d == NOT_FOUND)]
        for name in files:
            low = name.lower()
            if (here == outdir and (low in OWN_FILES or low.startswith("avatar."))) \
                    or (here.name == NOT_FOUND and here.parent == outdir and low == "gallery.html") \
                    or low.endswith((".part", ".aria2")):
                continue
            p = here / name
            try:
                if p.stat().st_size > 0:
                    found.append(p)
            except OSError:
                pass
    return found


def file_md5(path, cache):
    if path not in cache:
        h = hashlib.md5()
        try:
            with open(path, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
            cache[path] = h.hexdigest()
        except OSError:
            cache[path] = ""
    return cache[path]


def adopt_loose(outdir, jobs):
    """Moves files the person already had (loose in their folder) to where they belong.
    A file is only moved when its content is the same as on Inkbunny (same MD5), so a different
    file that happens to have the same name is never used. Returns (moved, left loose)."""
    pending = [p for _, p in jobs if not is_done(p) and not p.exists() and str(p) in FILE_INFO]
    if not pending:
        return 0, 0
    loose = loose_files(outdir)
    if not loose:
        return 0, 0
    cache, used, moved, rest = {}, set(), 0, []

    def move(src, dest):
        nonlocal moved
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.replace(src, dest)                     # same drive: instant
            except OSError:
                shutil.move(str(src), str(dest))          # another drive: copy and remove
            used.add(src)
            moved += 1
            log_only(f"moved {src} -> {dest}")
        except OSError as e:
            log_only(f"could not move {src}: {e}")

    # 1) same name as on the site (the usual case), confirmed by the checksum
    by_name = {}
    for p in loose:
        by_name.setdefault(p.name.lower(), []).append(p)
    for dest in pending:
        name, sums = FILE_INFO[str(dest)]
        hit = next((p for p in by_name.get(name.lower(), []) if p not in used
                    and (not sums or file_md5(p, cache) in sums)), None)
        if hit:
            move(hit, dest)
        elif sums:
            rest.append((dest, sums))

    # 2) saved with another name: recognised by content
    others = [p for p in loose if p not in used]
    if rest and others:
        index = {}
        for n, p in enumerate(others, 1):
            progress(f"  Checking files you already have: {fmt(n)} of {fmt(len(others))}")
            index.setdefault(file_md5(p, cache), p)
        progress("")
        sys.stdout.write("\r")
        for dest, sums in rest:
            hit = next((index[m] for m in sums if m in index and index[m] not in used), None)
            if hit:
                move(hit, dest)
    return moved, len([p for p in loose if p not in used])


def sweep_loose(outdir):
    """After a complete backup, the loose files left in the person's folder match no submission.
    Exact copies of files already saved are removed (nothing is lost: the same file is in a
    submission folder). The others are moved to "0 - Not found on Inkbunny", where the gallery
    shows them. Returns (moved, duplicates removed)."""
    loose = loose_files(outdir, include_not_found=False)
    if not loose:
        return 0, 0
    sizes = set()
    for p in loose:
        try:
            sizes.add(p.stat().st_size)
        except OSError:
            pass
    cache, known = {}, set()
    nf = outdir / NOT_FOUND
    places = list(existing_submissions(outdir).values()) + ([nf] if nf.is_dir() else [])
    for folder in places:                      # only files of the same size need comparing
        for f in folder.iterdir():
            try:
                if f.is_file() and f.stat().st_size in sizes and f.name.lower() != "gallery.html":
                    known.add(file_md5(f, cache))
            except OSError:
                pass
    moved = dups = 0
    for p in loose:
        h = file_md5(p, cache)
        try:
            if h and h in known:
                p.unlink()
                dups += 1
                log_only(f"removed duplicate {p}")
                continue
            nf.mkdir(exist_ok=True)
            dest = nf / p.name
            if dest.exists():
                dest = free_name(dest, False)
            move_path(p, dest)
            known.add(h)
            moved += 1
            log_only(f"not found on Inkbunny: {p} -> {dest}")
        except OSError as e:
            log_only(f"could not tidy {p}: {e}")
    for d in sorted((d for d in outdir.iterdir() if d.is_dir() and not re.match(r"\d+ - ", d.name)),
                    key=lambda d: -len(str(d))):
        for root, _dirs, _files in sorted(os.walk(d), key=lambda t: -len(t[0])):
            try:
                Path(root).rmdir()             # only works when empty
            except OSError:
                pass
    return moved, dups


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


STATUS_GONE = "Account not found on Inkbunny"
STATUS_HIDDEN = "No submissions visible to your account"
PAW_SHAPES = ('<ellipse cx="14" cy="29" rx="5.5" ry="7"/><ellipse cx="24" cy="16" rx="6" ry="8"/>'
              '<ellipse cx="40" cy="16" rx="6" ry="8"/><ellipse cx="50" cy="29" rx="5.5" ry="7"/>'
              '<path d="M32 29c9 0 18 11 18 19c0 6-5 8-10 8c-4 0-5-2-8-2s-4 2-8 2c-5 0-10-2-10-8'
              'c0-8 9-19 18-19z"/>')                     # symmetric around the centre (32, 32)
PAW_SVG = ('<svg viewBox="0 0 64 64" width="60%" height="60%" fill="currentColor" aria-hidden="true">'
           + PAW_SHAPES + '</svg>')
PAW_FAVICON = "data:image/svg+xml," + quote(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><circle cx="32" cy="32" r="32" fill="#d0843c"/>'
    '<g fill="#fff" transform="translate(9.6 9.6) scale(.7)">' + PAW_SHAPES + '</g></svg>')

ICONS = {   # simple outline icons for files that have no picture
    "video": '<path d="M8 14h34v36H8z"/><path d="M42 26l14-8v28l-14-8z"/>',
    "audio": '<path d="M24 46V14l26-6v32"/><circle cx="18" cy="46" r="6"/><circle cx="44" cy="40" r="6"/>',
    "doc": '<path d="M16 6h22l12 12v40H16z"/><path d="M38 6v12h12M22 30h22M22 38h22M22 46h16"/>',
    "file": '<path d="M16 6h22l12 12v40H16z"/><path d="M38 6v12h12"/>',
}


def file_icon(path):
    """An icon with the file type, for files the browser can't show as a picture."""
    ext = path.suffix.lower()
    kind = ("video" if ext in VIDEO_EXT + OTHER_VIDEO else "audio" if ext in AUDIO_EXT
            else "doc" if ext in DOC_EXT else "file")
    return (f'<span class="ficon"><svg viewBox="0 0 64 64" fill="none" stroke="currentColor" stroke-width="3" '
            f'stroke-linejoin="round" aria-hidden="true">{ICONS[kind]}</svg>'
            f'<span>{html.escape(ext.lstrip(".").upper() or "FILE")}</span></span>')


def cover_html(path, base):
    """What a card shows: the picture, the first frame of a video, or an icon."""
    if path is None:
        return ""
    ext = path.suffix.lower()
    if ext in IMAGE_EXT:
        return f'<img loading="lazy" src="{rel(path, base)}" alt="">'
    if ext in VIDEO_EXT:
        return (f'<video class="vthumb" src="{rel(path, base)}#t=0.5" preload="metadata" muted playsinline>'
                f'</video><span class="play">&#9654;</span>')
    return file_icon(path)


def favicon(href):
    return f'<link rel="icon" href="{href}">'


def last_status(outdir):
    """The 'Status:' line of Last backup.txt (account deleted, nothing visible...), or ''."""
    try:
        for line in read_text(outdir / LAST_FILE).split("\n"):
            if line.lower().startswith("status:"):
                return line.split(":", 1)[1].strip()
    except Exception:
        pass
    return ""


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
    for cand in (shutil.which("aria2c"), APP_DIR / "aria2c.exe",
                 "/opt/homebrew/bin/aria2c", "/usr/local/bin/aria2c"):     # Homebrew on a Mac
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
.pic{text-decoration:none}.paw{color:var(--on-accent)}
.status{color:var(--accent);font-size:13px;border:1px solid var(--accent);border-radius:6px;padding:1px 8px}
.meta.status{display:inline-block;margin-top:4px;font-size:12px}
.vthumb{width:100%;height:100%;object-fit:cover;pointer-events:none}
.play{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);width:54px;height:54px;border-radius:50%;
background:rgba(24,24,24,.8);border:2px solid var(--accent);color:var(--accent);display:flex;align-items:center;
justify-content:center;font-size:20px;padding-left:4px}
.ficon{display:flex;flex-direction:column;align-items:center;gap:8px;color:var(--muted)}
.ficon svg{width:56px;height:56px}.ficon span{font-size:12px;letter-spacing:.08em}
.lb-stage video{max-width:calc(100vw - 150px);max-height:100%;background:#000}
.lb-media{display:contents}.lb-stage audio{width:min(520px,calc(100vw - 150px))}
.lb-file{display:flex;flex-direction:column;align-items:center;gap:12px;padding:36px 44px;text-align:center;
background:var(--surface);border:1px solid var(--border);border-radius:12px;color:var(--muted)}
.lb-file b{font-size:28px;letter-spacing:.08em;color:var(--text)}
.lb-file a{color:var(--on-accent);background:var(--accent);padding:8px 16px;border-radius:6px;text-decoration:none}
.filter{display:inline-flex;border:1px solid var(--border);border-radius:6px;overflow:hidden}
.filter button{background:var(--surface);color:var(--muted);border:0;padding:7px 12px;font:inherit;font-size:13px;cursor:pointer}
.filter button+button{border-left:1px solid var(--border)}
.filter button.on{background:var(--accent);color:var(--on-accent)}
.filter button:not(.on):hover{color:var(--text)}
.notfound{border-style:dashed}.notfound .title{color:var(--accent)}
.intro{margin:18px 20px 0;padding:14px 16px;font-size:14px;color:#cfc8c0;
background:var(--surface);border:1px solid var(--border);border-left:4px solid var(--accent);border-radius:6px}
.intro strong{color:var(--text)}.intro p{margin:0;max-width:900px}
.hide{display:none}footer{color:var(--muted);padding:4px 20px 28px;font-size:13px;line-height:1.7}
footer a{color:var(--accent);text-decoration:none}footer a:hover{text-decoration:underline}
"""

CREDIT = ('Saved with <a href="https://github.com/dainendog/inkbunny-backup" target="_blank" '
          'rel="noopener">IB-Backup</a>, created by <a href="https://dainendog.com" target="_blank" '
          'rel="noopener">Dainen the Dog</a>.')


def footer(instructions):
    return f"<footer>{instructions}<br>{CREDIT}</footer>"


GALLERY_JS = """
const q=document.getElementById('q'),cards=[...document.querySelectorAll('.card')],c=document.getElementById('n'),
c0=c?c.textContent:'',fb=[...document.querySelectorAll('.filter button')];let only='';
function apply(){const t=q.value.toLowerCase();let n=0;
cards.forEach(e=>{const s=(!t||e.dataset.s.includes(t))&&(!only||e.dataset.kind===only);e.classList.toggle('hide',!s);if(s)n++});
c.textContent=(n===cards.length)?c0:n+' of '+cards.length}
q.addEventListener('input',apply);
/* "Pictures and videos" / "All files" (only on the "Not found on Inkbunny" page); the choice is remembered */
fb.forEach(b=>b.addEventListener('click',()=>{only=b.dataset.only;fb.forEach(x=>x.classList.toggle('on',x===b));
try{localStorage.setItem('ibb-only',only)}catch(e){}apply()}));
if(fb.length){let k='media';try{const v=localStorage.getItem('ibb-only');if(v!==null)k=v}catch(e){}
(fb.find(b=>b.dataset.only===k)||fb[0]).click()}
/* Viewer: shows every picture of a submission, with arrows to go through the pages. */
const lb=document.getElementById('lb'),lbImg=lb.querySelector('img'),lbV=lb.querySelector('video'),
lbN=lb.querySelector('.lb-n'),lbT=lb.querySelector('.lb-t'),lbO=lb.querySelector('.lb-open');
let pics=[],names=null,at=0;const lbA=lb.querySelector('audio'),lbF=lb.querySelector('.lb-file');
const ext=u=>((u.split('#')[0].match(/\\.([a-z0-9]+)$/i)||['',''])[1]).toLowerCase();
const kind=u=>{const e=ext(u);return /^(png|jpe?g|gif|webp|bmp)$/.test(e)?'img':/^(mp4|webm|m4v|mov|ogv)$/.test(e)?'vid'
:/^(mp3|ogg|oga|wav|m4a|aac|flac)$/.test(e)?'aud':'file'};const isVid=u=>kind(u)==='vid';
function stopAll(){lbV.pause();lbA.pause();lbV.removeAttribute('src');lbA.removeAttribute('src');lbImg.removeAttribute('src')}
function show(i){at=(i+pics.length)%pics.length;const u=pics[at],k=kind(u);lbO.href=u;stopAll();
lbImg.style.display=k==='img'?'':'none';lbV.style.display=k==='vid'?'':'none';
lbA.style.display=k==='aud'?'':'none';lbF.style.display=k==='file'?'':'none';
if(k==='img')lbImg.src=u;else if(k==='vid'){lbV.src=u;lbV.play().catch(()=>{})}
else if(k==='aud'){lbA.src=u;lbA.play().catch(()=>{})}
else{lbF.querySelector('b').textContent=ext(u).toUpperCase()||'FILE';lbF.querySelector('a').href=u}
if(names)lbT.textContent=names[at];
lbN.textContent=pics.length>1?(at+1)+' / '+pics.length:'';lb.classList.toggle('one',pics.length<2);
const nx=pics[(at+1)%pics.length];if(pics.length>1&&kind(nx)==='img'){new Image().src=nx}}
function shut(){lb.classList.remove('on');stopAll();
document.body.style.overflow=''}
document.querySelectorAll('.pic[data-pics]').forEach(a=>a.addEventListener('click',e=>{
e.preventDefault();pics=JSON.parse(a.dataset.pics);names=a.dataset.names?JSON.parse(a.dataset.names):null;
lbT.textContent=a.dataset.title||'';lb.classList.add('on');document.body.style.overflow='hidden';
show(+(a.dataset.start||0))}));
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
    '<div class="lb-stage"><button class="lb-prev" title="Previous (left arrow)">&#8249;</button><img alt=""><video controls playsinline></video>'
    '<div class="lb-media"><audio controls></audio><div class="lb-file"><b></b>'
    '<span>This file can\'t be played in the browser.</span><a target="_blank" rel="noopener">Open file</a></div></div>'
    '<button class="lb-next" title="Next (right arrow)">&#8250;</button></div></div>')


def rel(path, base):
    """Link from base folder to path, safe for the browser."""
    return "/".join(quote(p) for p in path.relative_to(base).parts)


def page_order(path):
    """'2 - x.png' before '10 - x.png' (numbers compared as numbers)."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", path.name)]


def build_not_found_page(outdir, username):
    gone = last_status(outdir) == STATUS_GONE
    """A page for the files in "0 - Not found on Inkbunny". Returns (files, cover picture)."""
    nf = outdir / NOT_FOUND
    page_file = nf / "Gallery.html"
    files = sorted((p for p in nf.iterdir() if p.is_file() and p.name.lower() != "gallery.html"),
                   key=page_order) if nf.is_dir() else []
    if not files:
        page_file.unlink(missing_ok=True)
        try:
            nf.rmdir()
        except OSError:
            pass
        return 0, None
    images = [p for p in files if p.suffix.lower() in IMAGE_EXT + VIDEO_EXT + OTHER_VIDEO]
    all_pics = html.escape(json.dumps([quote(p.name) for p in images]), quote=True)
    all_names = html.escape(json.dumps([p.name for p in images]), quote=True)
    cards = []
    for f in files:
        try:
            st = f.stat()
            when = datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d")
            size = f"{st.st_size / 1024 / 1024:.1f} MB" if st.st_size >= 1024 * 1024 else f"{st.st_size // 1024 + 1} KB"
        except OSError:
            when, size = "", ""
        if f in images:
            pic = (f'<a class="pic" href="{quote(f.name)}" data-pics="{all_pics}" data-names="{all_names}" '
                   f'data-start="{images.index(f)}">{cover_html(f, nf)}</a>')
        else:
            pic = f'<a class="pic" href="{quote(f.name)}">{file_icon(f)}</a>'
        kind = "media" if f in images else "other"
        cards.append(f'<div class="card" data-kind="{kind}" data-s="{html.escape(f.name.lower(), quote=True)}">{pic}'
                     f'<div class="info"><div class="title">{html.escape(f.name)}</div>'
                     f'<div class="meta">{html.escape(when)} · {size}</div></div>'
                     f'<div class="links"><a href="{quote(f.name)}">Open file</a></div></div>')
    page = (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{html.escape(username)} - not found on Inkbunny</title>'
            + favicon("../" + quote(avatar_of(outdir).name) if avatar_of(outdir) else PAW_FAVICON) + f'<style>{GALLERY_CSS}</style></head><body>'
            f'<header><a class="back" href="../Gallery.html">&#8249; {html.escape(username)}</a>'
            f'<h1>Not found on Inkbunny</h1><span class="count" id="n">{count(len(files), "file")}</span>'
            + ('<span class="filter"><button data-only="media">Pictures and videos</button>'
               '<button data-only="">All files</button></span>' if images and len(images) < len(files) else "") +
            '<input id="q" type="search" placeholder="Search file names"></header>'
            + (f'<div class="intro"><p><strong>This account could not be found on Inkbunny anymore.</strong> '
               f'The author probably deleted it. These files came from an older backup of '
               f'{html.escape(username)} and are kept here so nothing is lost.</p></div>' if gone else
               f'<div class="intro"><p><strong>These files could not be found on Inkbunny right now.</strong> '
               f'They came from an older backup of {html.escape(username)}, but none of '
               f'{html.escape(username)}\'s current submissions has them. Most likely the author hid or '
               f'deleted those submissions. They can also be hidden from you by your account\'s rating '
               f'settings (Mature or Adult turned off). They are kept here so nothing is lost, and if a '
               f'submission shows up again, the next backup moves its file back where it belongs.</p></div>') +
            f'<main>{"".join(cards)}</main>'
            + footer("Click a picture to see it bigger (use the arrows or the arrow keys to go through "
                     "them), or \"Open file\" to open it on its own.")
            + VIEWER_HTML + f'<script>{GALLERY_JS}</script></body></html>')
    page_file.write_text(page, encoding="utf-8")
    return len(files), next((p for p in images if p.suffix.lower() in IMAGE_EXT), images[0] if images else None)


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
        videos = [p for p in files if p.suffix.lower() in VIDEO_EXT]          # playable in the browser
        media = [p for p in files if p.suffix.lower() in VIDEO_EXT + OTHER_VIDEO + AUDIO_EXT]
        others = [p for p in files if p.suffix.lower() not in IMAGE_EXT + VIDEO_EXT + (".json",)
                  and p.name != TEXT_NAME and not p.name.startswith("thumbnail - ")]
        pic = (thumbs or images or videos or others or [None])[0]
        viewable = sorted(images + media, key=page_order)                   # all of it, in page order
        txt = folder / TEXT_NAME if (folder / TEXT_NAME).exists() else next((p for p in files if p.suffix == ".txt"), None)
        first = (viewable or others or [None])[0]
        title = s.get("title") or "untitled"
        desc = plain_bbcode(s.get("description", ""))[:300]
        date = (s.get("create_datetime") or "")[:10]
        kind = s.get("type_name") or ""
        tags = " ".join(k.get("keyword_name", "") for k in s.get("keywords", []))
        search = html.escape(f"{title} {desc} {tags} {kind}".lower(), quote=True)
        n_files = len(s.get("files", []))
        pages = (f'<span class="pages">{len(viewable)} {"pictures" if not media else "files"}</span>'
                 if len(viewable) > 1 else "")
        img = (cover_html(pic, outdir) + pages) if pic else html.escape(kind or "no picture")
        main_link = rel(first, outdir) if first else rel(folder, outdir) + "/"
        viewer = ""
        if viewable:                                   # pictures and videos open in the viewer
            pics = json.dumps([rel(p, outdir) for p in viewable])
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
    n_sub = len(cards)
    n_nf, cover = build_not_found_page(outdir, username)
    if n_nf:                                           # one card for the files not found on Inkbunny
        img = cover_html(cover, outdir) if cover else "files"
        link = rel(outdir / NOT_FOUND / "Gallery.html", outdir)
        cards.insert(0,
            f'<div class="card notfound" data-s="not found on inkbunny deleted hidden">'
            f'<a class="pic" href="{link}">{img}<span class="pages">{count(n_nf, "file")}</span></a>'
            f'<div class="info"><div class="title">Not found on Inkbunny</div>'
            f'<div class="meta">From an older backup</div>'
            f'<div class="desc">These files match no submission on Inkbunny today: maybe deleted, '
            f'or hidden by your account\'s rating settings.</div></div>'
            f'<div class="links"><a href="{link}">See them</a>'
            f'<a href="{rel(outdir / NOT_FOUND, outdir)}/">Folder</a></div></div>')
    av, last, status = avatar_of(outdir), last_backup(outdir), last_status(outdir)
    avatar_html = (f'<img class="avatar" src="{rel(av, outdir)}" alt="">' if av
                   else f'<span class="avatar blank paw">{PAW_SVG}</span>')
    last_html = f'<span class="count">Last backup: {html.escape(last)}</span>' if last else ""
    if status:
        last_html += f'<span class="status">{html.escape(status)}</span>'
    page = (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{html.escape(username)} - IB-Backup</title>'
            + favicon(rel(av, outdir) if av else PAW_FAVICON) + f'<style>{GALLERY_CSS}</style></head><body>'
            f'<header><a class="back" href="../{quote(ALL_GALLERY.name)}">&#8249; All backups</a>'
            f'{avatar_html}<h1>{html.escape(username)}</h1>'
            f'<span class="count" id="n">{count(n_sub, "submission")}</span>{last_html}'
            f'<input id="q" type="search" placeholder="Search titles, descriptions and tags"></header>'
            f'<main>{"".join(cards)}</main>'
            + footer('Click a picture to see all the pictures of that submission (use the arrows or the '
                     'arrow keys to go through them), "Folder" to see everything saved for it, or '
                     '"Inkbunny" to open it on the site.')
            + VIEWER_HTML + f'<script>{GALLERY_JS}</script></body></html>')
    (outdir / "Gallery.html").write_text(page, encoding="utf-8")
    return n_sub


def build_all_gallery():
    """A small page in Backups/ linking to every user's gallery."""
    users = sorted((p for p in BACKUP_DIR.iterdir() if (p / "Gallery.html").exists()),
                   key=lambda p: p.name.lower())
    items = []
    for p in users:
        av, last, status = avatar_of(p), last_backup(p), last_status(p)
        pic = (f'<img class="avatar" src="{quote(p.name)}/{quote(av.name)}" alt="">' if av
               else f'<span class="avatar blank paw">{PAW_SVG}</span>' if status
               else f'<span class="avatar blank">{html.escape(p.name[:1].upper())}</span>')
        n = sum(1 for x in p.iterdir() if (x / "info.json").exists())
        nf = p / NOT_FOUND
        extra = sum(1 for x in nf.iterdir() if x.is_file() and x.name.lower() != "gallery.html") if nf.is_dir() else 0
        items.append(f'<a class="card person" href="{quote(p.name)}/Gallery.html">{pic}<div class="info">'
                     f'<div class="title">{html.escape(p.name)}</div>'
                     f'<div class="meta">{count(n, "submission")}'
                     + (f' · {count(extra, "older file")}' if extra else "") + '</div>'
                     + (f'<div class="meta">Last backup: {html.escape(last)}</div>' if last else "")
                     + (f'<div class="meta status">{html.escape(status)}</div>' if status else "")
                     + '</div></a>')
    items = "".join(items)
    page = ('<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>IB-Backup</title>'
            + favicon(PAW_FAVICON) +
            f'<style>{GALLERY_CSS}main{{grid-template-columns:repeat(auto-fill,minmax(240px,1fr))}}</style>'
            f'</head><body><header><h1>Your backups</h1><span class="count">{count(len(users), 'person', 'people')}</span>'
            f'</header><main>{items}</main>'
            + footer("Click a name to open that person's gallery.") + '</body></html>')
    ALL_GALLERY.write_text(page, encoding="utf-8")


# ================================================================== renamed accounts
# Inkbunny lets people change their username. Every account keeps the same user number, which
# is saved in every info.json, so the tool always knows who is who. Everything of one artist
# is kept together in ONE folder named after their CURRENT username.

REGENERATED = {"gallery.html", "last backup.txt", "failed downloads.txt", "aria2-list.txt"}
_uid_cache = {}


def folder_user_id(folder):
    """The Inkbunny user number saved in a person's folder (from any info.json), or ''."""
    key = str(folder).lower()
    if key not in _uid_cache:
        _uid_cache[key] = ""
        try:
            for sub in folder.iterdir():
                info = sub / "info.json"
                if sub.is_dir() and info.exists():
                    try:
                        uid = str(json.loads(info.read_text(encoding="utf-8")).get("user_id") or "")
                    except Exception:
                        continue
                    if uid:
                        _uid_cache[key] = uid
                        break
        except OSError:
            pass
    return _uid_cache[key]


def free_name(path, is_dir):
    """'pic.png' -> 'pic (2).png' (or the next free number)."""
    n = 2
    while True:
        cand = path.with_name(f"{path.name} ({n})" if is_dir else f"{path.stem} ({n}){path.suffix}")
        if not cand.exists():
            return cand
        n += 1


def move_path(src, dst):
    try:
        os.replace(src, dst)
    except OSError:
        shutil.move(str(src), str(dst))


def same_content(a, b):
    try:
        if a.stat().st_size != b.stat().st_size:
            return False
    except OSError:
        return False
    cache = {}
    return file_md5(a, cache) == file_md5(b, cache)


def merge_into(src, dst, level=0):
    """Moves everything from folder src into folder dst. Nothing is overwritten or lost:
    an identical file already in dst is not kept twice, a different one gets ' (2)'."""
    by_id = {}
    if level == 0:                                   # submission folders, matched by number
        for d in dst.iterdir():
            m = re.match(r"(\d+) - ", d.name)
            if m and d.is_dir():
                by_id[m.group(1)] = d
    for item in list(src.iterdir()):
        low = item.name.lower()
        if level == 0 and item.is_file() and (low in REGENERATED or low.startswith("avatar.")):
            item.unlink(missing_ok=True)             # made again for the merged folder
            continue
        m = re.match(r"(\d+) - ", item.name) if level == 0 else None
        target = by_id.get(m.group(1)) if (m and item.is_dir() and m.group(1) in by_id) else dst / item.name
        if not target.exists():
            move_path(item, target)
        elif item.is_dir() and target.is_dir():
            merge_into(item, target, level + 1)
        elif item.is_file() and target.is_file() and (
                same_content(item, target) or (level == 1 and low in ("info.json", TEXT_NAME))):
            item.unlink()                            # already there (the newer details win)
        else:
            move_path(item, free_name(target, item.is_dir()))
    try:
        src.rmdir()
    except OSError as e:
        log_only(f"could not remove the old folder {src}: {e}")


def consolidate(name, uid, listed, also=()):
    """Makes sure everything of this artist is in Backups/<current name>.
    Returns (folder, [old folder names that were moved into it])."""
    outdir = BACKUP_DIR / safe_name(name)
    merged = []
    if not BACKUP_DIR.is_dir():
        return outdir, merged
    wanted = {safe_name(name).lower(), safe_name(listed).lower()} | {safe_name(a).lower() for a in also if a}
    for p in sorted(BACKUP_DIR.iterdir()):
        if not p.is_dir() or p.name == outdir.name:
            continue
        if p.name.lower() not in wanted and not (uid and folder_user_id(p) == uid):
            continue
        try:
            if outdir.exists() and os.path.samefile(p, outdir):
                tmp = p.with_name(p.name + " (renaming)")   # only upper/lower case differs
                p.rename(tmp)
                tmp.rename(outdir)
            elif not outdir.exists():
                p.rename(outdir)
            else:
                merge_into(p, outdir)
            merged.append(p.name)
            log_only(f"folder {p.name} -> {outdir.name}")
        except OSError as e:
            log_only(f"could not move {p} into {outdir}: {e!r}")
            say(f'  Could not move everything from "{p.name}" (is a file from it open?). '
                f"It will be tried again next time.")
    _uid_cache.clear()
    return outdir, merged


OLD_NAME_MATCH = re.compile(r'href="/([\w.-]+)"[^>]*>[^<]*</a></span>\s*(?:<br>\s*)?<span[^>]*>\s*<i>\(([^)]*)\)</i>',
                            re.I)


def profile_lookup(ib, name):
    """The search doesn't know old usernames, but the site does: opening inkbunny.net/<old name>
    either leads straight to inkbunny.net/<current name>, or to a member search that lists the
    account as an "old name match".
    Returns (current name if different else None, account exists True/False/None=unknown,
    True when the site suggested a member search we couldn't read)."""
    headers = {"Referer": REFERER, "Cookie": f"PHPSESSID={ib.sid}"}
    try:
        r = ib.client.get(quote(name), headers=headers)
        final = unquote(r.url.path.strip("/"))
        log_only(f"profile of {name}: HTTP {r.status_code}, address {final}")
        if final.lower().endswith(".php"):                  # the member search page
            if r.status_code == 429:                         # too many requests: wait, try once more
                time.sleep(5)
                r = ib.client.get(str(r.url), headers=headers)
                log_only(f"member search for {name}, again: HTTP {r.status_code}")
            found = list(dict.fromkeys(m.group(1) for m in OLD_NAME_MATCH.finditer(r.text)
                                       if "old name" in m.group(2).lower()))
            log_only(f"member search for {name}: old name matches {found}")
            if len(found) == 1 and found[0].lower() != name.lower():
                say(f"  Inkbunny lists {found[0]} as the account that used the name {name}.")
                return found[0], True, False
            return None, None, True
    except Exception as e:
        log_only(f"could not open the profile of {name}: {e!r}")
        return None, None, False
    exists = False if r.status_code == 404 else True if r.status_code in (200, 403) else None
    if final and "/" not in final and final.lower() != name.lower() and re.fullmatch(r"[\w-]+", final):
        return final, True, False
    return None, exists, False


def tidy_arrow_lines(new):
    """After the old folders were joined: each "OldName > NewName" line in the list becomes the
    note "# OldName (renamed to NewName)" (kept as a record, and so a folder under the old name
    that shows up later is still joined), and NewName stays in the list just once."""
    try:
        lines, start = who_lines()
    except OSError:
        return
    def is_new(st):
        return st and not st.startswith("#") and clean_user(st).lower() == new.lower()
    has_plain = any(is_new(l.strip()) and ">" not in l for l in lines[start:])
    notes = {l.strip().lower() for l in lines[start:] if l.strip().startswith("#")}
    out, changed = lines[:start], False
    for line in lines[start:]:
        st = line.strip()
        if is_new(st) and ">" in st:
            changed = True
            for old in old_name_of(st).split("|"):
                note = f"# {old} (renamed to {new})"
                if old and note.lower() not in notes:
                    out.append(note)
                    notes.add(note.lower())
            if not has_plain:
                out.append(new)
                has_plain = True
        else:
            out.append(line)
    if changed:
        try:
            write_text(WHO_FILE, "\n".join(out))
            log_only(f"list: old names of {new} turned into notes")
        except OSError as e:
            log_only(f"could not tidy the list: {e!r}")


def rename_in_list(old, new):
    """In "Who to back up.txt": the old username becomes a note ("# old (renamed to new)"), so it
    is not looked up again, and the current name goes right under it (unless already listed).
    Returns True when the list is as it should be."""
    try:
        lines, start = who_lines()
    except OSError:
        return False
    have_new = any(clean_user(l).lower() == new.lower() for l in lines[start:]
                   if l.strip() and not l.strip().startswith("#"))
    out, changed = lines[:start], False
    for line in lines[start:]:
        st = line.strip()
        if st and not st.startswith("#") and clean_user(st).lower() == old.lower():
            changed = True
            out.append(f"# {clean_user(st)} (renamed to {new})")
            if ">" in st:                                    # keep the older name it came from too
                out[-1] = f"# {st} (renamed to {new})"
            if not have_new:
                out.append(new)
                have_new = True
        else:
            out.append(line)
    if not changed:
        return True
    try:
        write_text(WHO_FILE, "\n".join(out))
        return any(clean_user(l).lower() == new.lower() for l in who_lines()[0]
                   if l.strip() and not l.strip().startswith("#"))
    except OSError as e:
        log_only(f"could not update the list: {e!r}")
        return False


# ================================================================== backing up one user
def keep_what_we_have(target, exists, opts):
    """Nothing could be read for this name. If there is a folder for it (a backup made earlier
    by this tool or by another program), it is kept, tidied and given a gallery anyway."""
    outdir = next((p for p in BACKUP_DIR.iterdir() if p.is_dir() and p.name.lower() == safe_name(target).lower()),
                  None) if BACKUP_DIR.is_dir() else None
    if exists is False:
        status, note = STATUS_GONE, "  This account was not found on Inkbunny (deleted, or the name is misspelled)."
    else:
        status, note = STATUS_HIDDEN, ("  No submissions found. This user has none, or they are hidden by your\n"
                                       "  account's rating settings (or the name is misspelled).")
    say(note)
    if outdir is None:
        return target, 0, 0, 0
    if opts["files"]:
        moved, dups = sweep_loose(outdir)
        if moved:
            say(f"  Moved {count(moved, 'file')} you already had for this name into \"{NOT_FOUND}\".")
        if dups:
            say(f"  Removed {count(dups, 'duplicate copy', 'duplicate copies')} of files that were already saved.")
    when = last_backup(outdir) or "unknown (made with another program)"
    write_text(outdir / LAST_FILE,
               f"Last backup: {when}\n"
               f"Status: {status}\n"
               f"Checked: {datetime.now():%Y-%m-%d %H:%M}\n"
               f"Submissions saved in this folder: {len(existing_submissions(outdir))}\n")
    if opts["gallery"]:
        try:
            build_gallery(outdir, outdir.name)
        except Exception as e:
            log_only(f"gallery for {target} failed: {e!r}")
    say(f"  Your backup of {outdir.name} is kept, and you can still browse it in the gallery.")
    return outdir.name, 0, 0, (-3 if status == STATUS_GONE else -4)


def backup_user(ib, aria2, target, opts, done):
    """Saves one user. Returns (current name, submissions, new submissions, failed files);
    failed is -2 when it is the same artist as an earlier name in the list."""
    old_names = [o for o in old_name_of(target).split("|") if o]   # "Old1|Old2 > NewName"
    target = clean_user(target)
    say(f"\n=== {target} ===")
    ids = list_submission_ids(ib, target)
    exists, ask_user = None, False
    if not ids:                                      # maybe an old name: ask the site who it is now
        now, exists, ask_user = profile_lookup(ib, target)
        if now:
            ids = list_submission_ids(ib, now)
    if not ids:                                      # or use the user number of an earlier backup
        old = BACKUP_DIR / safe_name(target)
        uid = folder_user_id(old) if old.is_dir() else ""
        if uid:
            ids = list_submission_ids(ib, target, user_id=uid)
    if not ids:
        if ask_user:
            say(f"  Inkbunny doesn't know {target} by this name anymore, but it may be an account that was\n"
                f"  renamed. Open https://inkbunny.net/{quote(target)} to see the new name, and write it in\n"
                f"  \"{WHO_FILE.name}\" like this:   {target} > NewName")
            return target, 0, 0, 0                   # nothing is moved until the new name is known
        return keep_what_we_have(target, exists, opts)

    # Who is this, really? (current name and user number, from one submission)
    first = (ib.call("api_submissions.php", {"submission_ids": ids[0]}).get("submissions") or [{}])[0]
    uid = str(first.get("user_id") or "")
    # Without the user number we can't be sure who it is, so nothing is renamed or merged.
    name = str(first.get("username") or target) if uid else target
    if uid and uid in done:
        say(f"  This is {done[uid]} (the same artist, under another name). Already done above.")
        return name, 0, 0, -2
    if uid:
        done[uid] = name
    if name.lower() != target.lower():
        if rename_in_list(target, name):
            say(f"  {target} is now called {name}. The list was updated.")
        else:
            say(f"  {target} is now called {name}. Please change the name in \"{WHO_FILE.name}\"\n"
                f"  yourself (I could not save the list: is it open in another program?).")
    also = tuple(old_names)
    outdir, merged = consolidate(name, uid, target, also) if uid else (BACKUP_DIR / safe_name(target), [])
    if any(m.lower() != outdir.name.lower() for m in merged):     # not just upper/lower case
        say(f"  Everything of this artist is now together in the folder \"{outdir.name}\".")
    outdir.mkdir(parents=True, exist_ok=True)
    left = [o for o in old_names if BACKUP_DIR.is_dir() and any(
        p.is_dir() and p.name.lower() == safe_name(o).lower() and p.name.lower() != outdir.name.lower()
        for p in BACKUP_DIR.iterdir())]
    if old_names and not left:                       # all joined: "Old > New" becomes a note
        tidy_arrow_lines(name)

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

    if opts["files"]:
        moved, left = adopt_loose(outdir, jobs)
        if moved:
            say(f"  Found {count(moved, 'file')} you already had: moved into the right folders, "
                f"no download needed.")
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

    if opts["files"]:
        moved, dups = sweep_loose(outdir)
        if moved:
            one = moved == 1
            say(f"  {count(moved, 'file')} from an older backup {'matches' if one else 'match'} no submission "
                f"(maybe deleted, or hidden\n  by your account's ratings). {'It is' if one else 'They are'} "
                f"in \"{NOT_FOUND}\".")
        if dups:
            say(f"  Removed {count(dups, 'duplicate copy', 'duplicate copies')} of files that were already saved.")

    for folder in existing_submissions(outdir).values():
        apply_dates(folder)
    try:
        save_avatar(outdir, refresh=opts["update"] or bool(merged))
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
    return name, len(ids), len(new_ids), len(failed)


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
             f'Inkbunny username under the line, then run "1 - Back up" again.\n'
             f'(Or run "2 - Add everyone I follow" to fill it in for you.)')
    say(f"People to back up: {fmt(len(users))}   "
        f"Files: {'yes' if opts['files'] else 'only texts'}   "
        f"Update what is saved: {'yes' if opts['update'] else 'no'}")
    if opts["files"] and not low_disk_warning():
        return say("Cancelled. Nothing was downloaded.")
    ib = login()
    aria2 = find_aria2() if (opts["files"] and opts["aria2"]) else None
    log_only(f"options: {opts}, downloader: {'aria2' if aria2 else 'simple'}")

    summary, done = [], {}
    for u in users:
        try:
            summary.append(backup_user(ib, aria2, u, opts, done))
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
        if failed == -2:
            continue                                     # same artist as an earlier line
        if failed in (-3, -4):
            why = "account not found on Inkbunny" if failed == -3 else "nothing visible on Inkbunny"
            say(f"  {u}: {why}, your backup is kept")
            continue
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
            have.add(clean_user(line).lower())          # for "Old > New" this is the new name
    new = list(dict.fromkeys(n for n in followed if n.lower() not in have and n.lower() not in skipped))
    say(f"You follow {count(len(followed), 'person', 'people')}.")
    if not new:
        return say(f'All of them are already in "{WHO_FILE.name}" (or skipped with #). Nothing to add.')
    text = "\n".join(lines).rstrip("\n")
    text += f"\n\n# added from the people you follow, {datetime.now():%Y-%m-%d}\n" + "\n".join(new) + "\n"
    write_text(WHO_FILE, text)
    say(f'Added {count(len(new), "person", "people")} to "{WHO_FILE.name}".')
    say("Tip: a full backup of many people can use a lot of disk space. Open the list and put a #\n"
        "in front of anyone you don't want, before you run \"1 - Back up\".")
    if ask_yes_no("\nOpen the list now?", default=True):
        open_in_explorer(WHO_FILE)


def action_gallery(args):
    if not BACKUP_DIR.is_dir():
        stop("There are no backups yet.")
    for p in sorted(BACKUP_DIR.iterdir()):
        if p.is_dir() and ((p / NOT_FOUND).is_dir()
                           or any((x / "info.json").exists() for x in p.iterdir() if x.is_dir())):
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
