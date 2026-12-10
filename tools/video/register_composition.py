#!/usr/bin/env python3
"""
register_composition.py — add a <Composition> to src/index.jsx inside its
client's <Folder name="<client>"> (the folder block is created if missing).

  tools/video/register_composition.py --client <c> --id <comp-id> \
      --export <ExportName> --import <./path/from/src/without-ext> [--index src/index.jsx]
  tools/video/register_composition.py --check --id <comp-id> --import <...>   # exit 0 if registered

Duration comes from `<ExportName>_DURATION` (exported next to the component).
"Already registered" = the literal id="<comp-id>", a template-literal id whose
static prefix the id starts with (e.g. id={`stanimeros-reel-20261017${k}`}),
or the import path / export name already present — so a re-run never adds a
duplicate. Exit 0 when registered (now or before), 1 on error.
"""
import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def is_registered(src, comp_id, export, imp):
    if re.search(r'id="' + re.escape(comp_id) + r'"', src):
        return True
    for m in re.finditer(r"id=\{`([^`$]*)\$\{", src):
        # only a plain key suffix ("…20261017" + "a"), not "-01" or "-v2": those
        # are different compositions that would otherwise be silently skipped
        if m.group(1) and comp_id.startswith(m.group(1)) and re.fullmatch(r"[A-Za-z0-9]*", comp_id[len(m.group(1)):]):
            return True
    # an import of that module counts only if it brings in this export — one module can
    # export several compositions (e.g. a Greek and an English cut of the same reel)
    for m in re.finditer(r'import\s*\{([^}]*)\}\s*from\s+"' + re.escape(imp or "\0") + r'(\.jsx?)?"', src):
        if export and re.search(r"\b" + re.escape(export) + r"\b(?!_)", m.group(1)):
            return True
    if export and re.search(r"component=\{" + re.escape(export) + r"\}", src):
        return True
    return False


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--client")
    p.add_argument("--id", required=True)
    p.add_argument("--export")
    p.add_argument("--import", dest="imp", help='import path relative to src/, e.g. "./stanimeros/compositions/reel/20261019/ReelVideo_20261019"')
    p.add_argument("--index", type=Path, default=ROOT / "src" / "index.jsx")
    p.add_argument("--check", action="store_true", help="only report whether it is registered")
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--width", type=int, default=1080)
    p.add_argument("--height", type=int, default=1920)
    a = p.parse_args()

    src = a.index.read_text(encoding="utf-8")
    if is_registered(src, a.id, a.export, a.imp):
        print(f"✓ index.jsx — {a.id} already registered")
        return
    if a.check:
        print(f"✗ index.jsx — {a.id} not registered")
        sys.exit(1)
    if not (a.client and a.export and a.imp):
        sys.exit("error: --client, --export and --import are required to register")

    import_line = f'import {{ {a.export}, {a.export}_DURATION }} from "{a.imp}";'
    if import_line not in src:
        src = _insert_import(src, import_line)

    comp = (f'        <Composition\n          id="{a.id}"\n          component={{{a.export}}}\n'
            f'          durationInFrames={{{a.export}_DURATION}}\n          fps={{{a.fps}}}\n'
            f'          width={{{a.width}}}\n          height={{{a.height}}}\n        />\n')
    folder = re.search(r'^(\s*)<Folder name="' + re.escape(a.client) + r'">\n', src, re.M)
    if folder:
        src = src[:folder.end()] + comp + src[folder.end():]
    else:
        close = src.rfind("    </>")
        if close < 0:
            sys.exit("error: can't find the closing </> of RemotionRoot in index.jsx")
        block = f'      <Folder name="{a.client}">\n' + comp + "      </Folder>\n"
        src = src[:close] + block + src[close:]
    a.index.write_text(src, encoding="utf-8")
    print(f"✓ index.jsx — registered {a.id} in folder {a.client}")


def _insert_import(src, line):
    """Insert after the last top-level import statement."""
    last = None
    for m in re.finditer(r"^import [^;]*;\n", src, re.M):
        last = m
    return src[:last.end()] + line + "\n" + src[last.end():] if last else line + "\n" + src


if __name__ == "__main__":
    main()
