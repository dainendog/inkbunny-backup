# Inkbunny Backup Tools

**A small tool to save Inkbunny submissions on your computer: the original files, the descriptions, the story texts and the details, one folder per submission, with a gallery page to browse it all.**

It was made for people who never used a terminal: you write the usernames in a text file and double-click a file. It works on Windows, Linux and Mac. It runs with [uv](https://docs.astral.sh/uv/), so you don't have to install Python or any library by hand. This is an unofficial tool and it is not affiliated with Inkbunny. It talks to the site through its official API.

## ✨ What it does

- Saves **every submission of anyone you choose** (yours, or anyone else's) in its own folder: `<number> - <title>`.
- Inside each folder: the **description and story text** in `post.txt`, all the **original files** (images, documents, videos), the custom thumbnail when the author set one, and an `info.json` with everything the site says about the submission.
- Makes a **Gallery page** for each person, with their avatar, the date of the last backup, pictures, titles and a search box, to browse it all in your browser, even without internet.
- Works from a **list**: write as many usernames as you want in one text file and the tool goes through them one after another.
- Can **add everybody you follow** to that list with one double-click.
- **Brings your older backups together.** Files saved before with IBDownloader2, gallery-dl or a similar program are moved into the right submission folders instead of being downloaded again.
- **Keeps up with artists who changed their username,** and keeps your backup of artists who deleted their account, so everything of one artist stays in one place.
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
- **`For Linux and Mac/`**: the same three shortcuts for Linux (`.sh`) and Mac (`.command`), with a short `How to use.txt`.
- **`app/`**: the program itself (`IB-Backup.py`) and the launchers used by the shortcuts (`run.bat`, `run.sh`). You don't need to open it.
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

### On Linux or Mac

Use the files in the **`For Linux and Mac`** folder instead of the `.bat` files (the rest is the same). If **uv** is missing, they offer to install it with the official installer (type `Y`).

- **Mac:** double-click **`1 - Back up.command`**. The first time, the Mac may say it can't check the file because it came from the internet: right-click it, choose **Open**, and confirm.
- **Linux:** double-click **`1 - Back up.sh`** (some systems ask you to choose **Run** or **Run in Terminal**). If it only opens as text, open a terminal in that folder and type `bash "1 - Back up.sh"`.

To install uv yourself instead: `curl -LsSf https://astral.sh/uv/install.sh | sh`

**On a Mac, downloads use the simple downloader**, because the aria2 package installed automatically on Windows and Linux isn't available for the Mac. It works the same, a bit slower with many small files. If [Homebrew](https://brew.sh/) is already installed, `1 - Back up.command` offers once to install aria2 with it (type `Y`), and the tool uses it from then on. Homebrew itself is never installed by the tool.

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

Double-click **`3 - Open my backups.bat`**, then open **`Gallery - everyone.html`**, or the **`Gallery.html`** inside a person's folder. Click a picture to see it in a viewer. When a submission has several pictures (a comic, a series), the viewer shows all of them: use the arrows, the arrow keys, or click the picture to go to the next one, and **Esc** to close. Videos show their first frame in the gallery and play in the viewer; other files (Flash, audio, PDF...) show an icon of their type. **Folder** shows everything saved for that submission, and **Inkbunny** opens it on the site.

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

## 📦 Already have a backup made with another program?

If you backed someone up before with **IBDownloader2**, **gallery-dl** or a similar program, you don't need to download everything again:

1. Put (or copy) that person's folder inside **`Backups`**, named exactly like their Inkbunny username, for example `Backups\some_artist`. The files can stay loose in it, as the other program left them.
2. Write the username in **`Who to back up.txt`**, as usual.
3. Double-click **`1 - Back up.bat`**.

Each file that matches a submission is **moved** into that submission's folder instead of being downloaded again. A file is only used when its content is exactly the same as on Inkbunny (checked with the MD5 checksum the site provides), so it works even if the other program saved it with a different name, and a different file that happens to have the same name is never used.

After the backup, the files that are left:

- **Exact copies** of a file that is already saved are removed (the same file is kept in its submission folder).
- **Everything else** goes to the folder **`0 - Not found on Inkbunny`**. These files match no submission on Inkbunny today: the post may have been deleted, or it is hidden by your account's rating settings. The gallery shows them in a card of their own, with a page to browse them. That page shows only pictures and videos at first; click **All files** to see everything else (texts, data files from the other program, and so on). If the post shows up again later, the next backup moves the file back to its submission.

## 🏷️ Artists who changed their username

Inkbunny lets people change their username, but every account keeps the same user number, and the tool uses it to know who is who. When someone in your list changed their name:

- The list is updated to the new name by itself.
- Everything of that artist is kept together in **one folder, named after their current username**. An older folder under the old name (made by this tool or by another program) is moved into it, and nothing is overwritten or lost: an identical file is not kept twice, and a different file with the same name gets ` (2)` at the end.
- If both the old and the new name are in the list, the artist is backed up only once.
- Sometimes Inkbunny can't tell for sure who used an old name. Then the tool asks you to check: open the link it shows to see the new name, and write both names in the list with a `>` between them, like `OldName > NewName`. The backup is made under the new name, and the folder with the old name is joined to it.

## 🐾 Artists who deleted their account

Your backup is never thrown away because an artist left Inkbunny. When a name in your list can't be found anymore:

- The folder you already have is kept, and it still shows in the galleries, marked **Account not found on Inkbunny** (or **No submissions visible to your account**, when the account exists but everything is hidden by your rating settings).
- A folder made by another program is tidied the same way: its files go to `0 - Not found on Inkbunny`, and a gallery page is made for it, so you can browse it like any other backup.
- `Last backup.txt` keeps the date of the last real backup, plus the date it was checked.

## 🔄 Coming from the older version?

Just put the new files in the same folder and double-click **`1 - Back up.bat`**. The tool moves everything by itself, once: `credentials.txt` becomes `Login.txt`, the names in `queue.txt` go to `Who to back up.txt` (and its two yes/no lines to `Options.txt`), the `output` folder is renamed to `Backups`, and the text file in each submission folder is renamed to `post.txt`. Nothing already saved is changed or downloaded again. You can then delete the old `IB-Backup.py`, `IB-Follows.py` and their `.bat` files.

## ⚠️ Known limitations and troubleshooting

- **Login failed**: check `Login.txt` and that **Enable API Access** is on. The message printed by the site tells you which one it is.
- **Some submissions are missing**: your ratings are limited in your account settings, or the author blocks their submissions from other users. The tool can only save what your account can see.
- **Some files failed**: they are listed in `Failed downloads.txt` inside that person's folder. Run the backup again later: it only retries what is missing.
- **Interrupted download**: just run it again. Finished files are skipped, and unfinished ones continue.
- **Disk space**: a large account can take many gigabytes. Check your free space before the first big run.

**Please be kind to the site.** Don't set `downloads_at_once` much higher than needed, and don't run several copies at the same time. These backups are meant for personal use. Respect the rights of the authors and don't share their work without permission.

## 📋 Changelog

### 2026-12-18
- **Linux and Mac:** shortcuts for both in the `For Linux and Mac` folder (`.sh` for Linux, `.command` for Mac), with the same automatic uv installation as on Windows. On a Mac the tool uses the simple downloader, or aria2: when Homebrew is installed, the Mac shortcut offers once to add it.

### 2026-12-09
- **Backups made with other programs:** files saved with IBDownloader2, gallery-dl or similar are recognised (by name, or by content with the MD5 checksum from Inkbunny) and moved into their submission folders, so they are not downloaded again.
- **Not found on Inkbunny:** loose files that match no submission go to `0 - Not found on Inkbunny`, with a card in the gallery and a page of their own (with a "Pictures and videos" / "All files" filter). Exact copies of files already saved are removed. If a submission shows up again, its file is moved back.
- **Renamed artists:** found by themselves, including names that Inkbunny only shows as an "old name match". The folders are joined under the current name and the list is updated, keeping the old name as a note. A line like `OldName > NewName` can be written by hand when needed.
- **Deleted accounts:** the backup is kept and marked "Account not found on Inkbunny". Folders made by other programs for these artists are tidied and get a gallery too.
- **Videos and other files:** videos show their first frame and play in the viewer, audio plays there too, and files the browser can't play (Flash, AVI...) show an icon and an "Open file" button. Every file of a submission is part of the viewer.
- **Galleries:** each artist's avatar is the page icon (a paw on the main page and for artists without one), and the paw icon is now centred.

### 2026-12-01
- **Easier to use:** numbered `.bat` files, a guide (`0 - START HERE.txt`), plain text files for the login, the list and the options, and uv installed for you on the first run.
- **One program** in the `app` folder (IB-Backup and IB-Follows together), with a calm progress line and messages that say what to do.
- **Gallery pages** in the Den colors, with each artist's avatar, the date of the last backup, a search box and a viewer for submissions with several pictures.
- **Dates from Inkbunny** on the saved files and folders, `post.txt` for the text of every submission, a `Last backup.txt` per artist, and a disk space check before big backups.
- Older backups are converted by themselves (`credentials.txt`, `queue.txt` and the `output` folder).

### 2026-11-29
- **Initial release:** back up every submission of the users in a list (text, original files, custom thumbnails and details), add everyone you follow to the list, fast downloads with aria2, and safe to stop and run again.

## 🙏 Credits

- [Inkbunny API](https://wiki.inkbunny.net/wiki/API): the official documentation this tool is built on.
- [uv](https://docs.astral.sh/uv/) by Astral: runs the tool and installs what it needs.
- [aria2](https://aria2.github.io/): the fast multi-download tool. It is installed through the [aria2 Python package](https://pypi.org/project/aria2/), an unofficial wheel that bundles it.
- [httpx](https://www.python-httpx.org/): the HTTP library used for the API and as the simple downloader.

## 📜 License

Licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE). You are free to use, copy and change this code for personal use, hobby projects, study and other noncommercial purposes. You may **not** use it to make money. The code is open to read, but it is not "open source" in the strict sense because of that restriction. The license also says the software comes with no warranty and that the author is not liable for any damages. The licenses of the libraries it uses (uv, aria2, httpx) are their own.
