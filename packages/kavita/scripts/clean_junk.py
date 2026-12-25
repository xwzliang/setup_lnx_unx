"""Remove macOS AppleDouble (._*) and .DS_Store files from a books directory."""

import os
from pathlib import Path


def clean_junk(books_dir):
    root = Path(books_dir)
    if not root.is_absolute():
        raise ValueError(f"BOOKS_DIR must be an absolute path: {books_dir}")
    if not root.is_dir():
        raise ValueError(f"BOOKS_DIR does not exist or is not a directory: {root}")

    removed = []
    for dirpath, _, filenames in os.walk(root):
        for name in sorted(filenames):
            if name.startswith("._") or name == ".DS_Store":
                target = Path(dirpath) / name
                try:
                    target.unlink()
                except FileNotFoundError:
                    continue
                removed.append(str(target.relative_to(root)))
    return removed


def main():
    books_dir = os.getenv("SETUP_BOOKS_DIR", "/mnt/omv/books")
    removed = clean_junk(books_dir)
    print(f"Removed {len(removed)} macOS metadata file(s) from {books_dir}.")


if __name__ == "__main__":
    main()
