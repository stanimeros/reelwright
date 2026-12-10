#!/usr/bin/env python3
"""
register_composition.py — add a <Composition> to src/<client>/Root.jsx, the
client's own registry (one <Folder name="<client>">; created if missing).
src/index.jsx collects every src/<client>/Root.jsx by itself, so client
folders can stay out of git.

  tools/video/register_composition.py --client <c> --id <comp-id> \
      --export <ExportName> --import <./<c>/compositions/…/File (from src/, no ext)>
  tools/video/register_composition.py --check --id <comp-id> [--client <c>]   # exit 0 if registered

The import may also be given relative to the client folder ("./compositions/…").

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
    p.add_argument("--check", action="store_true", help="only report whether it is registered")
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--width", type=int, default=1080)
    p.add_argument("--height", type=int, default=1920)
    a = p.parse_args()

    src_dir = ROOT / "src"
    roots = [src_dir / a.client / "Root.jsx"] if a.client else sorted(src_dir.glob("*/Root.jsx"))
    imp = a.imp
    if imp and a.client and imp.startswith(f"./{a.client}/"):
        imp = "./" + imp[len(f"./{a.client}/"):]  # src-relative → client-relative
    for r in roots:
        if r.exists() and is_registered(r.read_text(encoding="utf-8"), a.id, a.export, imp):
            print(f"✓ {r.relative_to(ROOT)} — {a.id} already registered")
            return
    if a.check:
        print(f"✗ {a.id} not registered")
        sys.exit(1)
    if not (a.client and a.export and imp):
        sys.exit("error: --client, --export and --import are required to register")

    root = roots[0]
    src = root.read_text(encoding="utf-8") if root.exists() else TEMPLATE.format(client=a.client)
    import_line = f'import {{ {a.export}, {a.export}_DURATION }} from "{imp}";'
    if import_line not in src:
        src = _insert_import(src, import_line)
    comp = (f'    <Composition id="{a.id}" component={{{a.export}}} durationInFrames={{{a.export}_DURATION}} '
            f'fps={{{a.fps}}} width={{{a.width}}} height={{{a.height}}} />\n')
    folder = re.search(r'^\s*<Folder name="' + re.escape(a.client) + r'">\n', src, re.M)
    if not folder:
        sys.exit(f"error: no <Folder name=\"{a.client}\"> in {root}")
    src = src[:folder.end()] + comp + src[folder.end():]
    root.parent.mkdir(parents=True, exist_ok=True)
    root.write_text(src, encoding="utf-8")
    print(f"✓ {root.relative_to(ROOT)} — registered {a.id}")


TEMPLATE = """// {client}'s compositions — collected by src/index.jsx (every src/<client>/Root.jsx).
// tools/video/register_composition.py --client {client} … adds new ones at the top.
import {{ Composition, Folder }} from "remotion";

export const Root = () => (
  <Folder name="{client}">
  </Folder>
);
"""


def _insert_import(src, line):
    """Insert after the last top-level import statement."""
    last = None
    for m in re.finditer(r"^import [^;]*;\n", src, re.M):
        last = m
    return src[:last.end()] + line + "\n" + src[last.end():] if last else line + "\n" + src


if __name__ == "__main__":
    main()
