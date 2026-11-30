# MangaDex Chapter Downloader

> Download MangaDex chapters and pack each one into its own **PDF**, **CBZ**, **ZIP** or image folder, with a command line inspired by [yt-dlp](https://github.com/yt-dlp/yt-dlp).

![Python](https://img.shields.io/badge/python-3.9%2B-blue)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey)
![License](https://img.shields.io/badge/license-MIT-green)

`md-dlp.py` is a single-file wrapper around [`mangadex-downloader`](https://github.com/mansuf/mangadex-downloader). It talks to the MangaDex API to work out which chapters you want, downloads them, and turns every chapter into a tidy, properly named file.

---

## Table of Contents

- [Features](#features)
- [Requirements](#requirements)
- [Installation](#installation)
- [Quick Start](#quick-start)
- [Usage](#usage)
  - [Single chapter](#single-chapter)
  - [Bulk download](#bulk-download)
  - [Search by name](#search-by-name)
  - [Inspecting without downloading](#inspecting-without-downloading)
  - [Output formats](#output-formats)
  - [Output templates](#output-templates)
  - [Batch files](#batch-files)
  - [Download archive](#download-archive)
  - [Config files](#config-files)
- [Command-Line Reference](#command-line-reference)
- [Examples](#examples)
- [How It Works](#how-it-works)
- [Troubleshooting](#troubleshooting)
- [Exit Codes](#exit-codes)
- [Disclaimer](#disclaimer)
- [License](#license)

---

## Features

**Downloading**
- Download a single chapter, or a whole range from a title link or any chapter link
- One file per chapter, named `<Manga title> - Chapter <n>` by default
- Automatic retries, rate-limit handling (HTTP 429) and polite delays between chapters
- Skips chapters that already exist, and can remember everything it has downloaded across runs
- A failed chapter never stops the rest; a summary is printed at the end

**Search**
- Find a series by name with `-S "title"`, pick it from a numbered list, then choose chapters
- Matches alternative titles too, and only shows series that have chapters in your language
- Scriptable with `--search-select N`, and usable inside batch files via `mdsearch:` links

**Selection**
- Chapter ranges such as `24-32,35,40.5-42`, or `all`
- `--last N` for the newest chapters
- Filter by publish date and by scanlation group
- When several groups uploaded the same chapter, the best version (most pages) is picked automatically, or keep them all

**Output**
- PDF, CBZ (with embedded `ComicInfo.xml`), ZIP, or a plain folder of images
- Fully customizable file names and folders through output templates
- Optional PDF page shrinking, page exclusion, metadata files, and post-download commands

**Convenience**
- yt-dlp-style options: `-F`, `-s`, `--print`, `-j`, `-a`, `--download-archive`, `--exec`
- Config files so your favourite options are always applied
- Proxy support and a pass-through for extra `mangadex-downloader` arguments

---

## Requirements

- **Python 3.9 or newer**
- [`Pillow`](https://pypi.org/project/pillow/)
- [`mangadex-downloader`](https://pypi.org/project/mangadex-downloader/)

---

## Installation

```bash
# 1. Get the script
git clone https://github.com/<your-username>/<your-repo>.git
cd <your-repo>

# 2. (Recommended) create a virtual environment
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

# 3. Install the dependencies
pip install pillow mangadex-downloader
```

You can also just download `md-dlp.py` on its own and run it anywhere; it has no other files to install.

Check that everything works:

```bash
python md-dlp.py --help
```

---

## Quick Start

```bash
# One chapter
python md-dlp.py "https://mangadex.org/chapter/<chapter-id>"

# Chapters 24 to 32 of a series
python md-dlp.py "https://mangadex.org/title/<title-id>" -c 24-32

# Everything, as CBZ files
python md-dlp.py "https://mangadex.org/title/<title-id>" -c all -f cbz

# Just the 5 newest chapters
python md-dlp.py "https://mangadex.org/title/<title-id>" --last 5

# No link? Search by name
python md-dlp.py -S "one piece"
```

Files are saved **next to the script** unless you set a folder with `-P`.

---

## Usage

```text
python md-dlp.py [options] URL [URL ...]
```

A link can be either:

| Link type | Example | Notes |
|-----------|---------|-------|
| Chapter link | `https://mangadex.org/chapter/<id>` | Downloads that chapter. Add `-c` to use it as a shortcut to its whole series. |
| Title link | `https://mangadex.org/title/<id>` | Needs a selection: `-c`, `--last`, date filters, or `-F`. |

> A title link without a selection is rejected on purpose, so you never accidentally download an entire series.

### Single chapter

```bash
python md-dlp.py "https://mangadex.org/chapter/<id>"
python md-dlp.py "https://mangadex.org/chapter/<id>" -o "custom name"
python md-dlp.py "https://mangadex.org/chapter/<id>" -x 5,12,30-33   # skip pages 5, 12 and 30-33
python md-dlp.py "https://mangadex.org/chapter/<id>" --keep          # keep the raw images in ./PNG/
```

### Bulk download

```bash
python md-dlp.py "https://mangadex.org/title/<id>" -c 24-32
python md-dlp.py "https://mangadex.org/title/<id>" -c 24-32,35,40-42
python md-dlp.py "https://mangadex.org/title/<id>" -c 24-32 --lang es
python md-dlp.py "https://mangadex.org/chapter/<id>" -c 24-32       # any chapter link works too
```

Chapters that already exist are skipped (use `--overwrite` to redo them). Chapters that are only hosted on external sites cannot be downloaded and are skipped. Chapter numbers that MangaDex does not have in your language are reported.

### Search by name

Don't have a link? Search MangaDex by title with `-S` / `--search`:

```bash
python md-dlp.py -S "one piece"
```

You get a numbered list (title, year, status, author, rating, available languages, ID). Type a number to choose a series, then tell the script which chapters you want:

```text
Results for "one piece":

1. One Piece (1997) [ongoing]
   by Eiichiro Oda | safe | languages: en, es, fr | <id>
2. ...

Select a title [1-10, q to quit]: 1
Which chapters? Examples: 1-10 | 5,7,12 | all | last 3 | Enter = just list the chapters
> 1-5
```

Pressing Enter at the chapter prompt just lists the series' chapters (same as `-F`).

Skip the prompts by giving the options up front:

```bash
# Search, choose interactively, then download chapters 1-5
python md-dlp.py -S "one piece" -c 1-5

# Fully automatic: take the top result (handy for scripts)
python md-dlp.py -S "one piece" --search-select 1 -c 1-5 -f cbz

# Only show the results, then exit
python md-dlp.py -S "one piece" --search-only

# yt-dlp-style search links (the number is how many results to show)
python md-dlp.py "mdsearch5:one piece" --search-only

# Titles that have Spanish chapters
python md-dlp.py -S "berserk" --lang es

# Include titles with no chapters in your language
python md-dlp.py -S "berserk" --search-any-lang
```

Notes:
- Searching also matches alternative titles (for example Japanese or romanized names). When that is why a result matched, it is shown as "also known as".
- By default only series with chapters in `--lang` (default `en`) are listed.
- `-S` can be repeated, and `mdsearch:` lines work inside [batch files](#batch-files).
- In a non-interactive context (cron, pipes) the script can't ask you anything, so use `--search-select N` together with `-c`, `--last` or `-F`.

### Inspecting without downloading

```bash
# List the available chapters (number, volume, pages, language, date, group, title, ID)
python md-dlp.py "https://mangadex.org/title/<id>" -F

# Show what would be saved, without downloading anything
python md-dlp.py "https://mangadex.org/title/<id>" -c 1-5 -s

# Print your own line per chapter
python md-dlp.py "https://mangadex.org/title/<id>" -c 1-5 --print "%(chapter)s: %(title)s"

# Dump metadata as JSON (one object per line)
python md-dlp.py "https://mangadex.org/title/<id>" -c 1-5 -j
```

### Output formats

Choose with `-f` / `--format`:

| Format | Result |
|--------|--------|
| `pdf` *(default)* | One PDF per chapter. Pages are flattened to RGB; transparency becomes white. Title and author are embedded as metadata. |
| `cbz` | A comic-book archive containing the original, untouched images plus a `ComicInfo.xml` (series, number, volume, title, writer, language, year, page count, scan group, web link) that readers like Komga, Kavita and Calibre understand. |
| `zip` | Same as CBZ but without `ComicInfo.xml`. |
| `images` | A folder per chapter containing numbered images (`001.jpg`, `002.png`, ...). |

Use `--no-embed-metadata` to leave metadata out, and `--max-width 1200` to shrink wide PDF pages and get smaller files.

### Output templates

`-o` / `--output` takes a template. Write `/` to create sub-folders. The file extension is added automatically.

```bash
python md-dlp.py "<title link>" -c all \
  -o "%(manga)s/Vol %(volume)s/Ch %(chapter_pad)s - %(title)s" -P ~/Manga
```

This produces something like:

```text
~/Manga/
└── Some Manga/
    └── Vol 2/
        ├── Ch 010 - The Start.pdf
        └── Ch 011 - The Road.pdf
```

**Available fields**

| Field | Meaning | Example |
|-------|---------|---------|
| `%(manga)s` | Series title | `Some Manga` |
| `%(author)s` | Author(s) | `Jane Doe` |
| `%(year)s` | Year the series started | `2019` |
| `%(chapter)s` | Chapter number | `24.5` |
| `%(chapter_pad)s` | Zero-padded chapter number (good for sorting) | `024.5` |
| `%(chapter_label)s` | `Chapter 24.5`, or the chapter title / `Oneshot` if it has no number | `Chapter 24.5` |
| `%(volume)s` | Volume number | `3` |
| `%(title)s` | Chapter title | `A New Day` |
| `%(group)s` | Scanlation group(s) | `Some Group` |
| `%(lang)s` | Language code | `en` |
| `%(pages)s` | Page count | `22` |
| `%(date)s` | Publish date | `2024-05-17` |
| `%(id)s` | MangaDex chapter ID | `3f2a...` |

Missing values become empty strings. Characters that are illegal in file names are removed. To write a literal `%`, use `%%`.

The default template is `%(manga)s - %(chapter_label)s`.

> **Note:** In bulk mode every chapter needs a different name, so include at least one `%(...)s` field. The script warns you if you don't.

### Batch files

Put one link per line in a text file. Blank lines and lines starting with `#` or `;` are ignored.

```text
# urls.txt
https://mangadex.org/title/<id-1>
https://mangadex.org/title/<id-2>
```

```bash
python md-dlp.py -a urls.txt -c all
cat urls.txt | python md-dlp.py -a - --last 3      # read from stdin
```

### Download archive

Keep a record of downloaded chapters so later runs only fetch what is new, even if you move or rename the files:

```bash
python md-dlp.py -a urls.txt -c all --download-archive archive.txt
```

Add `--break-on-existing` to stop at the first chapter that is already downloaded, which is handy for scheduled "get the latest chapters" jobs.

### Config files

Store options you always use, one per line (`#` starts a comment). Command-line options override the config.

```text
# ~/.config/md-dlp/config
-P ~/Manga
-f cbz
-o "%(manga)s/%(manga)s - Ch %(chapter_pad)s"
--download-archive ~/Manga/archive.txt
--max-width 1400
```

Config files are read in this order:

1. `~/.config/md-dlp/config` (or `$XDG_CONFIG_HOME/md-dlp/config`)
2. `md-dlp.conf` next to the script

Use `--config-location FILE` to read a specific file instead, or `--ignore-config` to read none.

---

## Command-Line Reference

### Chapter selection

| Option | Description |
|--------|-------------|
| `-c`, `--chapters` | Chapters to download: `24`, `24-32`, `24-32,35,40.5-42`, or `all` |
| `-l`, `--lang` | Language code of the chapters (default `en`) |
| `--last N` | Only the newest `N` of the selected chapters |
| `--dateafter DATE` | Only chapters published on/after `DATE` (`YYYYMMDD`) |
| `--datebefore DATE` | Only chapters published on/before `DATE` (`YYYYMMDD`) |
| `--group NAMES` | Only chapters from scanlation groups whose name contains one of these (comma-separated) |
| `--prefer-group NAMES` | When several groups uploaded a chapter, prefer these groups |
| `--all-versions` | Keep every group's upload instead of the best one |
| `--reverse` | Process chapters in reverse order |
| `--max-downloads N` | Stop after downloading `N` chapters |
| `--download-archive FILE` | Record downloaded chapter IDs in `FILE` and skip ones already listed |
| `--break-on-existing` | Stop at the first chapter that already exists or is archived |

### Search by name

| Option | Description |
|--------|-------------|
| `-S`, `--search QUERY` | Search MangaDex by title and pick a result (repeatable). `mdsearch:QUERY` and `mdsearchN:QUERY` links work as well |
| `--search-limit N` | Number of results to show (default `10`, max `100`) |
| `--search-select N` | Don't ask, use result number `N` (e.g. `1` for the top match) |
| `--search-only` | Print the results and exit |
| `--search-any-lang` | Also list titles that have no chapters in `--lang` |

### Information (no download)

| Option | Description |
|--------|-------------|
| `-F`, `--list-chapters` | List available chapters and exit |
| `-s`, `--simulate` | Show what would be saved without downloading |
| `--print TEMPLATE` | Print `TEMPLATE` for each chapter and exit |
| `-j`, `--dump-json` | Print each chapter's metadata as JSON and exit |

### Output

| Option | Description |
|--------|-------------|
| `-o`, `--output TEMPLATE` | Output name template (see [Output templates](#output-templates)) |
| `-P`, `--paths DIR` | Folder to save into (default: next to the script) |
| `-f`, `--format` | `pdf` (default), `cbz`, `zip`, or `images` |
| `--max-width PX` | PDF only: shrink pages wider than `PX` pixels |
| `-x`, `--exclude` | Page numbers to skip, e.g. `3,10,20-25`. Matches files named `3.png`, `10.jpg`, ... and applies to every chapter |
| `--keep` | Keep the downloaded images in `./PNG/<name>` instead of deleting them |
| `--overwrite` | Redo chapters whose output already exists |
| `--embed-metadata` / `--no-embed-metadata` | Write metadata into PDF / CBZ (default: on) |
| `--write-info-json` | Save each chapter's metadata next to its file as `.info.json` |
| `--exec CMD` | Run `CMD` after each chapter. `{}` is replaced with the output path, otherwise the path is appended |

### Download

| Option | Description |
|--------|-------------|
| `--data-saver` | Download the compressed (smaller) images |
| `--proxy URL` | Use this HTTP/SOCKS proxy |
| `--dl-args ARGS` | Extra arguments passed straight to `mangadex-downloader` |
| `-R`, `--retries N` | Retries per chapter (default `3`) |
| `--retry-sleep SEC` | Seconds before a retry; grows with each attempt (default `5`) |
| `--sleep-interval SEC` | Seconds to wait between chapters (default `1`) |
| `--max-sleep-interval SEC` | With `--sleep-interval`, wait a random time between the two values |

### General

| Option | Description |
|--------|-------------|
| `-a`, `--batch-file FILE` | File with one link per line (`-` reads stdin) |
| `-q`, `--quiet` | Only print warnings and errors |
| `-v`, `--verbose` | Print debug info (API requests, commands) |
| `--config-location FILE` | Read options from `FILE` instead of the default config files |
| `--ignore-config` | Don't read any config file |

---

## Examples

**Find a series by name and grab the latest chapters**

```bash
python md-dlp.py -S "frieren" --search-select 1 --last 3
```

**Library-style collection of a whole series as CBZ, ready for Komga/Kavita**

```bash
python md-dlp.py "https://mangadex.org/title/<id>" -c all -f cbz \
  -P ~/Manga -o "%(manga)s/%(manga)s - Ch %(chapter_pad)s"
```

**Keep up with new chapters (run it daily with cron / Task Scheduler)**

```bash
python md-dlp.py -a urls.txt -c all -f cbz -P ~/Manga \
  --download-archive ~/Manga/archive.txt --break-on-existing -q
```

**Small PDFs for a phone or e-reader**

```bash
python md-dlp.py "https://mangadex.org/title/<id>" -c 1-20 \
  --data-saver --max-width 1200
```

**Prefer a specific scanlation group, fall back to the best version**

```bash
python md-dlp.py "https://mangadex.org/title/<id>" -c all --prefer-group "Group A,Group B"
```

**Only chapters from the last year**

```bash
python md-dlp.py "https://mangadex.org/title/<id>" --dateafter 20250101
```

**Copy each finished file somewhere else**

```bash
python md-dlp.py "https://mangadex.org/title/<id>" -c 1-10 \
  --exec "rclone copy {} remote:manga"
```

**Another language**

```bash
python md-dlp.py "https://mangadex.org/title/<id>" -c 1-10 --lang es
```

**Strip a credit page from every chapter**

```bash
python md-dlp.py "https://mangadex.org/title/<id>" -c 1-10 -x 1
```

---

## How It Works

1. **Search** *(optional)* – with `-S`, the title is searched through the MangaDex API, you pick a result, and it becomes a title link.
2. **Resolve** – the link is looked up through the public MangaDex API to get the series title, author and the chapter list in your language.
3. **Select** – chapters are filtered by number, date and group. If several groups uploaded the same chapter, one version is chosen.
4. **Download** – each chapter is fetched with `mangadex-downloader` as raw images into a temporary folder.
5. **Pack** – the images are sorted into natural page order, excluded pages are removed, and the result is written as a PDF / CBZ / ZIP / folder. Files are written to a `.part` file first and renamed when complete, so a crash never leaves a half-written output.
6. **Clean up** – the temporary images are deleted (unless you used `--keep`), the chapter ID is added to the archive, and optional follow-ups (`.info.json`, `--exec`) run.

---

## Troubleshooting

**`Pillow is required`**
Run `pip install pillow`.

**`mangadex-downloader failed` / `Could not run Python`**
Make sure it is installed in the same Python environment you run the script with: `pip install mangadex-downloader`. Run with `-v` to see the exact command being used. If one of the pass-through options is not accepted by your installed version, check `mangadex-dl --help` and use `--dl-args` instead.

**`No chapters matched in language 'en'`**
The chapters may not exist in that language. Use `-F --lang <code>` to see what is available, and try another language code.

**Some chapter numbers are reported as missing**
Those chapters are not on MangaDex in the selected language, or they are only hosted on an external site (these cannot be downloaded).

**A title link is rejected**
Add a selection such as `-c 1-10`, `-c all`, `--last 5`, or `-F`.

**Search shows no results**
Check the spelling, try a shorter query, or add `--search-any-lang` if the series has no chapters in your `--lang`.

**Search doesn't ask me anything**
Your terminal is not interactive (pipe, cron, some IDE consoles). Use `--search-select N`.

**Files from different chapters overwrite or skip each other**
Your `-o` template has no `%(...)s` field. Include e.g. `%(chapter_pad)s`.

**HTTP 429 / rate limits**
The script backs off automatically. You can also slow down with `--sleep-interval 3 --max-sleep-interval 6`.

**Shell quoting**
Always wrap links and templates in quotes. On Windows, use double quotes in `cmd` and PowerShell.

---

## Exit Codes

| Code | Meaning |
|------|---------|
| `0` | Everything succeeded (or was skipped) |
| `1` | At least one chapter or link failed |
| `130` | Interrupted with Ctrl+C |

---

## Disclaimer

This tool is intended for **personal use**. Please support the creators and scanlation groups by reading and buying their work through official channels where possible, and respect the [MangaDex Terms of Service](https://mangadex.org/about/terms) and the copyright laws of your country. The authors of this project are not affiliated with MangaDex and are not responsible for how the tool is used.

---

## License

Released under the [MIT License](LICENSE). *(Add a `LICENSE` file to your repository, or change this line to the license you prefer.)*

---

## Credits

This project was created by **[Claude](https://claude.ai)**, an AI assistant made by [Anthropic](https://www.anthropic.com), in collaboration with the repository owner, who defined the idea, requested the features and tested the results.

Claude wrote the script and this documentation, including the yt-dlp-inspired options, the output formats and the search-by-name feature.

---

## Acknowledgements

- [mangadex-downloader](https://github.com/mansuf/mangadex-downloader) does the actual image downloading
- [yt-dlp](https://github.com/yt-dlp/yt-dlp) inspired the command-line design
- [Pillow](https://python-pillow.org/) handles image processing and PDF creation
- [MangaDex](https://mangadex.org/) provides the API
