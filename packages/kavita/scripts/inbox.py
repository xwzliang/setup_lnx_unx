"""Manage root and per-library _inbox folders for Kavita book ingestion.

Supports two modes (via SETUP_MODE):
  - init: Create _inbox/ at BOOKS_DIR and inside every top-level library folder.
  - list: Inspect all _inbox/ folders, extract EPUB/PDF metadata, flag duplicates
          and broken EPUBs, and suggest clean Kavita paths (default).
"""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET
import zipfile

DEFAULT_BOOKS_DIR = "/mnt/omv/books"
SKIP_DIRS = {"_archive", "_inbox"}
BOOK_EXTS = {".epub", ".pdf", ".mobi", ".azw3", ".cbz", ".cbr", ".cb7", ".djvu", ".txt"}
SPAM_MARKERS = ("chenjin5", "sobooks", "z-lib", "anna's archive", "anna’s archive", "libgen")


def fs_safe(name):
    name = name.replace(":", " -").replace("/", "-").replace("\\", "-")
    name = re.sub(r'[*?"<>|]', "", name)
    name = re.sub(r"\s+", " ", name).strip()
    return name.rstrip(" .")


def norm_title(title):
    s = title.lower()
    s = re.sub(r"['’`\"“”]", "", s)
    s = re.sub(r"[:_—–\-,\.&/()\[\]]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def sha256_file(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def discover_library_dirs(books_dir):
    root = Path(books_dir)
    if not root.is_dir():
        raise ValueError(f"BOOKS_DIR does not exist or is not a directory: {root}")
    return [
        child
        for child in sorted(root.iterdir(), key=lambda p: p.name.lower())
        if child.is_dir() and not child.name.startswith(".") and child.name not in SKIP_DIRS
    ]


def init_inboxes(books_dir):
    root = Path(books_dir)
    created = []
    existed = []
    targets = [root / "_inbox"] + [lib / "_inbox" for lib in discover_library_dirs(root)]
    for target in targets:
        if target.is_dir():
            existed.append(str(target.relative_to(root)))
        else:
            target.mkdir(parents=True, exist_ok=True)
            created.append(str(target.relative_to(root)))
    return {"created": created, "existed": existed}


def extract_year_from_text(text):
    if not text:
        return ""
    # Strip author lifespan patterns like "1953-)" or "1905-1983", preserving ISO dates like "2013-01-18"
    cleaned = re.sub(r"(?<!\d)(1[89]\d{2}|20\d{2})\s*-(?:\s*(1[89]\d{2}|20\d{2})(?!\d)|(?![0-9]))", " ", text)
    cleaned = re.sub(r"\d{8,}", " ", cleaned)
    matches = re.findall(r"(?<!\d)(1[89]\d{2}|20\d{2})(?!\d)", cleaned)
    return matches[0] if matches else ""


def inspect_epub(path):
    issues = []
    try:
        with zipfile.ZipFile(path, "r") as z:
            container = ET.fromstring(z.read("META-INF/container.xml"))
            rootfile = container.find(".//{*}rootfile")
            opf_path = rootfile.attrib["full-path"]
            opf_bytes = z.read(opf_path)
            opf = ET.fromstring(opf_bytes)
            version = opf.attrib.get("version", "")
            if version == "1.0":
                issues.append('EPUB package version="1.0" (unsupported by Kavita; change to "2.0")')
            if version.startswith("3"):
                manifest = opf.find("{*}manifest")
                has_nav = manifest is not None and any(
                    "nav" in (item.attrib.get("properties") or "").split()
                    for item in manifest.findall("{*}item")
                )
                if not has_nav:
                    issues.append('EPUB 3.0 missing manifest item with properties="nav"')

            ns = {"dc": "http://purl.org/dc/elements/1.1/"}
            meta = opf.find("{*}metadata")
            titles = [el.text.strip() for el in meta.findall("dc:title", ns) if el.text and el.text.strip()]
            creators = [el.text.strip() for el in meta.findall("dc:creator", ns) if el.text and el.text.strip()]
            langs = [el.text.strip() for el in meta.findall("dc:language", ns) if el.text and el.text.strip()]
            date_els = meta.findall("dc:date", ns)
            year = ""
            # Prefer opf:event="publication", then first dc:date with a valid year
            pub_dates = [el.text.strip() for el in date_els if el.text and el.attrib.get("{http://www.idpf.org/2007/opf}event") == "publication"]
            for candidate in pub_dates + [el.text.strip() for el in date_els if el.text]:
                y = extract_year_from_text(candidate)
                if y:
                    year = y
                    break
            if not year:
                year = extract_year_from_text(path.stem)
            title = titles[0] if titles else ""
            if not title or title.lower() in ("test", "untitled") or title.isdigit():
                issues.append(f"Suspicious/missing EPUB title: {title!r}")
            if not creators or any(c.lower() in ("test", "unknown") for c in creators):
                issues.append(f"Suspicious/missing EPUB author: {creators!r}")
            joined = " ".join(titles + creators).lower()
            if any(m in joined for m in SPAM_MARKERS):
                issues.append("Metadata contains download-site spam marker")
            return {
                "ok": True,
                "title": title,
                "authors": creators,
                "year": year,
                "language": langs[0] if langs else "",
                "issues": issues,
            }
    except Exception as exc:
        return {"ok": False, "error": str(exc), "year": "", "issues": [f"EPUB read error: {exc}"]}


def inspect_pdf(path):
    issues = []
    try:
        res = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True, timeout=15)
        if res.returncode != 0:
            err = res.stderr.strip()[:200]
            return {"ok": False, "error": err, "year": "", "issues": [f"pdfinfo failed: {err}"]}
        info = {}
        for line in res.stdout.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                info[k.strip()] = v.strip()
        title = info.get("Title", "")
        authors = [info["Author"]] if info.get("Author") else []
        # Avoid PDF CreationDate (often scan/conversion date); extract year from filename only
        year = extract_year_from_text(path.stem)
        if title and any(b in title.lower() for b in ("scanned image", "science journals", "pii:", "untitled")):
            issues.append(f"Noisy PDF title metadata: {title!r}")
        return {
            "ok": True,
            "title": title,
            "authors": authors,
            "year": year,
            "pages": info.get("Pages", ""),
            "issues": issues,
        }
    except FileNotFoundError:
        return {"ok": True, "title": "", "authors": [], "year": extract_year_from_text(path.stem), "issues": ["pdfinfo not installed; skipped PDF metadata"]}
    except Exception as exc:
        return {"ok": False, "error": str(exc), "year": "", "issues": [f"PDF read error: {exc}"]}


def index_existing_books(books_dir):
    root = Path(books_dir)
    by_size = {}
    by_title = {}
    for lib_dir in discover_library_dirs(root):
        for dirpath, dirnames, filenames in os.walk(lib_dir):
            dirnames[:] = [d for d in dirnames if d != "_inbox" and not d.startswith(".")]
            for name in filenames:
                if name.startswith("._") or name == ".DS_Store":
                    continue
                p = Path(dirpath) / name
                if p.suffix.lower() not in BOOK_EXTS:
                    continue
                rel = str(p.relative_to(root))
                by_size.setdefault(p.stat().st_size, []).append((rel, p))
                stem_title = p.stem.split(" - ")[0]
                key = norm_title(stem_title)
                if key:
                    by_title.setdefault(key, []).append(rel)
    return by_size, by_title


def suggest_target(scope, path, meta):
    title = (meta.get("title") or "").strip()
    authors = meta.get("authors") or []
    year = (meta.get("year") or "").strip()
    if not title:
        raw = path.stem.split("--")[0].split("___")[0].strip()
        title = raw
    short_title = re.split(r"[:;]", title)[0].strip()
    short_title = fs_safe(short_title)
    author_str = fs_safe(", ".join(authors[:2])) if authors else ""
    base = f"{short_title} - {author_str}" if author_str else short_title
    if year and f"({year})" not in base:
        base = f"{base} ({year})"
    ext = path.suffix.lower()
    lib_prefix = scope if scope != "root" else "<Library>"
    return f"{lib_prefix}/{short_title}/{base}{ext}"


def list_inboxes(books_dir):
    root = Path(books_dir)
    inboxes = [("root", root / "_inbox")]
    for lib_dir in discover_library_dirs(root):
        inboxes.append((lib_dir.name, lib_dir / "_inbox"))

    by_size, by_title = index_existing_books(root)
    items = []
    junk = []
    other = []

    for scope, inbox_dir in inboxes:
        if not inbox_dir.is_dir():
            continue
        for dirpath, _, filenames in os.walk(inbox_dir):
            for name in sorted(filenames):
                p = Path(dirpath) / name
                rel = str(p.relative_to(root))
                if name.startswith("._") or name == ".DS_Store":
                    junk.append(rel)
                    continue
                ext = p.suffix.lower()
                if ext not in BOOK_EXTS:
                    other.append(rel)
                    continue
                size = p.stat().st_size
                meta = inspect_epub(p) if ext == ".epub" else (inspect_pdf(p) if ext == ".pdf" else {"ok": True, "title": "", "authors": [], "issues": []})
                exact_dups = []
                if size in by_size:
                    digest = sha256_file(p)
                    for existing_rel, existing_path in by_size[size]:
                        if sha256_file(existing_path) == digest:
                            exact_dups.append(existing_rel)
                suggested = suggest_target(scope, p, meta)
                title_key = norm_title(Path(suggested).parent.name)
                title_matches = [r for r in by_title.get(title_key, []) if r not in exact_dups]
                items.append({
                    "scope": scope,
                    "path": rel,
                    "ext": ext,
                    "size": size,
                    "title": meta.get("title", ""),
                    "authors": meta.get("authors", []),
                    "year": meta.get("year", ""),
                    "suggested": suggested,
                    "exact_duplicates": exact_dups,
                    "title_matches": title_matches,
                    "issues": meta.get("issues", []),
                })

    return {"books": items, "junk": junk, "other": other}


def format_report(report):
    books = report["books"]
    lines = [f"Inbox scan found {len(books)} book(s), {len(report['junk'])} macOS sidecar(s), {len(report['other'])} other file(s)."]
    for item in books:
        lines.append(f"\n[{item['scope']}] {item['path']} ({item['size']} bytes)")
        year_part = f" | Year: {item['year']}" if item.get("year") else ""
        lines.append(f"  Title: {item['title'] or '<missing>'} | Authors: {', '.join(item['authors']) or '<missing>'}{year_part}")
        lines.append(f"  Suggested: {item['suggested']}")
        if item["exact_duplicates"]:
            lines.append(f"  Exact duplicate of: {', '.join(item['exact_duplicates'])}")
        if item["title_matches"]:
            lines.append(f"  Possible same book: {', '.join(item['title_matches'])}")
        for issue in item["issues"]:
            lines.append(f"  Issue: {issue}")
    if report["junk"]:
        lines.append("\nmacOS sidecar files (clean with --recipe clean-junk):")
        lines.extend(f"  {p}" for p in report["junk"])
    if report["other"]:
        lines.append("\nUnsupported/other files:")
        lines.extend(f"  {p}" for p in report["other"])
    return "\n".join(lines)


def main():
    books_dir = os.getenv("SETUP_BOOKS_DIR", DEFAULT_BOOKS_DIR)
    mode = os.getenv("SETUP_MODE", "list").strip().lower()
    output_format = os.getenv("SETUP_FORMAT", "text").strip().lower()

    if mode == "init":
        result = init_inboxes(books_dir)
        if output_format == "json":
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(f"Created {len(result['created'])} inbox folder(s): {', '.join(result['created']) or 'none'}")
            print(f"Already existed ({len(result['existed'])}): {', '.join(result['existed']) or 'none'}")
    elif mode == "list":
        report = list_inboxes(books_dir)
        if output_format == "json":
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(format_report(report))
    else:
        raise ValueError(f"Unknown MODE: {mode!r} (expected 'init' or 'list')")


if __name__ == "__main__":
    main()
