#!/usr/bin/env python
"""Static LaTeX checker (stdlib only) used because no TeX engine is available locally.

Run:  python -I deliverables/tools/latex_lint.py <project_dir> [main.tex]
Exit code 1 if any ERROR is found. It cannot prove that a document compiles; it catches the
typical Overleaf failures: unbalanced braces/environments, missing labels, citations, input files and
images, unescaped special characters, and characters pdfLaTeX cannot typeset.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

VERBATIM_ENVS = {"verbatim", "lstlisting", "minted", "comment"}
TABLE_ENVS = {"tabular", "tabular*", "tabularx", "longtable", "array", "align", "align*", "aligned", "matrix",
              "pmatrix", "bmatrix", "cases", "split", "eqnarray", "gather", "multline", "supertabular", "tblr"}
MATH_ENVS = {"equation", "equation*", "align", "align*", "aligned", "eqnarray", "gather", "gather*", "multline",
             "displaymath", "math", "cases", "split", "matrix", "pmatrix", "bmatrix"}
# characters pdfLaTeX (inputenc utf8 + T1 + mathptmx) can typeset directly
SAFE_NON_ASCII = set("\u00e9\u00e8\u00e1\u00e0\u00f3\u00f6\u00fc\u00e4\u00df\u00f1\u00e7\u00ed\u00ef\u00ea\u00e2\u00f4\u00fb"
                     "\u00c9\u00d6\u00dc\u00c4\u2013\u2014\u2018\u2019\u201c\u201d\u00b0\u00d7\u00b5\u00a0\u2026\u00b1\u00b7\u00a9"
                     "\u20b9")  # rupee needs a macro in many fonts, flagged separately below
REFLIKE = ("ref", "pageref", "autoref", "eqref", "cref", "Cref", "nameref", "vref")


def strip_comments(text: str) -> str:
    out = []
    for line in text.splitlines():
        buf, i = [], 0
        while i < len(line):
            ch = line[i]
            if ch == "\\" and i + 1 < len(line):
                buf.append(line[i:i + 2]); i += 2; continue
            if ch == "%":
                break
            buf.append(ch); i += 1
        out.append("".join(buf))
    return "\n".join(out)


def mask_verbatim(text: str) -> str:
    """Replace the inside of verbatim-like environments and \\verb|..| with spaces (keep newlines)."""
    def blank(m):
        return re.sub(r"[^\n]", " ", m.group(0))
    for env in VERBATIM_ENVS:
        text = re.sub(r"\\begin\{%s\*?\}.*?\\end\{%s\*?\}" % (env, env), blank, text, flags=re.S)
    text = re.sub(r"\\verb\*?(.).*?\1", blank, text)
    return text


def line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


class Report:
    def __init__(self):
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def err(self, f, line, msg):
        self.errors.append(f"ERROR   {f}:{line}: {msg}")

    def warn(self, f, line, msg):
        self.warnings.append(f"warning {f}:{line}: {msg}")


def check_file(path: Path, root: Path, rep: Report, labels: dict, refs: list, cites: list, inputs: list, imgs: list):
    rel = str(path.relative_to(root))
    raw = path.read_text(encoding="utf-8-sig")
    text = mask_verbatim(strip_comments(raw))

    # --- non-ASCII characters
    for m in re.finditer(r"[^\x00-\x7f]", raw):
        c = m.group(0)
        # ignore inside comments
        ln = line_of(raw, m.start())
        src_line = raw.splitlines()[ln - 1]
        if "%" in src_line and src_line.index("%") < src_line.index(c) and "\\%" not in src_line[:src_line.index(c)]:
            continue
        if c == "\u20b9":
            rep.err(rel, ln, "rupee sign U+20B9 is not typeset by pdfLaTeX; write Rs.\\ or INR")
        elif c not in SAFE_NON_ASCII:
            rep.err(rel, ln, f"non-ASCII character U+{ord(c):04X} ({c!r}) may break pdfLaTeX; use a LaTeX macro (e.g. $\\geq$, $\\rightarrow$, \\textdegree)")

    # --- braces
    depth, line = 0, 1
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            i += 2; continue
        if ch == "\n":
            line += 1
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth < 0:
                rep.err(rel, line, "unmatched closing brace '}'"); depth = 0
        i += 1
    if depth != 0:
        rep.err(rel, line, f"{depth} unclosed '{{' at end of file")

    # --- environments
    stack = []
    for m in re.finditer(r"\\(begin|end)\{([^}]+)\}", text):
        kind, env = m.group(1), m.group(2)
        ln = line_of(text, m.start())
        if kind == "begin":
            stack.append((env, ln))
        else:
            if not stack:
                rep.err(rel, ln, f"\\end{{{env}}} without \\begin")
            elif stack[-1][0] != env:
                rep.err(rel, ln, f"\\end{{{env}}} closes \\begin{{{stack[-1][0]}}} from line {stack[-1][1]}")
                stack.pop()
            else:
                stack.pop()
    for env, ln in stack:
        rep.err(rel, ln, f"\\begin{{{env}}} never closed")

    # --- labels / refs / cites / inputs / images
    for m in re.finditer(r"\\label\{([^}]+)\}", text):
        key = m.group(1)
        ln = line_of(text, m.start())
        if key in labels:
            rep.err(rel, ln, f"duplicate label '{key}' (also {labels[key]})")
        labels[key] = f"{rel}:{ln}"
    for name in REFLIKE:
        for m in re.finditer(r"\\%s\*?\{([^}]+)\}" % name, text):
            for key in m.group(1).split(","):
                refs.append((key.strip(), rel, line_of(text, m.start())))
    for m in re.finditer(r"\\(?:cite|citep|citet|nocite)\*?(?:\[[^\]]*\])*\{([^}]+)\}", text):
        for key in m.group(1).split(","):
            cites.append((key.strip(), rel, line_of(text, m.start())))
    for m in re.finditer(r"\\(?:input|include)\{([^}]+)\}", text):
        inputs.append((m.group(1).strip(), rel, line_of(text, m.start())))
    for m in re.finditer(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}", text):
        imgs.append((m.group(1).strip(), rel, line_of(text, m.start())))

    # --- balanced tabular / longtable column count check
    def _extract_braced(s: str, idx: int) -> tuple[str, int]:
        d = 0
        for j in range(idx, len(s)):
            if s[j] == "{": d += 1
            elif s[j] == "}":
                d -= 1
                if d == 0:
                    return s[idx + 1 : j], j + 1
        return "", idx + 1

    def _count_cols(spec: str) -> int:
        j, cols = 0, 0
        while j < len(spec):
            ch = spec[j]
            if ch in "clrX":
                cols += 1; j += 1
            elif ch in "pmbpP" and j + 1 < len(spec) and spec[j + 1] == "{":
                _, j = _extract_braced(spec, j + 1); cols += 1
            elif ch in "@!>" and j + 1 < len(spec) and spec[j + 1] == "{":
                _, j = _extract_braced(spec, j + 1)
            elif ch == "*":
                ns, ni = _extract_braced(spec, j + 1)
                sub, j = _extract_braced(spec, ni)
                if ns.isdigit():
                    cols += int(ns) * _count_cols(sub)
            else:
                j += 1
        return cols

    tpos = 0
    while True:
        tm = re.search(r"\\begin\{(tabular|longtable)\}\{", text[tpos:])
        if not tm:
            break
        tenv = tm.group(1)
        spec, bstart = _extract_braced(text, tpos + tm.end() - 1)
        em = re.search(rf"\\end\{{{tenv}\}}", text[bstart:])
        if not em:
            break
        tbody = text[bstart : bstart + em.start()]
        tpos = bstart + em.end()
        ncols = _count_cols(spec)
        if ncols <= 0:
            continue
        for r in re.split(r"\\\\(?:\[[^\]]*\])?", tbody):
            rc = "\n".join(re.sub(r"(?<!\\)%.*", "", ln_) for ln_ in r.splitlines())
            for d in (r"\hline", r"\endfirsthead", r"\endhead", r"\toprule", r"\midrule", r"\bottomrule"):
                rc = rc.replace(d, "")
            rc = re.sub(r"\\caption\*?(?:\[[^\]]*\])?\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", "", rc)
            rc = re.sub(r"\\label\{[^}]*\}", "", rc).strip()
            if not rc or r"\multicolumn" in rc:
                continue
            amps = len(re.findall(r"(?<!\\)&", rc))
            if amps != ncols - 1:
                rep.err(rel, line_of(text, bstart + max(0, tbody.find(r))),
                        f"{tenv} row has {amps + 1} columns (expected {ncols}; check unescaped '&')")

    # --- unescaped special characters (outside math/table/tikz contexts)
    env_stack: list[str] = []
    in_inline_math = False
    pos = 0
    for ln, ltxt in enumerate(text.split("\n"), start=1):
        for m in re.finditer(r"\\(begin|end)\{([^}]+)\}", ltxt):
            if m.group(1) == "begin":
                env_stack.append(m.group(2))
            elif m.group(2) in env_stack:
                while env_stack and env_stack[-1] != m.group(2):
                    env_stack.pop()
                if env_stack:
                    env_stack.pop()
        in_table = any(e in TABLE_ENVS for e in env_stack)
        in_tikz = any(e in ("tikzpicture", "scope", "axis") for e in env_stack)
        in_math_env = any(e in MATH_ENVS for e in env_stack)
        # remove arguments where specials are legal or irrelevant
        clean = re.sub(r"\\(?:label|ref|pageref|autoref|cite|input|includegraphics|url|href|detokenize|usetikzlibrary|usepackage|"
                       r"hypersetup|IfFileExists|nameref|eqref|cref|imgslot|code|bibliography|bibliographystyle)\*?(?:\[[^\]]*\])?\{[^}]*\}", " ", ltxt)
        clean = re.sub(r"#\d", " ", clean)
        clean = re.sub(r"\\\\|\\&|\\%|\\#|\\_|\\\$|\\\{|\\\}", " ", clean)
        clean = re.sub(r"\$\$.*?\$\$|\$[^$]*\$|\\\(.*?\\\)|\\\[.*?\\\]", " ", clean)
        if in_math_env or in_tikz:
            continue
        if clean.count("$") % 2 == 1:
            rep.warn(rel, ln, "odd number of '$' on this line (inline math may span lines; verify)")
        if "&" in clean and not in_table:
            rep.err(rel, ln, "unescaped '&' outside a table/align environment (use \\&)")
        if "#" in clean and "\\newcommand" not in clean and "\\renewcommand" not in clean and "\\def" not in clean:
            rep.err(rel, ln, "unescaped '#' (use \\#)")
        if "_" in clean:
            rep.err(rel, ln, "unescaped '_' in text mode (use \\_ or put it in math)")
        if "^" in clean:
            rep.warn(rel, ln, "'^' in text mode (use \\textasciicircum or math)")


def check_bib(bib: Path, rep: Report) -> set[str]:
    keys = set()
    if not bib.exists():
        rep.err(str(bib), 0, "references.bib missing")
        return keys
    text = bib.read_text(encoding="utf-8")
    for m in re.finditer(r"@(\w+)\s*\{\s*([^,\s]+)\s*,", text):
        key = m.group(2)
        if key in keys:
            rep.err(bib.name, line_of(text, m.start()), f"duplicate bib key '{key}'")
        keys.add(key)
    depth = 0
    for i, ch in enumerate(text):
        if ch == "{": depth += 1
        elif ch == "}": depth -= 1
        if depth < 0:
            rep.err(bib.name, line_of(text, i), "unbalanced braces in bib"); depth = 0
    if depth:
        rep.err(bib.name, 0, "unbalanced braces in bib (unclosed '{')")
    return keys


def main():
    root = Path(sys.argv[1]).resolve()
    main_tex = sys.argv[2] if len(sys.argv) > 2 else "main.tex"
    rep = Report()
    files = [p for p in root.rglob("*.tex") if "_legacy" not in str(p) and ".git" not in str(p)]
    labels, refs, cites, inputs, imgs = {}, [], [], [], []
    for p in sorted(files):
        check_file(p, root, rep, labels, refs, cites, inputs, imgs)
    bib_keys: set[str] = set()
    for bib in sorted(root.glob("*.bib")):
        for k in check_bib(bib, rep):
            if k in bib_keys:
                rep.err(bib.name, 0, f"bib key '{k}' defined in more than one .bib file")
            bib_keys.add(k)
    for key, f, ln in refs:
        if key not in labels:
            rep.err(f, ln, f"reference to undefined label '{key}'")
    for key, f, ln in cites:
        if key not in bib_keys:
            rep.err(f, ln, f"citation key '{key}' not in references.bib")
    for name, f, ln in inputs:
        cand = [root / name, root / (name + ".tex")]
        if not any(c.exists() for c in cand):
            rep.err(f, ln, f"\\input file '{name}' not found")
    for name, f, ln in imgs:
        if "#" in name:
            continue
        cand = [root / name] + [root / (name + e) for e in (".png", ".jpg", ".jpeg", ".pdf")]
        if not any(c.exists() for c in cand):
            rep.err(f, ln, f"\\includegraphics file '{name}' not found")
    used = {k for k, _, _ in cites}
    unused = sorted(bib_keys - used)
    print(f"checked {len(files)} .tex files, {len(labels)} labels, {len(refs)} refs, {len(cites)} cites, {len(bib_keys)} bib keys")
    if unused:
        print(f"note: {len(unused)} bib entries are not cited (fine, but BibTeX will omit them): {', '.join(unused[:12])}{' ...' if len(unused) > 12 else ''}")
    for w in rep.warnings:
        print(w)
    for e in rep.errors:
        print(e)
    print(f"\n{len(rep.errors)} error(s), {len(rep.warnings)} warning(s)")
    sys.exit(1 if rep.errors else 0)


if __name__ == "__main__":
    main()
