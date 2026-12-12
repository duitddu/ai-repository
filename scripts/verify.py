#!/usr/bin/env python3
"""Verify integrity of ai-repository 3-tier skillset and ~/.gemini/config wiring."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
HOME = Path.home()
GEMINI_CONFIG = HOME / ".gemini" / "config"

VALID_AGENT_TOOLS = {"read_file", "edit_file", "write_file", "run_command", "manage_task"}
BROKEN_REFS = (
    "keyword-research",
    "metadata-optimization",
    "competitor-analysis",
    "onboarding-optimization",
    "retention-optimization",
    "subscription-lifecycle",
    "ua-campaign",
    "screenshot-optimization",
    "revenuecat-paywall-design",
)
DELETED_PATHS = [
    GEMINI_CONFIG / "plugins" / "android",
    GEMINI_CONFIG / "plugins" / "ecc-mobile",
    GEMINI_CONFIG / "skills" / "r8-analyzer",
    HOME / ".gemini" / "skills" / "r8-analyzer",
    HOME / ".gemini" / "antigravity" / "skills" / "r8-analyzer",
    HOME / ".gemini" / "antigravity-cli" / "skills" / "r8-analyzer",
    GEMINI_CONFIG / "skills" / "cloudflare-be-architecture",
    GEMINI_CONFIG / "rules" / "android-development-rules.md",
    HOME / ".gemini" / "antigravity-cli" / "plugins" / "android-dev",
    REPO_ROOT / "plugins" / "android",
]
EXPECTED_SYMLINKS = ["ecc-curated", "mobile-standards", "cloudflare-be", "mobile-ops"]


def parse_frontmatter(path: Path) -> tuple[str, str]:
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\r?\n([\s\S]*?)\r?\n---\r?\n?", text)
    if not m:
        raise ValueError(f"Missing frontmatter in {path}")
    return m.group(1), text[m.end() :]


def has_nonempty_yaml_field(fm: str, key: str) -> str | None:
    m = re.search(rf"^{re.escape(key)}:\s*(.+)$", fm, re.MULTILINE)
    if not m:
        return None
    val = m.group(1).strip()
    if val in (">-", "|", ">", "|-"):
        # Multi-line scalar: check next indented line
        lines = fm[m.end() :].splitlines()
        for line in lines:
            if line.strip() == "":
                continue
            if line.startswith((" ", "\t")):
                return line.strip()
            break
        return None
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        val = val[1:-1]
    return val.strip() or None


def main() -> int:
    errors: list[str] = []
    active_skill_names: dict[str, list[str]] = {}

    def record_skill(skill_md: Path, source: str) -> None:
        try:
            fm, _ = parse_frontmatter(skill_md)
            name = has_nonempty_yaml_field(fm, "name")
            desc = has_nonempty_yaml_field(fm, "description")
            if not name:
                errors.append(f"{skill_md}: missing 'name' in frontmatter")
                return
            if not desc:
                errors.append(f"{skill_md}: missing 'description' in frontmatter")
                return
            active_skill_names.setdefault(name, []).append(f"{source}:{skill_md}")
        except Exception as exc:
            errors.append(f"{skill_md}: {exc}")

    # 1. Check ~/.gemini/config/skills.json inherits ~/Dev/ai-repository/config/skills.json
    global_skills_json = GEMINI_CONFIG / "skills.json"
    if not global_skills_json.is_file():
        errors.append(f"Missing {global_skills_json}")
    else:
        gdata = json.loads(global_skills_json.read_text(encoding="utf-8"))
        inherits = [Path(os.path.expanduser(i["path"])).resolve() for i in gdata.get("inherits", [])]
        expected_cfg = (REPO_ROOT / "config" / "skills.json").resolve()
        if expected_cfg not in inherits:
            errors.append(f"{global_skills_json} does not inherit {expected_cfg}")

    # 2. Check config/skills.json entries & include_only skills (expected: 36)
    cfg_path = REPO_ROOT / "config" / "skills.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    tier2_count = 0
    for entry in cfg.get("entries", []):
        entry_dir = Path(os.path.expanduser(entry["path"]))
        if not entry_dir.is_dir():
            errors.append(f"config/skills.json entry directory does not exist: {entry_dir}")
            continue
        include_only = entry.get("include_only")
        if include_only:
            for sname in include_only:
                sdir = entry_dir / sname
                smd = sdir / "SKILL.md"
                if not smd.is_file():
                    errors.append(f"Missing include_only skill: {smd}")
                else:
                    tier2_count += 1
                    record_skill(smd, "tier2")
        else:
            for child in sorted(entry_dir.iterdir()):
                if child.is_dir():
                    smd = child / "SKILL.md"
                    if not smd.is_file():
                        errors.append(f"Missing 1-level SKILL.md in {child}")
                    else:
                        tier2_count += 1
                        record_skill(smd, "tier2")

    if tier2_count != 36:
        errors.append(f"Expected 36 Tier 2 skills from config/skills.json, found {tier2_count}")

    # 3. Check owned plugin skills (expected: 8)
    owned_count = 0
    for plugin_name in EXPECTED_SYMLINKS:
        pdir = REPO_ROOT / "plugins" / plugin_name
        if not (pdir / "plugin.json").is_file():
            errors.append(f"Missing plugin.json in {pdir}")
        sroot = pdir / "skills"
        if sroot.is_dir():
            for child in sorted(sroot.iterdir()):
                if child.is_dir():
                    smd = child / "SKILL.md"
                    if not smd.is_file():
                        errors.append(f"Missing 1-level SKILL.md in owned plugin: {smd}")
                    else:
                        owned_count += 1
                        record_skill(smd, f"owned:{plugin_name}")

    if owned_count != 8:
        errors.append(f"Expected 8 owned plugin skills, found {owned_count}")

    # 4. Check official plugins for duplicate names (if readable)
    official_counts: dict[str, int] = {}
    for official in ("cloudflare", "firebase"):
        sroot = GEMINI_CONFIG / "plugins" / official / "skills"
        if sroot.is_dir():
            cnt = 0
            for child in sorted(sroot.iterdir()):
                smd = child / "SKILL.md"
                if child.is_dir() and smd.is_file():
                    cnt += 1
                    record_skill(smd, f"official:{official}")
            official_counts[official] = cnt

    dups = {k: v for k, v in active_skill_names.items() if len(v) > 1}
    if dups:
        for k, locs in dups.items():
            errors.append(f"Duplicate active skill name '{k}': {locs}")

    # 5. Check all 7 agents in plugins/ecc-curated/agents/
    agents_dir = REPO_ROOT / "plugins" / "ecc-curated" / "agents"
    agent_files = sorted(agents_dir.glob("*.md")) if agents_dir.is_dir() else []
    if len(agent_files) != 7:
        errors.append(f"Expected 7 agents in {agents_dir}, found {len(agent_files)}")
    for af in agent_files:
        fm, body = parse_frontmatter(af)
        if has_nonempty_yaml_field(fm, "subagent") != "true":
            errors.append(f"{af}: subagent must be true")
        if has_nonempty_yaml_field(fm, "mainAgent") != "false":
            errors.append(f"{af}: mainAgent must be false")
        m_tools = re.search(r"^tools:\s*\[([^\]]+)\]", fm, re.MULTILINE)
        if not m_tools:
            errors.append(f"{af}: missing tools list")
        else:
            tools = {t.strip() for t in m_tools.group(1).split(",") if t.strip()}
            invalid = tools - VALID_AGENT_TOOLS
            if invalid:
                errors.append(f"{af}: invalid tools {invalid}")
        if "CLAUDE.md" in body or "CLAUDE.md" in fm:
            errors.append(f"{af}: contains CLAUDE.md reference")

    # 6. Check all rules under plugins/*/rules/
    rule_files = sorted((REPO_ROOT / "plugins").glob("*/rules/*.md"))
    for rf in rule_files:
        size = rf.stat().st_size
        if size >= 24_000:
            errors.append(f"{rf}: size {size} >= 24,000 bytes")
        if rf.name == "AGENTS.md":
            continue
        fm, _ = parse_frontmatter(rf)
        trig = has_nonempty_yaml_field(fm, "trigger")
        if trig == "glob":
            if not has_nonempty_yaml_field(fm, "globs"):
                errors.append(f"{rf}: trigger: glob missing globs:")
        elif trig == "model_decision":
            if not has_nonempty_yaml_field(fm, "description"):
                errors.append(f"{rf}: trigger: model_decision missing description:")
        else:
            errors.append(f"{rf}: invalid or missing trigger '{trig}'")

    # 7. Check broken references in plugins/mobile-ops/skills/*
    for md in (REPO_ROOT / "plugins" / "mobile-ops" / "skills").rglob("*.md"):
        txt = md.read_text(encoding="utf-8", errors="replace")
        for ref in BROKEN_REFS:
            if ref in txt:
                errors.append(f"{md}: contains broken skill reference '{ref}'")

    # 8. Check global plugin symlinks and deleted paths
    for name in EXPECTED_SYMLINKS:
        link = GEMINI_CONFIG / "plugins" / name
        if not link.is_symlink():
            errors.append(f"Expected symlink missing: {link}")
            continue
        resolved = link.resolve()
        expected_target = (REPO_ROOT / "plugins" / name).resolve()
        if resolved != expected_target:
            errors.append(f"Symlink {link} points to {resolved}, expected {expected_target}")
        if not (resolved / "plugin.json").is_file():
            errors.append(f"Resolved symlink target missing plugin.json: {resolved}")

    for dp in DELETED_PATHS:
        if dp.exists() or dp.is_symlink():
            errors.append(f"Obsolete/duplicate path still exists: {dp}")

    if errors:
        print("VERIFICATION FAILED:")
        for e in errors:
            print("  [FAIL]", e)
        return 1

    print("VERIFICATION PASSED:")
    print(f"  - Tier 2 skills (config/skills.json): {tier2_count}")
    print(f"  - Tier 3 owned skills (plugins/*/skills): {owned_count}")
    print(f"  - Total managed active skills: {tier2_count + owned_count}")
    print(f"  - Official plugin skills checked: {official_counts}")
    print(f"  - Duplicate active skill names: 0")
    print(f"  - Bridged ECC agents verified: {len(agent_files)}")
    print(f"  - Plugin rules verified (<24KB & valid triggers): {len(rule_files)}")
    print(f"  - Global plugin symlinks verified: {len(EXPECTED_SYMLINKS)}")
    print(f"  - Deleted duplicate/obsolete paths confirmed gone: {len(DELETED_PATHS)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
