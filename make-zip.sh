#!/usr/bin/env bash
# Builds the zip to give to someone on Windows, from the last commit.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p outputs
# The samples belong to the older models and have names Windows cannot always unpack.
git archive --format=zip --prefix="TuanKiet x VieNeu/" -o "outputs/TuanKiet x VieNeu.zip" HEAD \
    "TuanKiet x VieNeu.bat" LICENSE NOTICE apps/__init__.py apps/studio.py apps/user_voices.py apps/voice_training.py \
    apps/studio-requirements.txt apps/studio_web apps/windows src/vieneu src/vieneu_utils ":(exclude)src/vieneu/assets/samples"
echo "outputs/TuanKiet x VieNeu.zip"
