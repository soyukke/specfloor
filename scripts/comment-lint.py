from pathlib import Path
import io
import os
import re
import sys
import tokenize

paths = []
for directory, children, names in os.walk("."):
    children[:] = [name for name in children if name not in {".git", "target", "__pycache__"}]
    paths.extend(Path(directory, name) for name in names)
patterns = {
    ".kizu": r"//|/\*",
    ".cs": r"//|/\*",
    ".c": r"//|/\*",
    ".ps1": r"#|<#",
    ".sh": r"#",
    ".html": r"<!--|/\*",
    ".js": r"//|/\*",
    ".css": r"/\*",
    ".bat": r"(?im)(?:^|[&(|])\s*@?(?:rem(?:\s|$)|::)",
    ".tla": r"\\\*|\(\*",
}
quoted = re.compile(r'''"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*' ''', re.X)
violations = []
for path in sorted(paths):
    if path.suffix == ".py":
        tokens = tokenize.tokenize(io.BytesIO(path.read_bytes()).readline)
        violations.extend(f"{path}:{t.start[0]}" for t in tokens if t.type == tokenize.COMMENT)
    elif path.suffix in patterns:
        source = quoted.sub(lambda match: " " * len(match[0]), path.read_text(encoding="utf-8"))
        violations.extend(f"{path}:{source.count(chr(10), 0, m.start()) + 1}"
                          for m in re.finditer(patterns[path.suffix], source))
    if path.suffix == ".kizu" and path.name == "report.kizu":
        for index, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "<!--" in line or "/*" in line or re.search(r'[" ]//', line):
                violations.append(f"{path}:{index}")
if Path("docs").exists():
    violations.append("docs/ is forbidden")
if violations:
    print("\n".join(violations), file=sys.stderr)
    sys.exit(1)
