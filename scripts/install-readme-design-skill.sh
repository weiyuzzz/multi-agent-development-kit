#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "$0")" && pwd)"
SOURCE_DIR="$(cd -- "$SCRIPT_DIR/../skills/readme-design" && pwd)"

if [[ ! -f "$SOURCE_DIR/SKILL.md" ]]; then
  echo "Canonical readme-design Skill not found: $SOURCE_DIR/SKILL.md" >&2
  exit 1
fi

copy_skill() {
  local skills_root="$1"
  local destination="$skills_root/readme-design"
  mkdir -p "$destination"
  cp -R "$SOURCE_DIR/." "$destination/"
  printf 'Installed readme-design -> %s\n' "$destination"
}

# Global installations: Codex and Claude Code.
copy_skill "$HOME/.agents/skills"
copy_skill "$HOME/.claude/skills"

# Optional project-local installation.
if (( $# > 0 )); then
  project_path="$1"
  if [[ ! -d "$project_path" ]]; then
    echo "Project directory does not exist: $project_path" >&2
    exit 1
  fi
  project_path="$(cd -- "$project_path" && pwd)"
  copy_skill "$project_path/.agents/skills"
  copy_skill "$project_path/.claude/skills"
fi

echo "Done. Restart or refresh your coding agent so it discovers the Skill."
