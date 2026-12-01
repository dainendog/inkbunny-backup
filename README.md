# Inkbunny Backup Tools

**Small Python tools to back up submissions from Inkbunny, one folder per submission, with the text, the files and the details.**

Everything runs with [uv](https://docs.astral.sh/uv/), so you don't have to install Python or any library by hand. Double-click a `.bat` file and it works. This is an unofficial tool and it is not affiliated with Inkbunny. It talks to the site through its official API.

## ✨ What it does

- Saves **every submission of any user** (yours, or anyone you follow) in its own folder: `<id> - <title>`.
- Inside each folder: the **description and story text** as a `.txt`, all the **original files** (images, documents, videos), the custom thumbnail when the author set one, and an `info.json` with everything the API says about the submission.
- Works from a **queue**: list as many usernames as you want in one text file and the tool goes through them one after another.
- Can **add everybody you follow** to that queue automatically.
- Downloads many files at once (with [aria2](https://aria2.github.io/), installed for you), which is very fast, even with lots of small files.
- **Never downloads or rewrites what you already have.** You can stop it at any time and run it again to continue, or run it weeks later to pick up only the new submissions.
- Writes a **`log.txt`** of every run, so problems are easy to find.

## 📁 What each file does

- **`IB-Backup.py`**: the main tool. Reads the queue and downloads everything.
- **`IB-Backup.bat`**: double-click to run `IB-Backup.py`. The window stays open at the end so you can read the result.
- **`IB-Follows.py`** and **`IB-Follows.bat`**: read the list of users you follow and add the new ones to `queue.txt`.
- **`credentials.txt`**: your Inkbunny username and password (see below). Created on the first run if it doesn't exist.
- **`queue.txt`**: the settings and the list of usernames to back up. Created on the first run if it doesn't exist.
- **`output/`**: where the backups go, one folder per user. Created automatically.
- **`log.txt`**, **`aria2-log.txt`**, **`failed.txt`**: logs and the list of files that could not be downloaded (only if something went wrong).

## 🚀 Installation

1. Install **uv**. On Windows, open PowerShell and run:

   ```
   winget install --id=astral-sh.uv -e
   ```

   or, if you don't have `winget`:

   ```
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```

   On macOS or Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`
2. Close and reopen the terminal (or restart the computer) so the `uv` command is found.
3. Get the files:
   - **Easiest:** [download the ZIP](https://github.com/dainendog/inkbunny-backup/archive/refs/heads/main.zip) (or click the green **Code** button at the top of this page, then **Download ZIP**). Right-click the downloaded file, choose **Extract All**, and open the extracted `inkbunny-backup-main` folder. Put it anywhere you like, for example in your Documents.
   - **If you use Git:** `git clone https://github.com/dainendog/inkbunny-backup.git`, then open the `inkbunny-backup` folder. Later, `git pull` inside it gets the newest version.
4. Double-click **`IB-Backup.bat`**. The first run downloads Python packages (a few seconds), creates `credentials.txt` if it doesn't exist, and stops so you can fill it in. The next run creates `queue.txt` the same way.

**Tip:** you don't need to install Python. `uv` takes care of it.

## 🔑 Setting up your login

1. On Inkbunny, open your [Account Settings](https://inkbunny.net/account.php#misc) and turn on **Enable API Access**. Without it the login is refused.
2. Open **`credentials.txt`** and write your login like this:

   ```
   username=YourLogin
   password=Your pass&word!with#symbols
   ```

   Everything after the first `=` is your password, exactly as typed. Symbols are fine, and you don't need quotes. Just don't leave a space at the end of the line.
3. Save the file. Your password is only sent to Inkbunny's login, and it is never written to the log.

**Tip:** the tool only sees what your account can see. If you hide the **Mature** or **Adult** ratings in your account settings, those submissions will not be downloaded. Turn them on in **Account Settings → Ratings** if you want everything.

## 📋 How to use it

### 1. Fill in the queue

Open **`queue.txt`**. It looks like this:

```
# Line 1: download the files too (images, documents...)?  yes or no
yes
# Line 2: update submissions that are already saved?  yes or no
no
# Then one Inkbunny username per line.
some_username
https://inkbunny.net/another_username
```

- **Line 1**: `yes` downloads the files too. `no` saves only the text and details.
- **Line 2**: `no` means nothing already saved is touched, and only **new** submissions are added (fast). `yes` re-reads the descriptions and details and rewrites the `.txt` and `info.json`, and downloads files that were added later. Files already on your disk are never downloaded again.
- **Then**: one username per line. A profile link works too. Lines starting with `#` are ignored.

### 2. (Optional) Add everybody you follow

Double-click **`IB-Follows.bat`**. It adds the users you follow to the end of `queue.txt`.

- It only adds names that are not in the queue yet (upper and lower case don't matter).
- It never removes or changes what you wrote.
- If you don't want someone to be backed up, comment the line (`# username`). The tool understands that as "skip this one" and won't add them again.

**Tip:** the first time can bring in a lot of people, and a full backup can take a lot of disk space. Open `queue.txt` and comment out the ones you don't want before the first big run.

### 3. Run the backup

Double-click **`IB-Backup.bat`** and wait. When it finishes, it prints a summary of each user. Run it again whenever you want to pick up new submissions.

You can also run one user straight from the terminal, ignoring the queue:

```
uv run IB-Backup.py username
uv run IB-Backup.py username text      (text only, no files)
uv run IB-Backup.py username yes update (also update what is already saved)
```

## 📂 What you get

```
output/
  username/
    12345 - Title of the submission/
      12345 - Title of the submission.txt   (description, story text, tags, date, link)
      info.json                             (everything the API returned)
      image.png                             (the original files)
      thumbnail - custom.jpg                (only if the author uploaded a custom thumbnail)
```

If a submission has several files (a comic, a series), they are numbered in order: `01 - page.png`, `02 - page.png`, and so on.

## ⚙️ Settings

At the top of `IB-Backup.py` you can change:

- **`DOWNLOAD_WORKERS`**: how many files are downloaded at the same time (default `20`). Lower it if the site starts refusing connections.
- **`USE_ARIA2`**: `True` uses aria2 when available, `False` uses plain Python.
- **`THUMBNAILS`**: `"custom"` saves the thumbnails the author uploaded, `"off"` skips them.
- **`CLEAN_BBCODE`**: `False` (the default) keeps Inkbunny's formatting codes (`[b]`, `[url=...]`) exactly as they are in the saved text. `True` turns them into plain text.

## ⚠️ Known limitations and troubleshooting

- **Login failed**: check `credentials.txt` and that **Enable API Access** is on. The message printed by the site tells you which one it is.
- **Some submissions are missing**: your ratings are limited in your account settings, or the author blocks their submissions from other users. The tool can only download what your account can see.
- **Files fail with 403**: make sure you have the latest version of the tool. Inkbunny only serves files to requests that say they come from `https://inkbunny.net`, and the tool does that. A few files that still fail are listed in `failed.txt`, and running the tool again retries them.
- **Interrupted download**: just run it again. Finished files are skipped, and unfinished ones continue.
- **Disk space**: a large account can take many gigabytes. Check your free space before the first run.

**Please be kind to the site.** Don't set `DOWNLOAD_WORKERS` much higher than needed, and don't run several copies at the same time. These backups are meant for personal use. Respect the rights of the authors and don't share their work without permission.

## 🙏 Credits

- [Inkbunny API](https://wiki.inkbunny.net/wiki/API): the official documentation this tool is built on.
- [uv](https://docs.astral.sh/uv/) by Astral: runs the scripts and installs what they need.
- [aria2](https://aria2.github.io/): the fast multi-download tool. It is installed through the [aria2 Python package](https://pypi.org/project/aria2/), an unofficial wheel that bundles it.
- [httpx](https://www.python-httpx.org/): the HTTP library used for the API and as a fallback downloader.

## 📜 License

Licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE). You are free to use, copy and change this code for personal use, hobby projects, study and other noncommercial purposes. You may **not** use it to make money. The code is open to read, but it is not "open source" in the strict sense because of that restriction. The licenses of the libraries it uses (uv, aria2, httpx) are their own.
