#!/usr/bin/env bash
# Walk through the trial script by hand. Docker, the AI services and Ollama are made up, so
# nothing is started, downloaded or paid for. Any key works except "wrong".
#
#   bash tests/try_script/demo.sh
#   FAKE_OLLAMA_OFF=1 bash tests/try_script/demo.sh
here="$(cd "$(dirname "$0")" && pwd)"
export HOME="${DEMO_HOME:-${TMPDIR:-/tmp}/tride-try-demo}" FAKE_SECONDS="${FAKE_SECONDS:-2}"
export PATH="$here/bin:$PATH"
mkdir -p "$HOME"
exec bash "$here/../../apps/site/public/try.sh" "$@"
