#!/usr/bin/env bash
# Shared launcher for Linux and Mac, used by the files in "For Linux and Mac".
# (The Windows twin is run.bat.) It finds "uv" (the small program that runs the tool),
# offers to install it if it is missing, and then starts IB-Backup.py with the action it got.
cd "$(dirname "$0")/.." || exit 1

pause() {
    if [ -t 0 ]; then
        echo
        read -r -p "Press Enter to close this window..." _
    fi
}

if [ "$1" = "open" ]; then                          # "3 - Open my backups"
    if [ -d "Backups" ]; then
        if [ "$(uname)" = "Darwin" ]; then
            open "Backups"                           # Mac: opens it in Finder
        elif command -v xdg-open >/dev/null 2>&1; then
            xdg-open "Backups" >/dev/null 2>&1 &     # Linux: opens it in the file manager
        elif command -v gio >/dev/null 2>&1; then
            gio open "Backups" >/dev/null 2>&1 &
        else
            echo "Your backups are in: $(pwd)/Backups"
            pause
        fi
    else
        echo 'There are no backups yet. Run "1 - Back up" first.'
        pause
    fi
    exit 0
fi

UV="$(command -v uv 2>/dev/null)"
[ -z "$UV" ] && [ -x "$HOME/.local/bin/uv" ] && UV="$HOME/.local/bin/uv"
[ -z "$UV" ] && [ -x "$HOME/.cargo/bin/uv" ] && UV="$HOME/.cargo/bin/uv"

if [ -z "$UV" ]; then
    echo
    echo 'This tool needs a small free program called "uv" to run, and it is not installed yet.'
    echo 'You only need to install it once. It is downloaded from its official site, astral.sh.'
    echo
    read -r -p "Install uv now? [Y/n] " answer
    case "$answer" in
        [Nn]*)
            echo
            echo "uv is not installed, so the tool can't start."
            echo "You can install it later from https://docs.astral.sh/uv/ and run this again."
            pause
            exit 1
            ;;
    esac
    if command -v curl >/dev/null 2>&1; then
        curl -LsSf https://astral.sh/uv/install.sh | sh
    elif command -v wget >/dev/null 2>&1; then
        wget -qO- https://astral.sh/uv/install.sh | sh
    else
        echo 'Please install "curl" first (for example: sudo apt install curl), then run this again.'
        pause
        exit 1
    fi
    UV="$HOME/.local/bin/uv"
    if [ ! -x "$UV" ]; then
        echo
        echo "uv could not be installed. You can install it from https://docs.astral.sh/uv/ and run this again."
        pause
        exit 1
    fi
fi

# Mac only: aria2 (the fast downloader) has no automatic package for the Mac. If Homebrew is
# already installed, offer once to add aria2 with it. Homebrew itself is never installed here.
if [ "$(uname)" = "Darwin" ] && [ "$1" = "backup" ] && [ -t 0 ] && [ ! -f "app/.no-aria2-offer" ]; then
    BREW="$(command -v brew 2>/dev/null)"
    for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do
        [ -z "$BREW" ] && [ -x "$b" ] && BREW="$b"
    done
    HAVE_ARIA2=""
    for a in "$(command -v aria2c 2>/dev/null)" /opt/homebrew/bin/aria2c /usr/local/bin/aria2c; do
        [ -n "$a" ] && [ -x "$a" ] && HAVE_ARIA2=1
    done
    if [ -n "$BREW" ] && [ -z "$HAVE_ARIA2" ]; then
        echo
        echo "Homebrew is installed on this Mac, so I can add aria2, a faster downloader."
        echo "It is optional: without it the backup works the same, a bit slower with many small files."
        read -r -p "Install aria2 for faster downloads? [y/N] " answer
        case "$answer" in
            [Yy]*)
                if "$BREW" install aria2; then
                    echo "aria2 is installed. The backup will use it from now on."
                else
                    echo "aria2 could not be installed. The backup continues with the simple downloader."
                fi
                ;;
            *)
                touch "app/.no-aria2-offer"
                echo "OK, I won't ask again. (To be asked again, delete the file app/.no-aria2-offer)"
                ;;
        esac
        echo
    fi
fi

echo "Starting... (the very first time this can take a minute)"
echo
"$UV" run --quiet "app/IB-Backup.py" "$@"
pause
