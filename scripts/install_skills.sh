#!/usr/bin/env bash
# Clone external skill source repos into vendor/ and copy the SKILL.md folders
# we care about into skills/.
#
# DO NOT auto-run from anywhere else. Read each SKILL.md in vendor/ first,
# THEN run this script. Community / third-party skills are prompt-injection
# vectors.
#
# Idempotent: re-running pulls latest and re-copies.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENDOR="$REPO_ROOT/vendor"
SKILLS="$REPO_ROOT/skills"
mkdir -p "$VENDOR" "$SKILLS"

clone_or_pull() {
    local url="$1" dir="$2"
    if [ -d "$VENDOR/$dir/.git" ]; then
        echo "==> Updating $dir"
        git -C "$VENDOR/$dir" pull --ff-only
    else
        echo "==> Cloning $dir"
        git clone --depth 1 "$url" "$VENDOR/$dir"
    fi
}

copy_skill() {
    local src="$1" name="$2"
    if [ ! -d "$src" ]; then
        echo "!! Source path missing for $name: $src" >&2
        return 1
    fi
    rm -rf "$SKILLS/$name"
    cp -R "$src" "$SKILLS/$name"
    echo "    copied -> skills/$name"
}

# --- anthropics/financial-services-plugins ---
clone_or_pull https://github.com/anthropics/financial-services-plugins.git financial-services-plugins
FSP="$VENDOR/financial-services-plugins/plugins/vertical-plugins/financial-analysis/skills"
copy_skill "$FSP/comps-analysis" comps-analysis
copy_skill "$FSP/dcf-model" dcf-model

# --- anthropics/claude-cookbooks ---
clone_or_pull https://github.com/anthropics/claude-cookbooks.git claude-cookbooks
CB="$VENDOR/claude-cookbooks/skills/custom_skills"
copy_skill "$CB/analyzing-financial-statements" analyzing-financial-statements
copy_skill "$CB/creating-financial-models" creating-financial-models

# --- agi-now/buffett-skills ---
clone_or_pull https://github.com/agi-now/buffett-skills.git buffett-skills
copy_skill "$VENDOR/buffett-skills/skills/buffett" buffett

cat <<'EOF'

================================================================
DONE. Five external skill folders now live in skills/.

REVIEW EACH SKILL.md AND ITS SUPPORTING SCRIPTS BEFORE letting
the agent load it. Community/third-party skill content is treated
as untrusted input by Anthropic's own guidance.

To remove a skill from the agent's awareness, delete its folder
from skills/.
================================================================
EOF
