from pathlib import Path
import io
import re
import sys
import tokenize

roots = [Path("src"), Path("scripts"), Path("spec")]
patterns = {
    ".kizu": r"//|/\*",
    ".cs": r"//|/\*",
    ".c": r"//|/\*",
    ".ps1": r"#|<#",
    ".sh": r"#",
    ".tla": r"\\\*|\(\*",
}
quoted = re.compile(r'''"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*' ''', re.X)
violations = []
for root in roots:
    for path in sorted(root.rglob("*")):
        if path.suffix == ".py":
            tokens = tokenize.tokenize(io.BytesIO(path.read_bytes()).readline)
            violations.extend(f"{path}:{t.start[0]}" for t in tokens if t.type == tokenize.COMMENT)
        elif path.suffix in patterns:
            source = quoted.sub(lambda match: " " * len(match[0]), path.read_text(encoding="utf-8"))
            violations.extend(f"{path}:{source.count(chr(10), 0, m.start()) + 1}"
                              for m in re.finditer(patterns[path.suffix], source))
if violations:
    print("\n".join(violations), file=sys.stderr)
    sys.exit(1)
