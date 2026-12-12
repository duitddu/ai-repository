#!/usr/bin/env python3
"""Generate Antigravity-compatible plugin files in plugins/ecc-curated/ from vendor/ecc/."""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ECC_ROOT = REPO_ROOT / "vendor" / "ecc"
OUT_ROOT = REPO_ROOT / "plugins" / "ecc-curated"

REVIEWER_AGENTS = [
    "kotlin-reviewer",
    "swift-reviewer",
    "security-reviewer",
    "typescript-reviewer",
    "database-reviewer",
]

RESOLVER_AGENTS = [
    "kotlin-build-resolver",
    "swift-build-resolver",
]

RULE_LANGS = ("kotlin", "swift", "typescript")
RULE_FILES = ("coding-style", "patterns", "security", "testing")

REVIEWER_TOOLS = "[read_file, run_command, manage_task]"
RESOLVER_TOOLS = "[read_file, edit_file, write_file, run_command, manage_task]"


def split_frontmatter(text: str, label: str) -> tuple[str, str]:
    match = re.match(r"^---\r?\n([\s\S]*?)\r?\n---\r?\n?", text)
    if not match:
        raise ValueError(f"Missing YAML frontmatter in {label}")
    return match.group(1), text[match.end() :]


def extract_scalar(yaml_text: str, key: str) -> str:
    match = re.search(rf"^{re.escape(key)}:\s*(.+)$", yaml_text, re.MULTILINE)
    if not match:
        raise ValueError(f"Missing key '{key}' in frontmatter")
    val = match.group(1).strip()
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        val = val[1:-1]
    return val


def extract_paths(yaml_text: str) -> list[str]:
    paths: list[str] = []
    in_paths = False
    for line in yaml_text.splitlines():
        if re.match(r"^paths:\s*$", line):
            in_paths = True
            continue
        if in_paths:
            m = re.match(r"^\s+-\s+(.+)$", line)
            if m:
                item = m.group(1).strip()
                if (item.startswith('"') and item.endswith('"')) or (
                    item.startswith("'") and item.endswith("'")
                ):
                    item = item[1:-1]
                paths.append(item)
            elif line.strip() and not line.startswith(" "):
                break
    return paths


def yaml_quote(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def bridge_agent(name: str, tools_str: str) -> None:
    src = ECC_ROOT / "agents" / f"{name}.md"
    raw = src.read_text(encoding="utf-8")
    fm, body = split_frontmatter(raw, str(src))

    agent_name = extract_scalar(fm, "name")
    description = extract_scalar(fm, "description")

    body = body.replace("CLAUDE.md", "AGENTS.md / GEMINI.md")
    body = re.sub(
        r"rules:\s*`swift/coding-style`,\s*`swift/patterns`,\s*`swift/security`,\s*`swift/testing`",
        "bridged rules: `swift-coding-style`, `swift-patterns`, `swift-security`, `swift-testing`",
        body,
    )
    body = re.sub(
        r"rules:\s*`swift/coding-style`,\s*`swift/patterns`,\s*`swift/security`",
        "bridged rules: `swift-coding-style`, `swift-patterns`, `swift-security`",
        body,
    )

    out_fm = "\n".join(
        [
            "---",
            f"name: {agent_name}",
            f"description: {yaml_quote(description)}",
            "subagent: true",
            "mainAgent: false",
            f"tools: {tools_str}",
            "---",
            "",
        ]
    )

    dst = OUT_ROOT / "agents" / f"{name}.md"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(out_fm + body.lstrip("\n"), encoding="utf-8")


def bridge_rule(lang: str, filename: str) -> None:
    src = ECC_ROOT / "rules" / lang / f"{filename}.md"
    raw = src.read_text(encoding="utf-8")
    fm, body = split_frontmatter(raw, str(src))

    globs = extract_paths(fm)
    if not globs:
        raise ValueError(f"No paths found in {src}")

    # Remove dangling relative markdown link to ../common/*.md since common rules are not copied here.
    body = re.sub(
        r"\[([^\]]+)\]\(\.\./common/[^)]+\)",
        r"`\1`",
        body,
    )

    out_fm = "\n".join(
        [
            "---",
            "trigger: glob",
            f"globs: {json.dumps(','.join(globs), ensure_ascii=False)}",
            "---",
            "",
        ]
    )

    dst = OUT_ROOT / "rules" / f"{lang}-{filename}.md"
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(out_fm + body.lstrip("\n"), encoding="utf-8")


def write_plugin_manifest() -> None:
    manifest = {
        "name": "ecc-curated",
        "displayName": "ECC Curated (Agents & Glob Rules)",
        "version": "1.0.0",
        "description": "Antigravity-adapted bridge of curated agents and language glob rules from vendor/ecc.",
    }
    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    (OUT_ROOT / "plugin.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def main() -> None:
    if not ECC_ROOT.exists():
        raise SystemExit(f"ECC submodule not found at {ECC_ROOT}")

    # Clean stale generated files before regenerating
    for sub in ("agents", "rules"):
        subdir = OUT_ROOT / sub
        if subdir.exists():
            for p in subdir.glob("*.md"):
                p.unlink()

    write_plugin_manifest()

    for name in REVIEWER_AGENTS:
        bridge_agent(name, REVIEWER_TOOLS)
    for name in RESOLVER_AGENTS:
        bridge_agent(name, RESOLVER_TOOLS)

    for lang in RULE_LANGS:
        for fn in RULE_FILES:
            bridge_rule(lang, fn)

    print(
        f"Synced {len(REVIEWER_AGENTS) + len(RESOLVER_AGENTS)} agents and "
        f"{len(RULE_LANGS) * len(RULE_FILES)} rules into {OUT_ROOT}"
    )


if __name__ == "__main__":
    main()
