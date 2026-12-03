#!/usr/bin/env python3
"""Heuristic static lint for the project's PowerShell scripts (runs anywhere, needs no PowerShell).

    python scripts/lint_ps_compat.py [files...]      (default: every *.ps1 in the repo)

It is NOT a PowerShell parser and NOT a substitute for running the scripts on Windows. It catches the mistakes that most
often break scripts on a stock Windows 11 machine (Windows PowerShell 5.1):
  * unterminated strings / here-strings / block comments, unbalanced () {} [] (a tokenizer strips strings and comments first)
  * PowerShell 7-only syntax:  && ||  ?:  ??  ?.  -Parallel  -AsHashtable  -AsByteStream  utf8NoBOM  $IsWindows/$IsLinux  Join-String
  * non-ASCII characters (Windows PowerShell 5.1 reads BOM-less files as the ANSI code page and corrupts them)
  * files that are not uniformly CRLF
Exit code 1 if any finding.
"""
from __future__ import annotations

import pathlib
import re
import sys

PS7_ONLY = [
    (r"&&", "pipeline-chain operator && (PowerShell 7+)"),
    (r"\|\|", "pipeline-chain operator || (PowerShell 7+)"),
    (r"\?\?", "null-coalescing ?? (PowerShell 7+)"),
    (r"\?\.", "null-conditional ?. (PowerShell 7+)"),
    (r"\?\[", "null-conditional ?[] (PowerShell 7+)"),
    (r"\s\?\s.+\s:\s", "ternary ? : (PowerShell 7+)"),
    (r"-Parallel\b", "ForEach-Object -Parallel (PowerShell 7+)"),
    (r"-AsHashtable\b", "ConvertFrom-Json -AsHashtable (PowerShell 6+)"),
    (r"-AsByteStream\b", "-AsByteStream (PowerShell 6+)"),
    (r"utf8NoBOM", "-Encoding utf8NoBOM (PowerShell 6+)"),
    (r"\$Is(Windows|Linux|MacOS)\b", "$IsWindows/$IsLinux/$IsMacOS do not exist in 5.1 (use $env:OS)"),
    (r"\bJoin-String\b", "Join-String (PowerShell 6.2+)"),
    (r"\bGet-Error\b", "Get-Error (PowerShell 7.0+)"),
    (r"-SkipHttpErrorCheck\b", "Invoke-WebRequest -SkipHttpErrorCheck (PowerShell 7+)"),
]


def strip_strings_and_comments(text: str):
    """Return (code_only, errors). Strings/comments are replaced by spaces so brackets inside them are ignored."""
    out, errors, i, n = [], [], 0, len(text)
    line = 1
    while i < n:
        c = text[i]
        two = text[i:i + 2]
        if c == "\n":
            line += 1
            out.append(c); i += 1; continue
        if two == "<#":
            j = text.find("#>", i + 2)
            if j < 0:
                errors.append(f"line {line}: unterminated block comment <#"); break
            line += text.count("\n", i, j); out.append(" " * (j + 2 - i)); i = j + 2; continue
        if c == "#" and (i == 0 or text[i - 1] in " \t\n;({"):
            j = text.find("\n", i); j = n if j < 0 else j
            out.append(" " * (j - i)); i = j; continue
        if two in ("@'", '@"') and re.match(r"[ \t]*\r?\n", text[i + 2:]):
            term = ("'@" if c == "@" and two == "@'" else '"@')
            m = re.search(r"\n" + re.escape(term), text[i:])
            if not m:
                errors.append(f"line {line}: unterminated here-string {two}"); break
            j = i + m.end(); line += text.count("\n", i, j); out.append(" " * (j - i)); i = j; continue
        if c == "'":
            j = i + 1
            while j < n:
                if text[j] == "'" and text[j + 1:j + 2] == "'":
                    j += 2; continue
                if text[j] == "'":
                    break
                j += 1
            else:
                errors.append(f"line {line}: unterminated single-quoted string"); break
            seg = text[i:j + 1]; line += seg.count("\n"); out.append(re.sub(r"[^\n]", " ", seg)); i = j + 1; continue
        if c == '"':
            j = i + 1
            while j < n:
                if text[j] == "`":
                    j += 2; continue
                if text[j] == '"' and text[j + 1:j + 2] == '"':
                    j += 2; continue
                if text[j] == '"':
                    break
                j += 1
            else:
                errors.append(f"line {line}: unterminated double-quoted string"); break
            seg = text[i:j + 1]
            # keep $( ... ) sub-expression bodies out of scope: they are code, but bracket balance inside strings is checked
            # by the parent. Blank the whole segment.
            line += seg.count("\n"); out.append(re.sub(r"[^\n]", " ", seg)); i = j + 1; continue
        if c == "`":
            out.append("  "); i += 2; continue
        out.append(c); i += 1
    return "".join(out), errors


def lint(path: pathlib.Path) -> list[str]:
    raw = path.read_bytes()
    findings: list[str] = []
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        return [f"not valid UTF-8: {e}"]
    for ln, line in enumerate(text.splitlines(), 1):
        if any(ord(ch) > 127 for ch in line):
            findings.append(f"line {ln}: non-ASCII character (corrupted by Windows PowerShell 5.1 without a BOM)")
    crlf, lf = raw.count(b"\r\n"), raw.count(b"\n") - raw.count(b"\r\n")
    if lf and crlf:
        findings.append(f"mixed line endings ({crlf} CRLF, {lf} bare LF)")
    elif lf and not crlf:
        findings.append("LF-only line endings (project standard for Windows scripts is CRLF; see .gitattributes)")
    code, errs = strip_strings_and_comments(text.replace("\r\n", "\n"))
    findings += errs
    if not errs:
        stack, pairs = [], {")": "(", "}": "{", "]": "["}
        for ln, line in enumerate(code.split("\n"), 1):
            for ch in line:
                if ch in "({[":
                    stack.append((ch, ln))
                elif ch in ")}]":
                    if not stack or stack[-1][0] != pairs[ch]:
                        findings.append(f"line {ln}: unbalanced '{ch}'"); stack = []; break
                    stack.pop()
        for ch, ln in stack:
            findings.append(f"line {ln}: '{ch}' is never closed")
    for ln, line in enumerate(code.split("\n"), 1):
        for pat, why in PS7_ONLY:
            if re.search(pat, line):
                findings.append(f"line {ln}: {why}")
    return findings


def main(argv: list[str]) -> int:
    root = pathlib.Path(__file__).resolve().parents[1]
    files = [pathlib.Path(a) for a in argv] or sorted(p for p in root.rglob("*.ps1") if "node_modules" not in p.parts and ".venv" not in p.parts)
    bad = 0
    for f in files:
        findings = lint(f)
        label = f.relative_to(root) if f.is_absolute() and root in f.parents else f
        if findings:
            bad += len(findings)
            print(f"FAIL {label}")
            for x in findings:
                print("   " + x)
        else:
            print(f"ok   {label}")
    print(f"\n{len(files)} file(s), {bad} finding(s). (Heuristic only - this is not a PowerShell parser.)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
