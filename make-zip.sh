#!/usr/bin/env bash
# Builds the zip to give to someone on Windows, from the last commit.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p outputs
# The samples belong to the older models and have names Windows cannot always unpack.
git archive --format=zip --prefix="TuanKiet x VieNu/" -o "outputs/TuanKiet x VieNu.zip" HEAD \
    "TuanKiet x VieNu.bat" LICENSE NOTICE apps/__init__.py apps/studio.py apps/user_voices.py \
    apps/studio-requirements.txt apps/studio_web src/vieneu src/vieneu_utils ":(exclude)src/vieneu/assets/samples"
echo "outputs/TuanKiet x VieNu.zip"
