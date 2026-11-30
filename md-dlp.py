#!/usr/bin/env python3
"""
md-dlp.py - Download MangaDex chapters with mangadex-downloader and pack
each chapter into its own PDF / CBZ / ZIP / image folder.
Inspired by yt-dlp's command line.

Requires (Python 3.9+):
    pip install pillow mangadex-downloader

Quick start:
    python md-dlp.py "https://mangadex.org/chapter/<id>"
    python md-dlp.py "https://mangadex.org/title/<id>" -c 24-32
    python md-dlp.py "https://mangadex.org/title/<id>" -c all -f cbz
    python md-dlp.py "https://mangadex.org/title/<id>" --last 5
    python md-dlp.py -a urls.txt --download-archive archive.txt

Search by name (no link needed):
    python md-dlp.py -S "one piece"                      # search, pick from the list
    python md-dlp.py -S "one piece" -c 1-5               # ...then download chapters 1-5
    python md-dlp.py -S "one piece" --search-select 1 -c 1-5   # auto-pick the top result
    python md-dlp.py "mdsearch5:one piece" --search-only # show 5 results and exit
    python md-dlp.py -S "berserk" --lang es              # only titles that have Spanish chapters

Inspect without downloading:
    python md-dlp.py "<title link>" -F                 # list chapters
    python md-dlp.py "<title link>" -c 1-5 -s          # simulate
    python md-dlp.py "<title link>" -c 1-5 --print "%(chapter)s: %(title)s"
    python md-dlp.py "<title link>" -c 1-5 -j          # JSON per chapter

Output template (-o) fields:
    %(manga)s  %(author)s  %(chapter)s  %(chapter_pad)s  %(chapter_label)s
    %(volume)s %(title)s   %(group)s    %(lang)s  %(pages)s
    %(date)s   %(year)s    %(id)s
    Use "/" for sub-folders, e.g.  -o "%(manga)s/Vol %(volume)s/Ch %(chapter_pad)s"
    Default: "%(manga)s - %(chapter_label)s"

Config files (one option per line, '#' for comments), read in this order
and overridden by the command line:
    ~/.config/md-dlp/config          (or $XDG_CONFIG_HOME/md-dlp/config)
    md-dlp.conf                      (next to this script)
    --config-location FILE           (replaces the two above)
    --ignore-config                  (read none)
"""

import argparse
import copy
import json
import math
import os
import random
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

try:
    from PIL import Image
except ImportError:
    sys.exit("Pillow is required. Install it with: pip install pillow")

BASE_DIR = Path(__file__).resolve().parent
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
OUTPUT_EXTS = {".pdf", ".cbz", ".zip"}
FORMAT_EXT = {"pdf": ".pdf", "cbz": ".cbz", "zip": ".zip", "images": ""}
API = "https://api.mangadex.org"
UUID = r"[0-9a-fA-F-]{36}"
NUM = r"\d+(?:\.\d+)?"
ALL_CHAPTERS = [(-math.inf, math.inf)]
DEFAULT_TEMPLATE = "%(manga)s - %(chapter_label)s"

RATINGS = ["safe", "suggestive", "erotica", "pornographic"]
SEARCH_RE = re.compile(r"^mdsearch(\d*):(.+)$", re.IGNORECASE | re.DOTALL)

LOG = {"quiet": False, "verbose": False}


# --------------------------------------------------------------------------
# Logging
# --------------------------------------------------------------------------

def info(*a):
    if not LOG["quiet"]:
        print(*a, flush=True)


def debug(*a):
    if LOG["verbose"]:
        print("[debug]", *a, flush=True)


def warn(*a):
    print("WARNING:", *a, file=sys.stderr, flush=True)


# --------------------------------------------------------------------------
# Argument parsing helpers
# --------------------------------------------------------------------------

def parse_exclude(text):
    """Turn '3,10,20-25' into {3, 10, 20, 21, 22, 23, 24, 25}."""
    result = set()
    for part in text.replace(" ", "").split(","):
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            if not (a.isdigit() and b.isdigit()):
                raise argparse.ArgumentTypeError(f"bad range: '{part}'")
            a, b = sorted((int(a), int(b)))
            result.update(range(a, b + 1))
        elif part.isdigit():
            result.add(int(part))
        else:
            raise argparse.ArgumentTypeError(
                f"bad entry: '{part}' (use numbers or ranges like 5 or 20-25)"
            )
    return result


def parse_chapters(text):
    """Turn '24-32,35,40.5-42' into [(24.0, 32.0), (35.0, 35.0), (40.5, 42.0)]. 'all' = everything."""
    if text.strip().lower() == "all":
        return list(ALL_CHAPTERS)
    ranges = []
    for part in text.replace(" ", "").split(","):
        if not part:
            continue
        m = re.fullmatch(rf"({NUM})(?:-({NUM}))?", part)
        if not m:
            raise argparse.ArgumentTypeError(
                f"bad chapter entry: '{part}' (use e.g. 24, 24-32, 24-32,35 or all)"
            )
        lo = float(m.group(1))
        hi = float(m.group(2)) if m.group(2) else lo
        ranges.append((min(lo, hi), max(lo, hi)))
    if not ranges:
        raise argparse.ArgumentTypeError("no chapters given")
    return ranges


def parse_date(text):
    """Accept YYYYMMDD or YYYY-MM-DD, return 'YYYYMMDD'."""
    t = text.replace("-", "")
    if not re.fullmatch(r"\d{8}", t):
        raise argparse.ArgumentTypeError("date must look like 20240131 or 2024-01-31")
    return t


def parse_names(text):
    return [n.strip().lower() for n in text.split(",") if n.strip()]


def in_ranges(chapter_str, ranges):
    """True if a chapter number string like '24' or '24.5' falls in any range."""
    try:
        n = float(chapter_str)
    except (TypeError, ValueError):
        return False
    return any(lo <= n <= hi for lo, hi in ranges)


def load_config_args(argv):
    """Read yt-dlp-style config files and return their options as a token list."""
    if "--ignore-config" in argv:
        return []

    explicit = []
    for i, a in enumerate(argv):
        if a == "--config-location" and i + 1 < len(argv):
            explicit.append(Path(argv[i + 1]).expanduser())
        elif a.startswith("--config-location="):
            explicit.append(Path(a.split("=", 1)[1]).expanduser())

    if explicit:
        paths = explicit
    else:
        xdg = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        paths = [xdg / "md-dlp" / "config", BASE_DIR / "md-dlp.conf"]

    tokens = []
    for p in paths:
        if not p.is_file():
            if explicit:
                warn(f"Config file not found: {p}")
            continue
        try:
            for line in p.read_text(encoding="utf-8-sig").splitlines():
                tokens += shlex.split(line, comments=True, posix=(os.name != "nt"))
            debug(f"Loaded config: {p}")
        except (OSError, ValueError) as e:
            warn(f"Could not read config {p}: {e}")
    return tokens


def read_batch_file(path):
    """Read URLs from a file (or stdin for '-'); blank lines and # ; comments are ignored."""
    urls = []
    stream = sys.stdin if path == "-" else open(path, encoding="utf-8-sig")
    try:
        for line in stream:
            line = line.strip()
            if line and line[0] not in "#;":
                urls.append(line)
    finally:
        if stream is not sys.stdin:
            stream.close()
    return urls


# --------------------------------------------------------------------------
# Generic helpers
# --------------------------------------------------------------------------

def natural_key(path):
    """Sort 2.png before 10.png, and 00.png, 01.png... in order."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", path.name)]


def safe_filename(name):
    """Remove characters that aren't allowed in file names."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name)
    return re.sub(r"\s+", " ", name).strip(" .")


class Archive:
    """Remembers downloaded chapter IDs (like yt-dlp's --download-archive)."""

    def __init__(self, path):
        self.path = Path(path).expanduser() if path else None
        self.ids = set()
        if self.path and self.path.is_file():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                parts = line.split()
                if len(parts) == 2 and parts[0] == "mangadex":
                    self.ids.add(parts[1])

    def __contains__(self, chapter_id):
        return chapter_id in self.ids

    def add(self, chapter_id):
        if not self.path or chapter_id in self.ids:
            return
        self.ids.add(chapter_id)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(f"mangadex {chapter_id}\n")


# --------------------------------------------------------------------------
# MangaDex API
# --------------------------------------------------------------------------

def api_get(path, params=None, retries=3):
    url = API + path
    if params:
        url += "?" + urllib.parse.urlencode(params, doseq=True)
    req = urllib.request.Request(url, headers={"User-Agent": "download.py"})
    debug("GET", url)
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                try:
                    wait = min(float(e.headers.get("Retry-After")), 60)
                except (TypeError, ValueError):
                    wait = 2 * (attempt + 1)
                debug(f"HTTP {e.code}, retrying in {wait:.0f}s")
                time.sleep(wait)
                continue
            raise
        except urllib.error.URLError:
            if attempt < retries:
                time.sleep(2 * (attempt + 1))
                continue
            raise


def pick_title(titles):
    return titles.get("en") or next(iter(titles.values()), None)


def get_chapter(chapter_id):
    return api_get(f"/chapter/{chapter_id}", {"includes[]": ["scanlation_group"]})["data"]


def manga_id_of(chapter):
    for rel in chapter.get("relationships", []):
        if rel.get("type") == "manga":
            return rel["id"]
    return None


def get_manga_id(url):
    """Get the manga ID from a title link or from any chapter link."""
    m = re.search(rf"/(?:title|manga)/({UUID})", url)
    if m:
        return m.group(1)
    m = re.search(rf"/chapter/({UUID})", url)
    if m:
        return manga_id_of(get_chapter(m.group(1)))
    return None


def get_manga_info(manga_id):
    data = api_get(f"/manga/{manga_id}", {"includes[]": ["author"]})["data"]
    attrs = data["attributes"]
    authors = [r["attributes"]["name"] for r in data.get("relationships", [])
               if r.get("type") == "author" and r.get("attributes")]
    return {"id": manga_id, "title": pick_title(attrs.get("title", {})),
            "authors": authors, "year": attrs.get("year")}


def list_feed(manga_id, lang):
    """Return every chapter entry of a manga in the given language."""
    chapters, offset, limit = [], 0, 500
    while True:
        res = api_get(f"/manga/{manga_id}/feed", {
            "translatedLanguage[]": [lang],
            "order[chapter]": "asc",
            "contentRating[]": RATINGS,
            "includes[]": ["scanlation_group"],
            "limit": limit,
            "offset": offset,
        })
        chapters.extend(res.get("data", []))
        offset += limit
        if offset >= res.get("total", 0):
            return chapters


def group_name(ch):
    names = []
    for rel in ch.get("relationships", []):
        if rel.get("type") == "scanlation_group":
            n = (rel.get("attributes") or {}).get("name")
            if n:
                names.append(n)
    return ", ".join(names)


def group_matches(ch, names):
    g = group_name(ch).lower()
    return any(n in g for n in names)


def date_ok(attrs, after, before):
    d = (attrs.get("publishAt") or "")[:10].replace("-", "")
    if not d:
        return True
    return (not after or d >= after) and (not before or d <= before)


def pick_best(versions, prefer):
    """Among several uploads of one chapter: preferred group, then most pages, then newest."""
    pool = versions
    if prefer:
        pool = [v for v in versions if group_matches(v, prefer)] or versions
    return max(pool, key=lambda v: (v["attributes"].get("pages") or 0,
                                    v["attributes"].get("publishAt") or ""))


def select_chapters(feed, ranges, args):
    """
    Keep chapters inside the requested ranges / dates / groups. If several
    groups uploaded the same chapter number, keep one version (see pick_best)
    unless --all-versions is set. Skips chapters hosted only on external sites.
    """
    by_number = {}
    for ch in feed:
        attrs = ch["attributes"]
        num = attrs.get("chapter")
        if not num or attrs.get("externalUrl") or not in_ranges(num, ranges):
            continue
        if not date_ok(attrs, args.dateafter, args.datebefore):
            continue
        if args.group and not group_matches(ch, args.group):
            continue
        by_number.setdefault(float(num), []).append(ch)

    result = []
    for key in sorted(by_number):
        versions = by_number[key]
        if args.all_versions:
            result.extend(versions)
        else:
            result.append(pick_best(versions, args.prefer_group))
    return result, set(by_number)


def report_missing(found_numbers, ranges):
    missing = []
    for lo, hi in ranges:
        if math.isinf(lo) or math.isinf(hi):
            continue
        for n in range(math.ceil(lo), math.floor(hi) + 1):
            if float(n) not in found_numbers:
                missing.append(n)
    if missing:
        info("Not found on MangaDex (in this language): "
             + ", ".join(str(n) for n in sorted(set(missing))))


# --------------------------------------------------------------------------
# Metadata fields and output templates
# --------------------------------------------------------------------------

class _Fields(dict):
    def __missing__(self, key):
        return ""


def make_fields(manga, ch):
    a = ch["attributes"]
    num = a.get("chapter") or ""
    head, _, tail = num.partition(".")
    pad = (head.zfill(3) + ("." + tail if tail else "")) if head.isdigit() else num
    if num:
        label = f"Chapter {num}"
    else:
        label = a.get("title") or ("Oneshot" if a else "combined")
    return {
        "manga": manga.get("title") or "",
        "author": ", ".join(manga.get("authors") or []),
        "year": manga.get("year") or "",
        "chapter": num,
        "chapter_pad": pad,
        "chapter_label": label,
        "volume": a.get("volume") or "",
        "title": a.get("title") or "",
        "group": group_name(ch),
        "lang": a.get("translatedLanguage") or "",
        "pages": a.get("pages") or 0,
        "date": (a.get("publishAt") or "")[:10],
        "id": ch["id"],
        "url": f"https://mangadex.org/chapter/{ch['id']}",
    }


def render(template, fields):
    try:
        return template % _Fields(fields)
    except (ValueError, TypeError, KeyError) as e:
        sys.exit(f"Bad template '{template}': {e} (write a literal % as %%)")


def output_path(args, fields):
    """Work out the final path (and a folder-safe stem) for a chapter."""
    template = args.output or (DEFAULT_TEMPLATE if fields["manga"] else "%(chapter_label)s")
    name = render(template, fields)
    parts = [p for p in (safe_filename(x) for x in re.split(r"[\\/]", name)) if p]
    if not parts:
        parts = [safe_filename(fields["id"])]

    last = parts[-1]
    if Path(last).suffix.lower() in OUTPUT_EXTS:      # old style: -o name.pdf
        last = last[: -len(Path(last).suffix)]
    if args.all_versions and fields["group"] and "%(group)" not in template:
        last += f" [{safe_filename(fields['group'])}]"
    parts[-1] = last

    out_dir = Path(args.paths).expanduser() if args.paths else BASE_DIR
    path = out_dir.joinpath(*parts[:-1], last + FORMAT_EXT[args.format])
    return path, last


# --------------------------------------------------------------------------
# Download + packaging
# --------------------------------------------------------------------------

def download_chapter(url, dest, args):
    """Run mangadex-downloader, saving the chapter's pages as raw images in dest."""
    cmd = [
        sys.executable, "-m", "mangadex_downloader",
        url,
        "--save-as", "raw",
        "--folder", str(dest),
    ]
    if args.data_saver:
        cmd.append("--use-compressed-image")
    if args.proxy:
        cmd += ["--proxy", args.proxy]
    if args.dl_args:
        cmd += shlex.split(args.dl_args)

    debug("Running:", " ".join(f'"{c}"' if " " in c else c for c in cmd))
    kwargs = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL} if LOG["quiet"] else {}
    try:
        subprocess.run(cmd, check=True, **kwargs)
    except FileNotFoundError:
        raise RuntimeError("Could not run Python. Is mangadex-downloader installed? "
                           "pip install mangadex-downloader")
    except subprocess.CalledProcessError as e:
        raise RuntimeError(f"mangadex-downloader failed (exit code {e.returncode}). "
                           "Check the link and that mangadex-downloader is installed "
                           "(pip install mangadex-downloader).")


def collect_images(folder, exclude):
    """Find all images under folder (mangadex-dl nests them in subfolders)."""
    files, skipped = [], []
    candidates = [p for p in folder.rglob("*")
                  if p.is_file() and p.suffix.lower() in IMAGE_EXTS]
    for path in sorted(candidates, key=lambda p: (str(p.parent).lower(), natural_key(p))):
        if path.stem.isdigit() and int(path.stem) in exclude:
            skipped.append(path.name)
            continue
        files.append(path)
    return files, skipped


def load_page(path, max_width=None):
    """Open an image and flatten it to RGB (transparent areas become white)."""
    img = Image.open(path)
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        img = img.convert("RGBA")
        background = Image.new("RGB", img.size, (255, 255, 255))
        background.paste(img, mask=img.getchannel("A"))
        img = background
    else:
        img = img.convert("RGB")
    if max_width and img.width > max_width:
        height = round(img.height * max_width / img.width)
        img = img.resize((max_width, height), getattr(Image, "Resampling", Image).LANCZOS)
    return img


def comicinfo_xml(fields, page_count):
    rows = [
        ("Series", fields["manga"]), ("Number", fields["chapter"]),
        ("Volume", fields["volume"]), ("Title", fields["title"]),
        ("Writer", fields["author"]), ("LanguageISO", fields["lang"]),
        ("Year", fields["year"]), ("PageCount", page_count),
        ("ScanInformation", fields["group"]), ("Web", fields["url"]),
        ("Manga", "Yes"),
    ]
    body = "".join(f"  <{k}>{xml_escape(str(v))}</{k}>\n" for k, v in rows if v not in ("", None))
    return f'<?xml version="1.0" encoding="utf-8"?>\n<ComicInfo>\n{body}</ComicInfo>\n'


def write_pdf(files, target, fields, args):
    pages = [load_page(p, args.max_width) for p in files]
    meta = {}
    if args.embed_metadata:
        title = (f"{fields['manga']} - {fields['chapter_label']}"
                 if fields["manga"] else fields["chapter_label"])
        meta = {"title": title, "author": fields["author"],
                "subject": fields["group"], "creator": "download.py"}
    pages[0].save(target, "PDF", save_all=True, append_images=pages[1:],
                  resolution=100.0, **meta)


def write_zip(files, target, fields, args):
    with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED) as z:
        for i, p in enumerate(files, 1):
            z.write(p, f"{i:03d}{p.suffix.lower()}")
        if args.format == "cbz" and args.embed_metadata:
            z.writestr("ComicInfo.xml", comicinfo_xml(fields, len(files)))


def package(files, output, fields, args):
    """Write the images out in the chosen format. Raises RuntimeError on failure."""
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_name(output.name + ".part")
    try:
        if args.format == "images":
            output.mkdir(parents=True, exist_ok=True)
            for i, p in enumerate(files, 1):
                shutil.copy2(p, output / f"{i:03d}{p.suffix.lower()}")
        elif args.format == "pdf":
            write_pdf(files, tmp, fields, args)
            os.replace(tmp, output)
        else:
            write_zip(files, tmp, fields, args)
            os.replace(tmp, output)
    except Exception as e:
        raise RuntimeError(f"Could not write {output}: {e}")
    finally:
        if tmp.exists():
            tmp.unlink()


def build_output(url, output, stem, fields, args):
    """Download one chapter and pack it. Raises RuntimeError on failure."""
    if args.keep:
        work_dir = BASE_DIR / "PNG" / stem
        work_dir.mkdir(parents=True, exist_ok=True)
    else:
        work_dir = Path(tempfile.mkdtemp(prefix="mangadex_"))

    try:
        download_chapter(url, work_dir, args)

        files, skipped = collect_images(work_dir, args.exclude)
        if not files:
            raise RuntimeError(f"No images were downloaded into '{work_dir}'")

        info(f"Packing {len(files)} image(s) into {output} ...")
        if skipped:
            info("Excluded:", ", ".join(skipped))
        package(files, output, fields, args)
        info(f"Done: {output}")
    finally:
        if not args.keep:
            shutil.rmtree(work_dir, ignore_errors=True)


# --------------------------------------------------------------------------
# Search by name
# --------------------------------------------------------------------------

def search_manga(query, limit, lang):
    """Search MangaDex by title. Only titles with chapters in `lang` unless lang is None."""
    params = {
        "title": query,
        "limit": max(1, min(limit, 100)),
        "order[relevance]": "desc",
        "contentRating[]": RATINGS,
        "includes[]": ["author"],
    }
    if lang:
        params["availableTranslatedLanguage[]"] = [lang]
    return api_get("/manga", params).get("data", [])


def describe_result(manga, query):
    """Turn an API manga entry into display fields."""
    a = manga["attributes"]
    title = pick_title(a.get("title", {})) or "(untitled)"
    alt, q = "", query.lower()
    if q not in title.lower():          # matched through an alternative title?
        for t in a.get("altTitles", []):
            alt = next((v for v in t.values() if q in v.lower()), "")
            if alt:
                break
    authors = [r["attributes"]["name"] for r in manga.get("relationships", [])
               if r.get("type") == "author" and r.get("attributes")]
    langs = sorted(a.get("availableTranslatedLanguages") or [])
    return {
        "id": manga["id"], "title": title, "alt": alt, "year": a.get("year") or "",
        "status": a.get("status") or "", "rating": a.get("contentRating") or "",
        "authors": ", ".join(dict.fromkeys(authors)), "langs": langs,
    }


def print_results(results, query):
    print(f"\nResults for \"{query}\":\n")
    width = len(str(len(results)))
    for i, m in enumerate(results, 1):
        d = describe_result(m, query)
        head = f"{i:>{width}}. {d['title']}"
        if d["year"]:
            head += f" ({d['year']})"
        if d["status"]:
            head += f" [{d['status']}]"
        print(head)
        bits = []
        if d["alt"]:
            bits.append(f"also known as: {d['alt']}")
        if d["authors"]:
            bits.append(f"by {d['authors']}")
        if d["rating"]:
            bits.append(d["rating"])
        if d["langs"]:
            shown = ", ".join(d["langs"][:8]) + (" ..." if len(d["langs"]) > 8 else "")
            bits.append(f"languages: {shown}")
        bits.append(d["id"])
        print(" " * (width + 2) + " | ".join(bits))
    print()


def pick_result(results, args):
    """Choose one result: --search-select N, or ask the user. Returns an entry or None."""
    if args.search_select:
        if 1 <= args.search_select <= len(results):
            return results[args.search_select - 1]
        warn(f"--search-select {args.search_select} is out of range (1-{len(results)}).")
        return None
    if args.search_only or not sys.stdin.isatty():
        if not args.search_only:
            info("Not an interactive terminal: use --search-select N to pick a result.")
        return None
    while True:
        try:
            ans = input(f"Select a title [1-{len(results)}, q to quit]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return None
        if ans in ("", "q", "quit", "exit"):
            return None
        if ans.isdigit() and 1 <= int(ans) <= len(results):
            return results[int(ans) - 1]
        print("Please enter one of the numbers above, or q.")


def search_to_url(query, limit, args):
    """Run a search and return the chosen title's link (or None)."""
    lang = None if args.search_any_lang else args.lang
    try:
        results = search_manga(query, limit, lang)
    except Exception as e:
        raise RuntimeError(f"Search failed ({e}).")
    if not results:
        extra = f" in language '{lang}' (try --search-any-lang)" if lang else ""
        raise RuntimeError(f"No results for \"{query}\"{extra}.")
    print_results(results, query)
    chosen = pick_result(results, args)
    if not chosen:
        return None
    d = describe_result(chosen, query)
    info(f"Selected: {d['title']}\n")
    return f"https://mangadex.org/title/{d['id']}"


def has_selection(args):
    return bool(args.chapters or args.last or args.dateafter
                or args.datebefore or args.list_chapters)


def prompt_selection(args):
    """Ask which chapters to fetch after a search. Returns an args copy, or None to cancel."""
    print("Which chapters? Examples: 1-10 | 5,7,12 | all | last 3 "
          "| Enter = just list the chapters")
    while True:
        try:
            ans = input("> ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return None
        run = copy.copy(args)
        if not ans or ans in ("l", "list"):
            run.list_chapters = True
            return run
        m = re.fullmatch(r"last\s*(\d+)", ans)
        if m and int(m.group(1)) > 0:
            run.last = int(m.group(1))
            return run
        try:
            run.chapters = parse_chapters(ans)
            return run
        except argparse.ArgumentTypeError as e:
            print(f"  {e}")


# --------------------------------------------------------------------------
# Resolving links into chapters
# --------------------------------------------------------------------------

def resolve_items(url, args):
    """Turn a link into a list of (manga_info, chapter_data). Raises RuntimeError on problems."""
    is_title = re.search(rf"/(?:title|manga)/{UUID}", url) is not None
    selected = has_selection(args)

    if is_title and not selected:
        raise RuntimeError("A title link needs a selection: -c 24-32, -c all, --last N or -F.")

    if not (is_title or selected):
        m = re.search(rf"/chapter/({UUID})", url)
        if not m:
            raise RuntimeError("Not a MangaDex chapter or title link.")
        cid = m.group(1)
        try:
            ch = get_chapter(cid)
            mid = manga_id_of(ch)
            manga = get_manga_info(mid) if mid else {}
        except Exception as e:
            warn(f"Could not fetch chapter details from MangaDex ({e}).")
            ch = {"id": cid, "attributes": {}, "relationships": []}
            manga = {}
        return [(manga, ch)]

    try:
        manga_id = get_manga_id(url)
    except Exception as e:
        raise RuntimeError(f"Could not look up the manga from that link ({e}).")
    if not manga_id:
        raise RuntimeError("Give a MangaDex title link or a chapter link.")
    try:
        manga = get_manga_info(manga_id)
        feed = list_feed(manga_id, args.lang)
    except Exception as e:
        raise RuntimeError(f"Could not fetch the chapter list from MangaDex ({e}).")

    chapters, found = select_chapters(feed, args.chapters or ALL_CHAPTERS, args)
    if args.chapters:
        report_missing(found, args.chapters)
    if args.last:
        chapters = chapters[-args.last:]
    info(f"{manga.get('title')}: {len(chapters)} chapter(s) selected.")
    return [(manga, c) for c in chapters]


def print_chapter_table(items):
    if not items:
        return
    print(f"\n{items[0][0].get('title') or '?'}")
    print(f"{'CH':>7} {'VOL':>4} {'PAGES':>5} {'LANG':<6} {'DATE':<10} {'GROUP':<24} TITLE")
    for manga, ch in items:
        f = make_fields(manga, ch)
        print(f"{f['chapter']:>7} {str(f['volume']):>4} {f['pages']:>5} {f['lang']:<6} "
              f"{f['date']:<10} {f['group'][:24]:<24} {f['title']}   [{f['id']}]")


# --------------------------------------------------------------------------
# Processing
# --------------------------------------------------------------------------

def run_exec(command, output):
    quoted = shlex.quote(str(output))
    command = command.replace("{}", quoted) if "{}" in command else f"{command} {quoted}"
    debug("exec:", command)
    if subprocess.run(command, shell=True).returncode != 0:
        warn(f"--exec command failed: {command}")


def process_items(items, args, archive, totals):
    """Download every item. Returns True if the whole run should stop."""
    total = len(items)
    for i, (manga, ch) in enumerate(items, 1):
        fields = make_fields(manga, ch)
        tag = f"{fields['manga']} {fields['chapter_label']}".strip()

        if args.print_template:
            print(render(args.print_template, fields))
            continue
        if args.dump_json:
            print(json.dumps(fields, ensure_ascii=False))
            continue

        info(f"=== [{i}/{total}] {tag} ===")
        output, stem = output_path(args, fields)

        if fields["id"] in archive:
            info("Already in download archive, skipping.\n")
            totals["skipped"].append(tag)
            if args.break_on_existing:
                return True
            continue
        if output.exists() and not args.overwrite:
            info(f"Already exists, skipping: {output.name}\n")
            totals["skipped"].append(tag)
            if args.break_on_existing:
                return True
            continue
        if args.simulate:
            info(f"[simulate] would save: {output}\n")
            continue

        ok, error = False, ""
        for attempt in range(args.retries + 1):
            try:
                build_output(fields["url"], output, stem, fields, args)
                ok = True
                break
            except RuntimeError as e:
                error = str(e)
                if attempt < args.retries:
                    wait = args.retry_sleep * (attempt + 1)
                    warn(f"{error}\nRetrying in {wait:g}s ({attempt + 1}/{args.retries}) ...")
                    time.sleep(wait)

        if ok:
            totals["done"].append(tag)
            archive.add(fields["id"])
            if args.write_info_json:
                Path(str(output) + ".info.json").write_text(
                    json.dumps(fields, ensure_ascii=False, indent=2), encoding="utf-8")
            if args.exec:
                run_exec(args.exec, output)
        else:
            info(f"FAILED: {error}")
            totals["failed"].append(tag)
        info("")

        if args.max_downloads and len(totals["done"]) >= args.max_downloads:
            info(f"Reached --max-downloads ({args.max_downloads}), stopping.")
            return True
        if i < total:  # be gentle with the MangaDex servers
            hi = max(args.max_sleep_interval or args.sleep_interval, args.sleep_interval)
            time.sleep(random.uniform(args.sleep_interval, hi))
    return False


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def build_parser():
    p = argparse.ArgumentParser(
        description="Download MangaDex chapter(s) and pack each into a PDF/CBZ/ZIP.",
        epilog=(__doc__ or "").split("Quick start:", 1)[-1],
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("urls", nargs="*", metavar="URL",
                   help="MangaDex chapter link, or (with -c/--last/-F) a title or chapter link")

    sel = p.add_argument_group("Chapter selection")
    sel.add_argument("-c", "--chapters", type=parse_chapters, default=None,
                     help='chapters to download, e.g. "24-32", "24-32,35,40.5" or "all"')
    sel.add_argument("-l", "--lang", default="en",
                     help="language code of the chapters (default: en)")
    sel.add_argument("--last", type=int, metavar="N",
                     help="only the last N of the selected chapters (newest)")
    sel.add_argument("--dateafter", type=parse_date, metavar="DATE",
                     help="only chapters published on/after DATE (YYYYMMDD)")
    sel.add_argument("--datebefore", type=parse_date, metavar="DATE",
                     help="only chapters published on/before DATE (YYYYMMDD)")
    sel.add_argument("--group", type=parse_names, metavar="NAMES",
                     help="only chapters by scanlation groups whose name contains one of "
                          "these (comma-separated)")
    sel.add_argument("--prefer-group", type=parse_names, metavar="NAMES",
                     help="when several groups uploaded a chapter, prefer these groups")
    sel.add_argument("--all-versions", action="store_true",
                     help="keep every group's upload of a chapter instead of the best one")
    sel.add_argument("--reverse", action="store_true", help="process chapters in reverse order")
    sel.add_argument("--max-downloads", type=int, metavar="N",
                     help="stop after downloading N chapters")
    sel.add_argument("--download-archive", metavar="FILE",
                     help="record downloaded chapter IDs in FILE and skip ones already listed")
    sel.add_argument("--break-on-existing", action="store_true",
                     help="stop at the first chapter that already exists / is archived")

    srch = p.add_argument_group("Search by name")
    srch.add_argument("-S", "--search", action="append", default=[], metavar="QUERY",
                      help="search MangaDex by title and pick a result (repeatable). "
                           "Links can also be written as \"mdsearch:QUERY\" or "
                           "\"mdsearch5:QUERY\" (show 5 results)")
    srch.add_argument("--search-limit", type=int, default=10, metavar="N",
                      help="number of results to show (default: 10, max: 100)")
    srch.add_argument("--search-select", type=int, metavar="N",
                      help="don't ask: use result number N (e.g. 1 for the top match)")
    srch.add_argument("--search-only", action="store_true",
                      help="just print the results and exit")
    srch.add_argument("--search-any-lang", action="store_true",
                      help="also show titles that have no chapters in --lang")

    inf = p.add_argument_group("Information (no download)")
    inf.add_argument("-F", "--list-chapters", action="store_true",
                     help="list the available chapters and exit")
    inf.add_argument("-s", "--simulate", action="store_true",
                     help="don't download anything, just show what would be saved")
    inf.add_argument("--print", dest="print_template", metavar="TEMPLATE",
                     help="print TEMPLATE for each chapter and exit, "
                          "e.g. --print \"%%(chapter)s: %%(title)s\"")
    inf.add_argument("-j", "--dump-json", action="store_true",
                     help="print each chapter's metadata as JSON and exit")

    out = p.add_argument_group("Output")
    out.add_argument("-o", "--output", metavar="TEMPLATE",
                     help="output name template, e.g. \"%%(manga)s/Ch %%(chapter_pad)s\" "
                          "(extension is added automatically). "
                          "Default: \"%%(manga)s - %%(chapter_label)s\"")
    out.add_argument("-P", "--paths", metavar="DIR",
                     help="folder to save into (default: next to this script)")
    out.add_argument("-f", "--format", choices=sorted(FORMAT_EXT), default="pdf",
                     help="pdf (default), cbz (comic book archive), zip, or images (folder)")
    out.add_argument("--max-width", type=int, metavar="PX",
                     help="PDF only: shrink pages wider than PX pixels (smaller files)")
    out.add_argument("-x", "--exclude", type=parse_exclude, default=set(),
                     help='page numbers to skip, e.g. "3,10,20-25" '
                          "(matches files named 3.png, 10.jpg, ...; applied to every chapter)")
    out.add_argument("--keep", action="store_true",
                     help="keep the downloaded images in ./PNG/<name> instead of deleting them")
    out.add_argument("--overwrite", action="store_true",
                     help="redo chapters whose output already exists")
    out.add_argument("--embed-metadata", action=argparse.BooleanOptionalAction, default=True,
                     help="write title/author into PDFs and ComicInfo.xml into CBZ (default: on)")
    out.add_argument("--write-info-json", action="store_true",
                     help="save each chapter's metadata next to its file as .info.json")
    out.add_argument("--exec", metavar="CMD",
                     help='run CMD after each chapter; {} is the output path, '
                          'e.g. --exec "rclone copy {} remote:manga"')

    dl = p.add_argument_group("Download")
    dl.add_argument("--data-saver", action="store_true",
                    help="download the compressed (smaller) images")
    dl.add_argument("--proxy", metavar="URL", help="use this HTTP/SOCKS proxy")
    dl.add_argument("--dl-args", metavar="ARGS",
                    help="extra arguments passed straight to mangadex-downloader")
    dl.add_argument("-R", "--retries", type=int, default=3, metavar="N",
                    help="retries per chapter (default: 3)")
    dl.add_argument("--retry-sleep", type=float, default=5, metavar="SEC",
                    help="seconds to wait before a retry, grows each time (default: 5)")
    dl.add_argument("--sleep-interval", type=float, default=1, metavar="SEC",
                    help="seconds to wait between chapters (default: 1)")
    dl.add_argument("--max-sleep-interval", type=float, metavar="SEC",
                    help="with --sleep-interval: wait a random time between the two")

    gen = p.add_argument_group("General")
    gen.add_argument("-a", "--batch-file", metavar="FILE",
                     help="file with one link per line ('-' reads stdin)")
    gen.add_argument("-q", "--quiet", action="store_true", help="only print warnings and errors")
    gen.add_argument("-v", "--verbose", action="store_true",
                     help="print debug info (API requests, commands)")
    gen.add_argument("--config-location", metavar="FILE",
                     help="read options from FILE instead of the default config files")
    gen.add_argument("--ignore-config", action="store_true", help="don't read any config file")
    return p


def main():
    cli = sys.argv[1:]
    args = build_parser().parse_args(load_config_args(cli) + cli)
    LOG["quiet"], LOG["verbose"] = args.quiet, args.verbose

    if args.proxy:
        handler = urllib.request.ProxyHandler({"http": args.proxy, "https": args.proxy})
        urllib.request.install_opener(urllib.request.build_opener(handler))

    urls = [f"mdsearch:{q}" for q in args.search] + list(args.urls)
    if args.batch_file:
        try:
            urls += read_batch_file(args.batch_file)
        except OSError as e:
            sys.exit(f"Could not read batch file: {e}")
    if not urls:
        sys.exit("Nothing to do. Pass a MangaDex link, -S \"name\" to search, or -a FILE. (See --help)")

    if args.output and "%" not in args.output and (
            len(urls) > 1 or args.chapters or args.last):
        warn("-o has no %(...)s fields, so several chapters would share one name. "
             "Use e.g. -o \"%(manga)s - %(chapter_label)s\".")

    archive = Archive(args.download_archive)
    totals = {"done": [], "skipped": [], "failed": []}
    quiet_summary = args.print_template or args.dump_json
    did_process = False
    interrupted = False

    try:
        for n, url in enumerate(urls, 1):
            if len(urls) > 1:
                info(f"##### [{n}/{len(urls)}] {url}")
            run = args
            m = SEARCH_RE.match(url)
            if m:
                query = m.group(2).strip()
                limit = int(m.group(1)) if m.group(1) else args.search_limit
                try:
                    url = search_to_url(query, limit, args)
                except RuntimeError as e:
                    warn(str(e))
                    totals["failed"].append(f"search:{query}")
                    continue
                if not url or args.search_only:
                    continue
                if not has_selection(args):
                    if not sys.stdin.isatty():
                        warn("Add -c, --last or -F to say which chapters you want.")
                        totals["failed"].append(f"search:{query}")
                        continue
                    run = prompt_selection(args)
                    if run is None:
                        continue
            try:
                items = resolve_items(url, run)
            except RuntimeError as e:
                warn(f"{url}: {e}")
                totals["failed"].append(url)
                continue
            if not items:
                warn(f"{url}: no chapters matched in language '{run.lang}'.")
                totals["failed"].append(url)
                continue
            if run.reverse:
                items.reverse()
            if run.list_chapters:
                print_chapter_table(items)
                continue
            did_process = True
            if process_items(items, run, archive, totals):
                break
    except KeyboardInterrupt:
        info("\nInterrupted.")
        interrupted = True

    if did_process and not quiet_summary:
        info("---- Summary ----")
        info(f"Downloaded: {len(totals['done'])}   Skipped: {len(totals['skipped'])}   "
             f"Failed: {len(totals['failed'])}")
        if totals["failed"]:
            info("Failed:", ", ".join(totals["failed"]))
    sys.exit(130 if interrupted else 1 if totals["failed"] else 0)


if __name__ == "__main__":
    main()
