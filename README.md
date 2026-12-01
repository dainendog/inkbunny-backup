# Inkbunny Backup Tools

**A small tool to save Inkbunny submissions on your computer: the original files, the descriptions, the story texts and the details, one folder per submission, with a gallery page to browse it all.**

It was made for people who never used a terminal: you write the usernames in a text file and double-click a `.bat` file. It runs with [uv](https://docs.astral.sh/uv/), so you don't have to install Python or any library by hand. This is an unofficial tool and it is not affiliated with Inkbunny. It talks to the site through its official API.

## ✨ What it does

- Saves **every submission of anyone you choose** (yours, or anyone else's) in its own folder: `<number> - <title>`.
- Inside each folder: the **description and story text** in `post.txt`, all the **original files** (images, documents, videos), the custom thumbnail when the author set one, and an `info.json` with everything the site says about the submission.
- Makes a **Gallery page** for each person, with their avatar, the date of the last backup, pictures, titles and a search box, to browse it all in your browser, even without internet.
- Works from a **list**: write as many usernames as you want in one text file and the tool goes through them one after another.
- Can **add everybody you follow** to that list with one double-click.
- Downloads many files at once (with [aria2](https://aria2.github.io/), installed for you), which is very fast, even with lots of small files.
- **Only reads from Inkbunny.** It never changes anything on the site.
- **Never downloads or rewrites what you already have.** You can close it at any time and run it again to continue, or run it weeks later to pick up only the new submissions.

## 📁 What each file does

- **`0 - START HERE.txt`**: a short step by step guide, for whoever is using the tool.
- **`1 - Back up.bat`**: backs up everyone in the list.
- **`2 - Add everyone I follow.bat`**: adds the people you follow on Inkbunny to the list.
- **`3 - Open my backups.bat`**: opens the folder with everything saved.
- **`Who to back up.txt`**: the usernames to back up, one per line.
- **`Options.txt`**: download the files or only the texts, look again at what is already saved, and a few advanced settings.
- **`Login.txt`**: your Inkbunny username and password. Created on the first run.
- **`app/`**: the program itself (`IB-Backup.py`) and the launcher used by the `.bat` files. You don't need to open it.
- **`Backups/`**: everything saved, one folder per person. Created automatically.
- **`Log.txt`**: a record of every run, useful when asking for help. It never contains your password.

Each `.txt` file explains itself at the top, so you don't need this page to fill them in.

## 🚀 Installation

1. Get the files: [download the ZIP](https://github.com/dainendog/inkbunny-backup/archive/refs/heads/main.zip). Right-click the downloaded file, choose **Extract All**, and open the extracted `inkbunny-backup-main` folder. Put it anywhere you like, for example in your Documents.

   **If you use Git:** `git clone https://github.com/dainendog/inkbunny-backup.git`, then open the `inkbunny-backup` folder. Later, `git pull` inside it gets the newest version.
2. Double-click **`1 - Back up.bat`**. If **uv** is not installed yet, it offers to install it for you (type `Y`). The first run also downloads what the tool needs (it can take a minute) and creates `Login.txt`.

**Prefer to install uv yourself?** On Windows, open PowerShell and run:

```
winget install --id=astral-sh.uv -e
```

or, if you don't have `winget`:

```
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

**Tip:** you don't need to install Python. `uv` takes care of it.

## 🔑 Setting up your login

1. On Inkbunny, open your [Account Settings](https://inkbunny.net/account.php#misc) and turn on **Enable API Access**. Without it the login is refused.
2. Open **`Login.txt`** and write your login right after the `=` signs:

   ```
   username=YourLogin
   password=Your pass&word!with#symbols
   ```

   Everything after the first `=` is your password, exactly as typed. Symbols are fine, and you don't need quotes. Just don't leave a space at the end of the line.
3. Save the file. Your password is only sent to Inkbunny's login, and it is never written to the log.

**Tip:** the tool only sees what your account can see. If you hide the **Mature** or **Adult** ratings in your account settings, those submissions are not saved. Turn them on in **Account Settings → Ratings** first. The tool warns you when this happens.

## 📋 How to use it

### 1. Say who to back up

Open **`Who to back up.txt`** and write the usernames **under** the line that says `WRITE THE USERNAMES BELOW THIS LINE`, one per line:

```
======= WRITE THE USERNAMES BELOW THIS LINE =======
some_artist
https://inkbunny.net/another_artist
# someone_i_skip_for_now
```

- A profile link works too. Upper and lower case don't matter.
- A `#` in front of a name skips it without deleting it.

Or double-click **`2 - Add everyone I follow.bat`**. It adds the people you follow to the end of the list. It never removes or changes what you wrote, and a name you skipped with `#` is never added back.

**Tip:** backing up many people can take a lot of disk space and time. The first time, try with one or two names. The tool also warns you if your drive is almost full.

### 2. Back up

Double-click **`1 - Back up.bat`** and wait. It shows how far it got for each person, and a summary at the end. You can close the window at any time: the next run continues from there.

Run it again whenever you want to pick up new submissions.

### 3. Look at what you saved

Double-click **`3 - Open my backups.bat`**, then open **`Gallery - everyone.html`**, or the **`Gallery.html`** inside a person's folder. Click a picture to see it in a viewer. When a submission has several pictures (a comic, a series), the viewer shows all of them: use the arrows, the arrow keys, or click the picture to go to the next one, and **Esc** to close. **Folder** shows everything saved for that submission, and **Inkbunny** opens it on the site.

## 📂 What you get

```
Backups/
  Gallery - everyone.html          (everyone you backed up, in alphabetical order)
  username/
    Gallery.html                   (browse this person's backup)
    Last backup.txt                (when the last backup was made, and how it went)
    avatar.png                     (the person's avatar)
    12345 - Title of the submission/
      post.txt                     (description, story text, tags, date, link)
      info.json                    (everything the site returned)
      image.png                    (the original files)
      thumbnail - custom.jpg       (only if the author uploaded a custom thumbnail)
```

If a submission has several files (a comic, a series), they are numbered in order: `01 - page.png`, `02 - page.png`, and so on.

**Dates:** each file keeps the date it was uploaded to Inkbunny, `post.txt` and `info.json` the date the submission was published, and each submission folder the date of its newest file. Sort by **Date modified** in Windows Explorer to see them in the order they were posted. (Inkbunny doesn't record when a description or title was edited, so that date can't be kept.)

## ⚙️ Options

All in **`Options.txt`**:

- **`download_files`**: `yes` (default) saves the files too. `no` saves only the texts and details.
- **`update_saved`**: `no` (default) only adds **new** submissions and never touches what is saved. `yes` reads the descriptions and details again, rewrites the `.txt` and `info.json`, and downloads files that were added later. Files already on your computer are never downloaded again.
- **`custom_thumbnails`**: `yes` (default) also saves the thumbnail the author uploaded.
- **`make_gallery`**: `yes` (default) makes the gallery pages.
- **`downloads_at_once`**: how many files are downloaded at the same time (default `20`). Lower it if downloads keep failing.
- **`keep_bbcode`**: `yes` (default) keeps Inkbunny's formatting codes (`[b]`, `[url=...]`) in the saved text, exactly as on the site. `no` turns them into plain text.
- **`fast_downloads`**: `yes` (default) uses aria2. `no` uses the simple downloader.

**From a terminal**, in the main folder, you can also back up one person without touching the list: `uv run app/IB-Backup.py backup username`. And `uv run app/IB-Backup.py gallery` rebuilds the gallery pages.

## 🔄 Coming from the older version?

Just put the new files in the same folder and double-click **`1 - Back up.bat`**. The tool moves everything by itself, once: `credentials.txt` becomes `Login.txt`, the names in `queue.txt` go to `Who to back up.txt` (and its two yes/no lines to `Options.txt`), the `output` folder is renamed to `Backups`, and the text file in each submission folder is renamed to `post.txt`. Nothing already saved is changed or downloaded again. You can then delete the old `IB-Backup.py`, `IB-Follows.py` and their `.bat` files.

## ⚠️ Known limitations and troubleshooting

- **Login failed**: check `Login.txt` and that **Enable API Access** is on. The message printed by the site tells you which one it is.
- **Some submissions are missing**: your ratings are limited in your account settings, or the author blocks their submissions from other users. The tool can only save what your account can see.
- **Some files failed**: they are listed in `Failed downloads.txt` inside that person's folder. Run the backup again later: it only retries what is missing.
- **Interrupted download**: just run it again. Finished files are skipped, and unfinished ones continue.
- **Disk space**: a large account can take many gigabytes. Check your free space before the first big run.

**Please be kind to the site.** Don't set `downloads_at_once` much higher than needed, and don't run several copies at the same time. These backups are meant for personal use. Respect the rights of the authors and don't share their work without permission.

## 🙏 Credits

- [Inkbunny API](https://wiki.inkbunny.net/wiki/API): the official documentation this tool is built on.
- [uv](https://docs.astral.sh/uv/) by Astral: runs the tool and installs what it needs.
- [aria2](https://aria2.github.io/): the fast multi-download tool. It is installed through the [aria2 Python package](https://pypi.org/project/aria2/), an unofficial wheel that bundles it.
- [httpx](https://www.python-httpx.org/): the HTTP library used for the API and as the simple downloader.

## 📜 License

Licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE). You are free to use, copy and change this code for personal use, hobby projects, study and other noncommercial purposes. You may **not** use it to make money. The code is open to read, but it is not "open source" in the strict sense because of that restriction. The license also says the software comes with no warranty and that the author is not liable for any damages. The licenses of the libraries it uses (uv, aria2, httpx) are their own.
