<div align="center">

<img src="icon.svg" width="96" alt="">

# Windows 11 File Explorer for Linux

**A native Linux file manager that looks and works like File Explorer in Windows 11.**

Tabs, Home, Gallery, This PC, the Windows 11 toolbar and right-click menu, in light and dark.

[Install](#install) · [Features](#features) · [Shortcuts](#keyboard-shortcuts) · [Differences from Windows](#how-it-differs-from-windows) · [FAQ](#faq) · [Development](#development) · [License](#license)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/home-dark.png">
  <img src="docs/screenshots/home-light.png" alt="Windows 11 style File Explorer running on Linux, showing Home with Quick access, Favorites and Recent files">
</picture>

</div>

If you moved from Windows to Linux and miss File Explorer, this is for you. It is a desktop app written in
Python and Qt, not a theme and not a web page: it copies, moves, searches, previews and recycles your real
files, and it can replace your default file manager.

> [!NOTE]
> This is a new project. Mounting and ejecting drives and connecting to network folders have not been tested on
> real hardware yet. If something goes wrong, please open an
> [issue](https://github.com/WakifRajin/win11-file-explorer-linux/issues).

## Install

### Ubuntu, Debian, Linux Mint, Pop!_OS and Zorin OS

Add the app's repository once, then install it with `apt`:

```bash
sudo wget -qO /usr/share/keyrings/win11-file-explorer.gpg https://wakifrajin.github.io/win11-file-explorer-linux/win11-file-explorer.gpg
echo "deb [signed-by=/usr/share/keyrings/win11-file-explorer.gpg] https://wakifrajin.github.io/win11-file-explorer-linux stable main" | sudo tee /etc/apt/sources.list.d/win11-file-explorer.list
sudo apt update
sudo apt install win11-file-explorer
```

New versions then arrive with your other system updates. The repository also has `win11-desktop`, the
[Windows 11 Desktop](https://github.com/WakifRajin/win11-desktop-linux) with a taskbar, Settings, Task Manager and a newer
version of this File Explorer; it takes the place of this package.

To install without the repository, download the `.deb`
file from the [latest release](https://github.com/WakifRajin/win11-file-explorer-linux/releases/latest) and run
`sudo apt install ./win11-file-explorer_*_all.deb` in the folder it was saved in.

**File Explorer** is now in your applications menu. To open folders with it, and "Show in folder" in other apps
such as browsers, run this once:

```bash
win11-file-explorer --make-default
```

`win11-file-explorer --undo-default` goes back, and `sudo apt remove win11-file-explorer` uninstalls it.

### From source

For other distributions, or to work on the code. `install.sh` itself needs no root access and only changes your
own account:

```bash
sudo apt install git python3-pyqt5 python3-pyqt5.qtsvg python3-gi
git clone https://github.com/WakifRajin/win11-file-explorer-linux.git
cd win11-file-explorer-linux
./install.sh
```

| Command | What it does |
|---|---|
| `./install.sh` | Adds File Explorer to your applications menu |
| `./install.sh --default` | Also opens folders with it, and "Show in folder" in other apps |
| `./install.sh --desktop` | Also puts a shortcut on the desktop |
| `./install.sh --remove` | Undoes all of the above |

`--default` and `--desktop` can be used together. The app runs from this folder, so keep it; if you move it, run
`./install.sh` again. To try it without installing, run `./file-explorer`.

<details>
<summary>Other distributions, optional extras and updating</summary>

- **Fedora:** install from source, with `sudo dnf install git python3-qt5 python3-gobject` first.
- **Arch, Manjaro:** install from source, with `sudo pacman -S git python-pyqt5 qt5-svg python-gobject` first.
- **Thumbnails** for videos and PDFs appear when `ffmpegthumbnailer` and `poppler-utils` are installed.
- **Update** with `sudo apt update && sudo apt upgrade` if you added the repository, by installing the newer `.deb`
  if you downloaded it, or with `git pull` if you installed from source.

It is developed and tested on Ubuntu 24.04 with GNOME on X11. Other distributions and desktops should work
but have not been tested. On Wayland it runs through XWayland, also untested. Reports are welcome in
[Issues](https://github.com/WakifRajin/win11-file-explorer-linux/issues).

</details>

## Features

### The Windows 11 look

Rounded windows with shadows, a title bar tinted by your wallpaper, tabs, the command bar, and the
Windows 11 context menu with its row of icons. The theme follows your system, or you can pick light or dark.

![Right-click menu in the Windows 11 style on Linux](docs/screenshots/context-menu.png)

### Home, Gallery and This PC

Home collects pinned folders, favorites and recent files. Gallery shows your pictures by month. This PC
lists drives with their free space, and lets you mount and eject them.

| Gallery | This PC |
|---|---|
| ![Gallery showing pictures grouped by month](docs/screenshots/gallery.png) | ![This PC showing drives and free space](docs/screenshots/this-pc.png) |

### Eight views, sorting and grouping

Extra large, large, medium and small icons, list, details, tiles and content. Every folder remembers its
view. Sort and group by name, date, type or size; Downloads is grouped by date from the start.

| Icons with the details pane | Downloads grouped by date |
|---|---|
| ![Pictures folder with thumbnails and the details pane](docs/screenshots/pictures-details.png) | ![Downloads folder grouped by date](docs/screenshots/downloads.png) |

### Preview and search

The preview pane shows a file without opening it. Search looks through subfolders and understands
`*.pdf`, `ext:docx` and `kind:picture`.

| Preview pane | Search |
|---|---|
| ![Preview pane showing a text file](docs/screenshots/preview.png) | ![Search results](docs/screenshots/search.png) |

### File operations

- Progress with a speed graph, pause and cancel
- The familiar choice when names clash: replace, skip, or decide for each file
- Undo and redo for copy, move, rename, new and delete
- Rename several files at once
- Recycle Bin with restore
- Compress to ZIP, TAR or TAR.GZ, and Extract All for ZIP and TAR
- Properties, with permissions and details
- Drag and drop, and a clipboard shared with other Linux file managers

<p>
  <img src="docs/screenshots/copy.png" width="49%" alt="Copy progress with speed graph">
  <img src="docs/screenshots/conflict.png" width="49%" alt="Replace or Skip Files dialog">
</p>
<p align="center"><img src="docs/screenshots/properties.png" width="45%" alt="Properties dialog"></p>

### Network folders

Type an address such as `smb://server/share` or `sftp://host/path` in the address bar to connect.

## Keyboard shortcuts

| Keys | Action |
|---|---|
| <kbd>Ctrl</kbd>+<kbd>T</kbd> / <kbd>Ctrl</kbd>+<kbd>W</kbd> / <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>T</kbd> | New tab, close tab, reopen closed tab |
| <kbd>Ctrl</kbd>+<kbd>Tab</kbd>, <kbd>Ctrl</kbd>+<kbd>1</kbd> to <kbd>9</kbd> | Switch tab |
| <kbd>Ctrl</kbd>+<kbd>N</kbd> | New window |
| <kbd>Alt</kbd>+<kbd>←</kbd> / <kbd>→</kbd> / <kbd>↑</kbd>, <kbd>Backspace</kbd> | Back, forward, up, back |
| <kbd>Ctrl</kbd>+<kbd>L</kbd>, <kbd>Alt</kbd>+<kbd>D</kbd>, <kbd>F4</kbd> | Edit the address. `cmd` opens a terminal in the folder |
| <kbd>Ctrl</kbd>+<kbd>F</kbd>, <kbd>F3</kbd> | Search |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>1</kbd> to <kbd>8</kbd>, <kbd>Ctrl</kbd>+wheel | Change the view |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>N</kbd> | New folder |
| <kbd>F2</kbd> | Rename, also several items at once |
| <kbd>Delete</kbd>, <kbd>Shift</kbd>+<kbd>Delete</kbd> | Move to Recycle Bin, delete permanently |
| <kbd>Ctrl</kbd>+<kbd>Z</kbd> / <kbd>Ctrl</kbd>+<kbd>Y</kbd> | Undo, redo |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>C</kbd> | Copy as path |
| <kbd>Alt</kbd>+<kbd>Enter</kbd> | Properties |
| <kbd>Alt</kbd>+<kbd>P</kbd>, <kbd>Alt</kbd>+<kbd>Shift</kbd>+<kbd>P</kbd> | Preview pane, details pane |
| <kbd>Ctrl</kbd>+<kbd>H</kbd> | Show or hide hidden items |

## Command line

```bash
win11-file-explorer ~/Documents ~/Downloads     # each folder opens in its own tab
win11-file-explorer thispc:                     # also home:, gallery: and trash:
win11-file-explorer --select ~/notes.txt        # shows the file selected in its folder
win11-file-explorer --properties ~/notes.txt    # the same, and opens its Properties
win11-file-explorer --make-default              # opens folders with it; --undo-default goes back
```

## How it differs from Windows

- **Font.** Segoe UI may not be redistributed. It is used if you have it installed; otherwise Open Sans is.
- **Icons** are drawn for this project in the same style.
- **Paths** are Linux paths. The system disk is "Local Disk (/)".
- **Recycle Bin** is in the navigation pane.
- **File name extensions** are shown by default. Turn them off under *View > Show*.
- **Hidden** means the name starts with a dot, so ticking *Hidden* in Properties renames the item.
- **Archives** open in your archive app. They cannot be browsed like folders.
- **Not included:** OneDrive, libraries, the classic "Show more options" menu, and snap layouts on the maximize button.

## FAQ

**Can it replace Nautilus, Nemo, Dolphin or Thunar?**
Yes. `win11-file-explorer --make-default` makes folders open with it, and `win11-file-explorer --undo-default` goes
back to your desktop's own file manager, which stays installed all along.

**"Show in folder" still opens GNOME Files sometimes. Why?**
Only one program can answer those requests at a time. If GNOME Files is already running when the first request
comes in, it answers. Once File Explorer has answered, it keeps the job until you log out.

**Where are my settings?**
In `~/.config/win11-file-explorer/settings.json`. Delete the file to start over.

**Is this made by Microsoft?**
No. This is an independent project, not affiliated with or endorsed by Microsoft. Windows is a trademark of
Microsoft. It contains no Microsoft code, fonts or icon files.

## Development

There is nothing to build. Edit the code and run `./file-explorer`.

| File | Role |
|---|---|
| `explorer/window.py`, `tab.py`, `tabstrip.py` | Window, commands and menus; tab state; title bar |
| `explorer/itemview.py` | The file area: all views, selection, rename, drag and drop |
| `explorer/navpane.py`, `addressbar.py`, `sidepane.py`, `dialogs.py` | The parts around it |
| `explorer/ops.py`, `jobs.py` | File operations and undo; progress, conflicts and clipboard |
| `explorer/fs.py`, `thumbs.py`, `launch.py`, `settings.py` | Listing, drives, recycle bin, search; thumbnails; opening files; settings |
| `explorer/service.py`, `defaults.py` | "Show in folder" for other programs, over D-Bus; becoming the default app |
| `explorer/theme.py`, `icons.py`, `widgets.py`, `x11.py` | Colours, artwork, controls, window shadow |

Run the tests with:

```bash
python3 tests/test_ops.py
python3 tests/test_ui.py
```

They use temporary folders and their own recycle bin, so your files are never touched.

`packaging/build-deb.sh` builds the `.deb` into `dist/`. The version comes from `explorer/__init__.py`.
`packaging/build-apt-repo.sh` builds the signed APT repository, and with `--publish` puts it on the `gh-pages` branch.
Given a `.deb`, such as a new `win11-desktop`, it adds that one instead. What was published before is kept.

## License

Copyright © 2026 Azwad Wakif Rajin. Released under the [GNU General Public License v3.0](LICENSE): you may
use, change and share it, and versions you distribute must stay under the same license with their source code.
