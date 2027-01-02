#!/usr/bin/env bash
# Starts a Tride to try out on this computer, in Docker.
#
#   curl -fsSL https://serhiinkh.github.io/tride/try.sh | bash
#
# Run it again to stop it, to start it again or to delete it. It only writes into ~/.tride-try
# and into Docker, and deleting removes all of it.
#
# Without a terminal: TRIDE_PROVIDER=openai TRIDE_API_KEY=... bash try.sh start

set -euo pipefail

FOLDER="$HOME/.tride-try"
PROJECT="tride-try"
REPOSITORY="serhiinkh/tride"
IMAGES="${TRIDE_IMAGES:-ghcr.io/$REPOSITORY}"
PORT="${TRIDE_PORT:-15180}"
ADDRESS="http://localhost:$PORT"
OLLAMA="http://localhost:11434"
NEEDS_APPLE_CHIP="Open source models need a Mac with an Apple chip. They are too slow on other computers."
LOCAL_MEMORY_GB=16
LOCAL_FREE_GB=20
GUIDE="https://serhiinkh.github.io/tride/docs/try-tride"
# The download and the unpacked images need about this much.
FREE_GB=12
MEMORY_GB=4

# --- What the person sees ---

BOLD="" DIM="" GREEN="" RED="" CYAN="" OFF=""
if [ -t 1 ] && [ -z "${NO_COLOR:-}" ]; then
  BOLD=$'\033[1m' DIM=$'\033[2m' GREEN=$'\033[32m' RED=$'\033[31m' CYAN=$'\033[36m' OFF=$'\033[0m'
fi

say() { printf '%s\n' "$*"; }
title() { printf '\n%s\n\n' "${BOLD}── $* ${DIM}────────────────────────────────${OFF}"; }
good() { say "${GREEN}✓${OFF} $*"; }
bad() { say "${RED}✗${OFF} $*"; }
row() { printf '  %s%-26s%s %s\n' "$DIM" "$1" "$OFF" "$2"; }
stop() {
  printf '\n%s\n' "$*" >&2
  exit 1
}

# The script itself can come through a pipe, so answers are read from the terminal.
has_terminal() { { : < /dev/tty; } 2> /dev/null; }

TERMINAL=""
restore_terminal() {
  [ -n "$TERMINAL" ] || return 0
  stty "$TERMINAL" < /dev/tty || true
  TERMINAL=""
  printf '\033[?25h'
}
trap restore_terminal EXIT
trap 'restore_terminal; printf "\n"; exit 130' INT TERM

# Arrow keys or the number, then Enter. Esc goes back. Sets CHOICE to 1, 2, ... or to 0 for Esc.
choose() { # question, options...
  has_terminal || stop "There is no terminal to ask: $1"
  local question="$1" at="${CHOOSE_AT:-1}" count i key
  shift
  count=$#
  printf '%s %s\n' "${BOLD}$question${OFF}" "${DIM}(arrow keys, Enter, Esc goes back)${OFF}"
  TERMINAL="$(stty -g < /dev/tty)"
  stty -echo -icanon min 1 time 0 < /dev/tty
  printf '\033[?25l'
  while :; do
    i=0
    for option in "$@"; do
      i=$((i + 1))
      if [ "$i" = "$at" ]; then
        printf '\033[2K%s\n' "${CYAN}❯ $i) $option${OFF}"
      else
        printf '\033[2K  %s\n' "$i) $option"
      fi
    done
    # An arrow key sends three characters at once, and Esc only the first of them.
    key="$(dd bs=3 count=1 < /dev/tty 2> /dev/null | od -An -tx1 | tr -d ' \n')"
    case "$key" in
      1b5b41 | 1b4f41) at=$(((at + count - 2) % count + 1)) ;;
      1b5b42 | 1b4f42) at=$((at % count + 1)) ;;
      3[1-9]) [ "${key#3}" -gt "$count" ] || at="${key#3}" ;;
      0a | 0d) CHOICE="$at" && break ;;
      # The number and Enter, typed quickly.
      3[1-9]0[ad]) [ "${key:1:1}" -gt "$count" ] || { CHOICE="${key:1:1}" && break; } ;;
      1b | "") CHOICE=0 && break ;;
    esac
    printf '\033[%dA' "$count"
  done
  restore_terminal
}

ask_hidden() {
  local key stars="****************************************" erase=$'\177' back=$'\b' clear=$'\025' escape=$'\033'
  has_terminal || stop "There is no terminal to ask for the key. Set TRIDE_API_KEY."
  ANSWER=""
  TERMINAL="$(stty -g < /dev/tty)"
  stty -echo -icanon min 1 time 0 < /dev/tty
  while :; do
    # Stars show that something arrived. Not more than fit on one line.
    printf '\r\033[2K%s %s' "${BOLD}$1:${OFF}" "${stars:0:${#ANSWER}}"
    IFS= read -r -n 1 key < /dev/tty || break
    case "$key" in
      "") break ;;
      "$erase" | "$back") [ -z "$ANSWER" ] || ANSWER="${ANSWER%?}" ;;
      "$clear") ANSWER="" ;;
      # An arrow key or similar sends more characters, which are not part of the key.
      "$escape") IFS= read -r -t 1 -n 2 key < /dev/tty || true ;;
      *) ANSWER="$ANSWER$key" ;;
    esac
  done
  restore_terminal
  printf '\n'
}

# Runs a command behind one line. What it says goes into a file and is shown only if it fails.
quietly() { # label, command...
  local label="$1" start=$SECONDS at=0 job turning=("|" "/" "-" "\\")
  shift
  "$@" > "$FOLDER/last.log" 2>&1 &
  job=$!
  while kill -0 "$job" 2> /dev/null; do
    if [ -t 1 ]; then
      printf '\r\033[2K%s %s %s' "${CYAN}${turning[at % 4]}${OFF}" "$label" "${DIM}$((SECONDS - start)) s${OFF}"
    fi
    at=$((at + 1))
    sleep 0.2
  done
  [ ! -t 1 ] || printf '\r\033[2K'
  if wait "$job"; then
    good "$label ${DIM}$((SECONDS - start)) s${OFF}"
    return 0
  fi
  bad "$label"
  tail -n 15 "$FOLDER/last.log" >&2
  return 1
}

# --- Docker ---

compose() {
  docker compose --project-name "$PROJECT" --project-directory "$FOLDER" \
    --file "$FOLDER/docker-compose.yml" --env-file "$FOLDER/.env" "$@"
}

check_docker() {
  command -v docker > /dev/null ||
    stop "Tride needs Docker. Install it from https://docs.docker.com/get-started/get-docker/ and try again."
  docker info > /dev/null 2>&1 || stop "Docker is installed but not running. Start it and try again."
  local version major minor
  version="$(docker compose version --short 2> /dev/null)" ||
    stop "Tride needs Docker Compose 2.24 or newer. Update Docker and try again."
  version="${version#v}"
  major="${version%%.*}"
  minor="${version#*.}"
  minor="${minor%%.*}"
  if [ "$major" -lt 2 ] || { [ "$major" -eq 2 ] && [ "$minor" -lt 24 ]; }; then
    stop "Tride needs Docker Compose 2.24 or newer, and this is $version. Update Docker and try again."
  fi
}

free_space() { df -Pk "$HOME" | awk 'NR == 2 { print int($4 / 1000000) }'; }

check_computer() {
  local memory free
  memory="$(($(docker info --format '{{.MemTotal}}') / 1000000000))"
  if [ "$memory" -lt "$MEMORY_GB" ]; then
    stop "Docker may use $memory GB of memory, and Tride needs at least $MEMORY_GB GB. Change it in the settings of Docker."
  fi
  free="$(free_space)"
  if [ "$free" -lt "$FREE_GB" ]; then
    stop "Tride needs about $FREE_GB GB of free disk space, and there are $free GB."
  fi
  if (exec 3<> "/dev/tcp/127.0.0.1/$PORT") 2> /dev/null; then
    stop "Another program uses port $PORT. Choose another one with TRIDE_PORT=15190."
  fi
  good "Docker is running, with $memory GB of memory and $free GB of free disk space"
}

latest_version() {
  local address
  address="$(curl -fsSLI -o /dev/null -w '%{url_effective}' "https://github.com/$REPOSITORY/releases/latest")" ||
    stop "GitHub did not answer. Check the internet connection and try again."
  printf '%s' "${address##*/v}"
}

# --- The models ---

# The values end up in an .env file, where some characters would have a meaning.
is_valid() { # name, value
  case "$2" in
    "") bad "$1 is empty." && return 1 ;;
    *[[:space:]\"\'\$\`\\#]*) bad "$1 contains a character that does not belong there." && return 1 ;;
  esac
}

# The key goes through standard input. Other programs can read a command line.
request() { # address, header, body
  printf 'header = "%s"\n' "$2" |
    curl -sS --max-time 180 -K - -H "Content-Type: application/json" ${3:+-d "$3"} -w '\n%{http_code}' "$1" 2>&1
}

try_model() { # what it is for, address, header, body. Sets REPLY_TEXT.
  local answer status
  answer="$(request "$2" "$3" "$4")" || true
  status="${answer##*$'\n'}"
  REPLY_TEXT="${answer%$'\n'*}"
  [ "$status" != 200 ] || return 0
  # Gemini answers 400 to a wrong key, and to other mistakes too.
  case "$status $REPLY_TEXT" in 400*API_KEY_INVALID* | 400*"API key not valid"*) status=401 ;; esac
  case "$status" in
    401 | 403)
      unset "KEY_$PROVIDER"
      bad "$(name_of "$PROVIDER") does not accept this key."
      ;;
    404) bad "$(name_of "$PROVIDER") does not have the $1 model $(model_of "$ROLE"), or the key cannot use it." ;;
    429) bad "$(name_of "$PROVIDER") refuses more requests. Check the limit or the payment settings of the key." ;;
    *) bad "The $1 model $(model_of "$ROLE") did not answer as Tride needs it." ;;
  esac
  printf '%s\n' "$REPLY_TEXT" | head -c 400 | sed 's/^/    /'
  say
  return 1
}

check_models() { # hosted or local
  local role provider tried=""
  for role in EMBEDS ANSWERS DECIDES; do
    provider="$(provider_of "$role")"
    case "$1 $provider" in "hosted ollama" | "local gemini" | "local openai" | *" off") continue ;; esac
    if [ -z "$tried" ]; then
      say
      say "Connecting to your models"
      tried=yes
    fi
    try_role "$role" || return 1
  done
  [ -z "$tried" ] || good "All models are responding"
}

try_role() { # role
  local google="https://generativelanguage.googleapis.com/v1beta/models" url model key
  ROLE="$1" PROVIDER="$(provider_of "$1")" model="$(model_of "$1")"
  url="$(address_of "$PROVIDER")" key="$(key_of "$PROVIDER")"
  case "$1 $PROVIDER" in
    "EMBEDS gemini")
      try_model "embedding" "$google/$model:embedContent" "x-goog-api-key: $key" \
        '{"content":{"parts":[{"text":"hello"}]}}'
      ;;
    "ANSWERS gemini")
      try_model "answer" "$google/$model:generateContent" "x-goog-api-key: $key" \
        '{"contents":[{"parts":[{"text":"Say hello."}]}]}'
      ;;
    "DECIDES gemini") try_model "decision" "$google/$model" "x-goog-api-key: $key" "" ;;
    EMBEDS*)
      try_model "embedding" "$url/embeddings" "Authorization: Bearer $key" \
        "{\"model\":\"$model\",\"input\":\"hello\",\"encoding_format\":\"float\"}" || return 1
      # The search index of the database has this limit.
      if [ "$(printf '%s' "$REPLY_TEXT" | tr -cd , | wc -c)" -gt 2010 ]; then
        bad "$model makes vectors with more than 2,000 numbers, which Tride cannot search."
        say
        return 1
      fi
      ;;
    "ANSWERS openai")
      # The larger models take tools only in this API.
      try_model "answer" "$url/responses" "Authorization: Bearer $key" \
        "{\"model\":\"$model\",\"input\":\"Say hello.\",\"store\":false,\"tools\":[{\"type\":\"function\",\"name\":\"search\",\"parameters\":{\"type\":\"object\",\"properties\":{}},\"strict\":false}]}"
      ;;
    ANSWERS*)
      # As Tride does it later: with tools and without reasoning. Small local models can think for
      # minutes, and some models take tools only without it.
      local tool='{"type":"function","function":{"name":"search","parameters":{"type":"object","properties":{}}}}'
      try_model "answer" "$url/chat/completions" "Authorization: Bearer $key" \
        "{\"model\":\"$model\",\"messages\":[{\"role\":\"user\",\"content\":\"Say hello.\"}],\"reasoning_effort\":\"none\",\"tools\":[$tool]}"
      ;;
    "DECIDES openai")
      try_model "decision" "$url/decisions" "Authorization: Bearer $key" \
        "{\"model\":\"$model\",\"input\":\"Hello\",\"questions\":[{\"type\":\"predicate\",\"name\":\"greeting\",\"instructions\":\"Is it a greeting?\"}]}"
      ;;
    "DECIDES ollama")
      try_model "decision" "$url/systemone" "Authorization: Bearer $key" \
        "{\"model\":\"$model\",\"state\":\"Hello\",\"questions\":{\"greeting\":{\"type\":\"noul\",\"instructions\":\"Is it a greeting?\"}}}"
      ;;
  esac
}

# Without a graphics chip, one answer took more than seven minutes in a test on Linux.
has_apple_chip() { [ "$(sysctl -n hw.optional.arm64 2> /dev/null)" = 1 ]; }

computer_memory() { echo $(($(sysctl -n hw.memsize) / 1073741824)); }

ollama_runs() { curl -fsS --max-time 5 "$OLLAMA/api/tags" > /dev/null 2>&1; }

choose_local() {
  local memory free
  if ! has_apple_chip; then
    bad "$NEEDS_APPLE_CHIP"
    return 1
  fi
  memory="$(computer_memory)"
  free="$(free_space)"
  say
  say "The models run on this computer. No key, no cost, and no document leaves it."
  say "${BOLD}They can be slow.${OFF} In a test on a Mac with 16 GB of memory, an answer took about 20 seconds,"
  say "and the first one about 40."
  say "Close large apps first. For regular use, Gemini or OpenAI is recommended."
  say
  if [ "$memory" -lt "$LOCAL_MEMORY_GB" ]; then
    bad "This needs a computer with $LOCAL_MEMORY_GB GB of memory, and this one has $memory GB."
    return 1
  fi
  if [ "$free" -lt "$LOCAL_FREE_GB" ]; then
    bad "This needs $LOCAL_FREE_GB GB of free disk space, and there are $free GB."
    return 1
  fi
  while ! ollama_runs; do
    if command -v ollama > /dev/null; then
      bad "Ollama is installed but not running. Open the app, or run: ollama serve"
    else
      bad "This needs Ollama, a free program that runs the models."
      say "  It is not part of the Docker setup, because Docker on a Mac cannot use the graphics chip."
      say "  Install it from https://ollama.com/download"
    fi
    [ -z "${TRIDE_PROVIDER:-}" ] || return 1
    say
    choose "Is Ollama running now?" "Yes, look again" "Choose another model"
    [ "$CHOICE" = 1 ] || return 1
    say
  done
  good "Ollama is running"
}

# Ollama shows its own progress. Models that are there already take a moment.
download_local() { # roles
  local role model
  mkdir -p "$FOLDER"
  for role in "$@"; do
    [ "$(provider_of "$role")" = ollama ] || continue
    model="$(shown_model "$role")"
    fetch "$model" || return 1
    case "$role" in
      ANSWERS) copy "$model" "tride-$model" 'PARAMETER temperature 0.2\nPARAMETER presence_penalty 0\n' ;;
      DECIDES) copy "$model" "tride-$model" ;;
    esac || return 1
  done
}

fetch() {
  say "Downloading $1 with Ollama"
  ollama pull "$1" || { bad "Ollama could not download $1." && return 1; }
}

copy() { # model, its copy, more settings
  printf "FROM %s\nPARAMETER num_ctx 16384\n${3:-}" "$1" > "$FOLDER/Modelfile"
  quietly "Preparing $1" ollama create "$2" -f "$FOLDER/Modelfile" || return 1
  rm -f "$FOLDER/Modelfile"
}

# ANSWERS, EMBEDS and DECIDES hold the chosen models, as Tride reads them: openai/gpt-6-luna.
# DECIDES can also be off. Each line here is a tested model and who provides it.
models_for() { # role
  case "$1" in
    ANSWERS) printf '%s\n' "gpt-6-luna openai" "gpt-6.1-terra openai" "gpt-6.2-sol openai" \
      "gemini-4-hydrogen gemini" "gemini-helium gemini" "gemini-3.5-flash-lite gemini" "qwen3.5:4b ollama" ;;
    EMBEDS) printf '%s\n' "text-embedding-3-small openai" "gemini-embedding-001 gemini" "bge-m3 ollama" ;;
    DECIDES) printf '%s\n' "gpt-6-luna openai" "gemini-decision-2 gemini" "d3:2b ollama" "d3:4b ollama" ;;
  esac
}

# Tride needs more room for text than Ollama gives by default, so these models get a copy with other
# settings. A copy takes no extra space.
setting_for() { # role, provider, model
  case "$1 $2" in
    "ANSWERS ollama" | "DECIDES ollama") say "ollama/tride-$3" ;;
    *) say "$2/$3" ;;
  esac
}

provider_of() { say "${!1%%/*}"; }
model_of() { say "${!1#*/}"; }
# Without the mark of a copy.
shown_model() { local model="${!1#*/}"; say "${model#tride-}"; }
is_listed() { models_for "$1" | grep -q "^$(shown_model "$1") .*$(provider_of "$1")"; }

name_of() {
  case "$1" in gemini) say "Gemini" ;; openai) say "OpenAI" ;; ollama) say "Ollama" ;; esac
}

address_of() {
  case "$1" in openai) say "https://api.openai.com/v1" ;; ollama) say "$OLLAMA/v1" ;; esac
}

key_of() {
  local key="KEY_$1"
  if [ "$1" = ollama ]; then say ollama; else say "${!key:-}"; fi
}

uses() { case " $ANSWERS $EMBEDS $DECIDES" in *" $1/"*) ;; *) return 1 ;; esac }

describe() { # role. "gpt-6-luna from OpenAI"
  if [ "${!1}" = off ]; then
    say "None"
  else
    say "$(shown_model "$1") from $(name_of "$(provider_of "$1")")$(is_listed "$1" || say ", not tested")"
  fi
}

# Asks for what the chosen providers need, or returns 1 to choose again.
prepare_providers() {
  local provider
  for provider in gemini openai ollama; do
    ! uses "$provider" || prepare "$provider" || return 1
  done
}

prepare() {
  case "$1" in
    gemini) ask_key gemini "https://aistudio.google.com/apikey" ;;
    openai) ask_key openai "https://platform.openai.com/api-keys" ;;
    ollama) choose_local ;;
  esac
}

ask_key() { # provider, where to create one
  # Remembered only while the script runs, so going back does not ask for it again.
  local entered="KEY_$1" key="${TRIDE_API_KEY:-}" name
  name="$(name_of "$1")"
  if [ -n "${!entered:-}" ]; then
    say "Using the $name key you entered."
    return
  fi
  if [ -n "$key" ]; then
    is_valid "The key" "$key" || return 1
    printf -v "$entered" '%s' "$key"
    return
  fi
  say "Create a key at ${CYAN}$2${OFF}"
  while :; do
    ask_hidden "$name API key"
    if is_valid "The $name key" "$ANSWER"; then
      # It stays hidden, so the length shows that it arrived.
      good "Got a key with ${#ANSWER} characters"
      say
      printf -v "$entered" '%s' "$ANSWER"
      return
    fi
    say
    choose "What now?" "Enter the $name key again" "Go back to the models"
    [ "$CHOICE" = 1 ] || return 1
    say
  done
}

# Sets one model, or returns 1 to go back. It starts at the provider that was chosen before.
choose_role() { # role, question, provider to start at
  local models=() providers=() options=() model from note start=""
  while read -r model from; do
    has_apple_chip || from="$(say " $from " | sed 's/ ollama / /')"
    [ -n "${from// /}" ] || continue
    note=""
    [ "${#models[@]}" != 0 ] || note=", recommended"
    [ "${from// /}" != ollama ] || note=" on this computer, free but slow"
    case " $from " in *" $3 "*) start="${start:-$((${#models[@]} + 1))}" ;; esac
    models+=("$model")
    providers+=("$from")
    options+=("$(printf '%-26s%s' "$model" "$(names_of $from)$note")")
  done < <(models_for "$1")
  if [ "$1" = DECIDES ]; then
    options+=("None                      the chat searches for every message")
    [ "$3" != off ] || start="${#options[@]}"
  fi
  options+=("Another model             you type its name, not tested with Tride")
  say
  CHOOSE_AT="${start:-1}" choose "$2" "${options[@]}"
  [ "$CHOICE" != 0 ] || return 1
  if [ "$CHOICE" = "${#options[@]}" ]; then
    ask_other_model "$1" || choose_role "$@"
    return
  elif [ "$CHOICE" -gt "${#models[@]}" ]; then
    printf -v "$1" off
    return
  fi
  model="${models[CHOICE - 1]}"
  # shellcheck disable=SC2206 # split at the spaces on purpose
  from=(${providers[CHOICE - 1]})
  if [ "${#from[@]}" -gt 1 ]; then
    options=()
    for note in "${from[@]}"; do options+=("$(name_of "$note")"); done
    say
    choose "Who should provide $model?" "${options[@]}"
    [ "$CHOICE" != 0 ] || return 1
    from="${from[CHOICE - 1]}"
  fi
  printf -v "$1" '%s' "$(setting_for "$1" "$from" "$model")"
}

ask_other_model() { # role
  local from=(openai gemini) options=("OpenAI" "Gemini")
  if has_apple_chip; then
    from+=(ollama)
    options+=("Ollama")
  fi
  say
  choose "Who provides the model?" "${options[@]}"
  [ "$CHOICE" != 0 ] || return 1
  from="${from[CHOICE - 1]}"
  while :; do
    printf '%s %s: ' "${BOLD}Name of the model${OFF}" "${DIM}(as $(name_of "$from") writes it, empty goes back)${OFF}"
    IFS= read -r ANSWER < /dev/tty || ANSWER=""
    [ -n "$ANSWER" ] || return 1
    case "$ANSWER" in
      *[!A-Za-z0-9._:-]*) bad "A name has only letters, numbers, dots, colons and hyphens." ;;
      *) break ;;
    esac
  done
  printf -v "$1" '%s' "$(setting_for "$1" "$from" "$ANSWER")"
}

names_of() { # providers
  local all="" provider
  for provider in "$@"; do all="$all${all:+ or }$(name_of "$provider")"; done
  say "$all"
}

use_one_provider() {
  local role model from
  for role in ANSWERS EMBEDS DECIDES; do
    while read -r model from; do
      case " $from " in *" $1 "*) printf -v "$role" '%s' "$(setting_for "$role" "$1" "$model")" && break ;; esac
    done < <(models_for "$role")
  done
}

choose_models() {
  if [ -n "${TRIDE_PROVIDER:-}" ]; then
    case "$TRIDE_PROVIDER" in
      gemini | openai) use_one_provider "$TRIDE_PROVIDER" ;;
      local) use_one_provider ollama ;;
      *) stop "TRIDE_PROVIDER has to be gemini, openai or local." ;;
    esac
    prepare_providers || exit 1
    check_models hosted || stop "Nothing was started."
    return
  fi
  local first provider
  while :; do
    title "1 of 3  Models"
    say "Gemini and OpenAI get the text of your documents."
    say "More about the choices: ${CYAN}$GUIDE${OFF}"
    has_apple_chip || say "$NEEDS_APPLE_CHIP"
    first="$([ -z "${ANSWERS:-}" ] || provider_of ANSWERS)"
    choose_role ANSWERS "Which model writes the answers?" "${first:-openai}" || stop "Nothing was started."
    choose_role EMBEDS "Which model makes your documents searchable?" "$(provider_of ANSWERS)" || continue
    choose_role DECIDES "Which model makes the small decisions?" "$(provider_of ANSWERS)" || continue
    title "2 of 3  Access"
    prepare_providers || continue
    # Local models are large, so they are downloaded and tried only after the last question.
    check_models hosted && return 0
    while :; do
      choose "What now?" "Try again" "Go back to the models" "Stop"
      case "$CHOICE" in 3) stop "Nothing was started." ;; 1) ;; *) break ;; esac
      say
      # Only a refused key is asked again.
      for provider in gemini openai; do
        ! uses "$provider" || [ -n "$(key_of "$provider")" ] || prepare "$provider" || break 2
      done
      check_models hosted && return 0
    done
  done
}

show_models() {
  row "Answers" "$(describe ANSWERS)"
  row "Search" "$(describe EMBEDS)"
  row "Decisions" "$(describe DECIDES)"
}

change_models() {
  ANSWERS="$(saved BASE_MODEL)" EMBEDS="$(saved EMBEDDING_MODEL)" DECIDES="$(saved DECISION_MODEL)"
  KEY_gemini="$(saved GEMINI_API_KEY)" KEY_openai="$(saved OPENAI_API_KEY)"
  VERSION="$(saved TRIDE_VERSION)" IMAGES="$(saved TRIDE_IMAGES)"
  local role before question
  while :; do
    title "Change the models"
    row "Answers" "$(describe ANSWERS)"
    if can_change_search; then
      row "Search" "$(describe EMBEDS)"
      row "Decisions" "$(describe DECIDES)"
      say
      choose "What do you want to change?" "The model for answers" "The model for decisions" \
        "The model for search" "Nothing, go back"
    else
      row "Search" "$(describe EMBEDS). Stays, your documents were prepared with it."
      row "Decisions" "$(describe DECIDES)"
      say
      choose "What do you want to change?" "The model for answers" "The model for decisions" "Nothing, go back"
      [ "$CHOICE" != 3 ] || return 0
    fi
    case "$CHOICE" in
      1) role=ANSWERS question="Which model writes the answers?" ;;
      2) role=DECIDES question="Which model makes the small decisions?" ;;
      3) role=EMBEDS question="Which model makes your documents searchable?" ;;
      *) return 0 ;;
    esac
    before="${!role}"
    choose_role "$role" "$question" "$(provider_of "$role")" || continue
    say
    if { [ "${!role}" = off ] || prepare "$(provider_of "$role")"; } && download_local "$role" && try_changed "$role"; then
      write_settings
      write_compose
      say
      [ "$role" != EMBEDS ] || say "To use it for search, open Administration, Models in Tride and prepare your documents."
      run
      return
    fi
    printf -v "$role" '%s' "$before"
    say
    say "Nothing was changed."
  done
}

# Older versions do not start when the model for search is another one.
can_change_search() {
  case "$VERSION" in 0.[0-6].*) return 1 ;; esac
}

try_changed() {
  [ "${!1}" != off ] || return 0
  say
  say "Connecting to the model"
  try_role "$1" && good "The model is responding"
}

# --- Starting and deleting ---

random() { od -An -N32 -tx1 /dev/urandom | tr -d ' \n'; }

# A secret stays the same when the models change.
secret() {
  local value=""
  [ ! -f "$FOLDER/.env" ] || value="$(saved "$1")"
  say "${value:-$(random)}"
}

write_settings() {
  umask 077
  mkdir -p "$FOLDER"
  {
    say "TRIDE_VERSION=$VERSION"
    say "TRIDE_IMAGES=$IMAGES"
    say "TRIDE_PORT=$PORT"
    say "POSTGRES_PASSWORD=$(secret POSTGRES_PASSWORD)"
    say "JWT_SECRET=$(secret JWT_SECRET)"
    say "CONNECTOR_TOKEN_SECRET=$(secret CONNECTOR_TOKEN_SECRET)"
    say "BASE_MODEL=$ANSWERS"
    say "EMBEDDING_MODEL=$EMBEDS"
    say "DECISION_MODEL=$DECIDES"
    say "GEMINI_API_KEY=$(key_of gemini)"
    say "OPENAI_API_KEY=$(key_of openai)"
  } > "$FOLDER/.env.new"
  mv "$FOLDER/.env.new" "$FOLDER/.env"
}

write_compose() {
  cat > "$FOLDER/docker-compose.yml" << 'YAML'
# Written by try.sh. Only `web` can be reached, and only from this computer.
x-tride: &tride
  image: ${TRIDE_IMAGES}/api:${TRIDE_VERSION}
  environment: &settings
    DATABASE_URL: postgresql+psycopg://tride:${POSTGRES_PASSWORD}@postgres:5432/tride
    WEB_URL: http://localhost:${TRIDE_PORT}
    API_URL: http://localhost:${TRIDE_PORT}
    PARSE_SERVICE_URL: http://parse:8080
    LOCAL_STORAGE_DIR: /data/files
    QUEUE_BACKEND: postgres
    JWT_SECRET: ${JWT_SECRET}
    CONNECTOR_TOKEN_SECRET: ${CONNECTOR_TOKEN_SECRET}
    BASE_MODEL: ${BASE_MODEL}
    EMBEDDING_MODEL: ${EMBEDDING_MODEL}
    DECISION_MODEL: ${DECISION_MODEL}
    GEMINI_API_KEY: ${GEMINI_API_KEY:-}
    OPENAI_API_KEY: ${OPENAI_API_KEY:-}
    # Ollama runs on this computer, and localhost would be the container itself.
    OLLAMA_BASE_URL: http://host.docker.internal:11434/v1
  extra_hosts:
    - host.docker.internal:host-gateway
  volumes:
    - files:/data/files

services:
  postgres:
    image: ${TRIDE_IMAGES}/postgres:${TRIDE_VERSION}
    command: postgres -c shared_preload_libraries=pg_textsearch
    init: true
    environment:
      POSTGRES_USER: tride
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
      POSTGRES_DB: tride
    volumes:
      - database:/var/lib/postgresql
    healthcheck:
      test: [CMD-SHELL, pg_isready -h 127.0.0.1 -U tride]
      interval: 2s
      timeout: 3s
      retries: 60

  migrate:
    <<: *tride
    working_dir: /workspace/python-packages/engine
    command: [/workspace/.venv/bin/alembic, upgrade, head]
    depends_on:
      postgres: { condition: service_healthy }

  api:
    <<: *tride
    depends_on:
      migrate: { condition: service_completed_successfully }
    healthcheck:
      test: [CMD, /workspace/.venv/bin/python, -c, "import urllib.request; urllib.request.urlopen('http://localhost:8080/healthz', timeout=2)"]
      interval: 3s
      timeout: 5s
      retries: 60

  worker:
    <<: *tride
    command: [/workspace/.venv/bin/python, -m, worker.main]
    depends_on:
      migrate: { condition: service_completed_successfully }
      parse: { condition: service_healthy }

  parse:
    image: ${TRIDE_IMAGES}/parse:${TRIDE_VERSION}
    environment:
      LOCAL_STORAGE_DIR: /data/files
    volumes:
      - files:/data/files:ro
    healthcheck:
      test: [CMD, python, -c, "import urllib.request; urllib.request.urlopen('http://localhost:8080/healthz', timeout=2)"]
      interval: 5s
      timeout: 5s
      retries: 60

  web:
    image: ${TRIDE_IMAGES}/web:${TRIDE_VERSION}
    ports:
      - 127.0.0.1:${TRIDE_PORT}:8080
    configs:
      - source: api_requests
        target: /etc/nginx/tride/api.conf
    depends_on:
      api: { condition: service_healthy }

volumes:
  database:
  files:

configs:
  api_requests:
    content: |
      client_max_body_size 60m;
      proxy_http_version 1.1;
      proxy_set_header Host $$http_host;
      proxy_set_header Connection "";
      # Answers arrive word by word, and a large file takes its time.
      proxy_buffering off;
      proxy_read_timeout 600s;
      location ^~ /v1/ { proxy_pass http://api:8080; }
      location ^~ /.well-known/ { proxy_pass http://api:8080; }
      location = /healthz { proxy_pass http://api:8080; }
      location = /mcp { proxy_pass http://api:8080; }
      location = /authorize { proxy_pass http://api:8080; }
      location = /token { proxy_pass http://api:8080; }
      location = /revoke { proxy_pass http://api:8080; }
      # Agents register here with a POST. For people it is a page of the web app.
      location = /register {
        if ($$request_method = POST) { proxy_pass http://api:8080; }
        try_files $$uri /index.html;
      }
YAML
}

show_setup() {
  title "3 of 3  Your setup"
  show_models
  row "Tride version" "$VERSION"
  row "Address" "$ADDRESS, only from this computer"
  row "Folder" "$FOLDER"
  say
}

has_images() {
  local image
  for image in api web parse postgres; do
    docker image inspect "$IMAGES/$image:$VERSION" > /dev/null 2>&1 || return 1
  done
}

run() {
  if ! quietly "Starting Tride" compose up --detach --wait --wait-timeout 900; then
    stop "Tride did not start. Run the script again to see its logs or to delete it."
  fi
  show_ready
}

show_ready() {
  say
  say "${GREEN}${BOLD}Tride is ready: $ADDRESS${OFF}"
  say
  say "1. Open the address and create your account. It exists only on this computer."
  say "2. Create a project and add a document."
  say "3. Ask a question in the chat, or connect an agent:"
  say "     claude mcp add --transport http tride-try $ADDRESS/mcp"
  say "     codex mcp add tride-try --url $ADDRESS/mcp"
  say
  say "${DIM}Run the script again to stop or delete it.${OFF}"
}

install() {
  check_computer
  VERSION="${TRIDE_VERSION:-$(latest_version)}"
  while :; do
    choose_models
    show_setup
    [ -z "${TRIDE_PROVIDER:-}" ] || break
    if uses ollama; then
      say "The first download is about 3 GB for Tride and up to 8 GB for the models."
    else
      say "The first download is about 3 GB, and takes some minutes."
    fi
    say
    choose "Start Tride with this setup?" "Yes, start it" "Change the models" "Stop"
    case "$CHOICE" in
      1) break ;;
      2 | 0) ;;
      *) stop "Nothing was started." ;;
    esac
  done
  if uses ollama; then
    say
    download_local ANSWERS EMBEDS DECIDES && check_models local || stop "Nothing was started."
  fi
  write_settings
  write_compose
  say
  if ! has_images; then
    say "Downloading Tride"
    compose pull || stop "The download did not finish. Run the script again to continue it."
    good "Downloaded"
  fi
  run
}

delete() {
  local model
  if [ "${1:-}" != --yes ]; then
    say
    say "This deletes the Tride you tried out: its account, projects, documents, the saved key"
    say "and the downloaded images. Models that Ollama downloaded stay."
    say
    choose "Delete all of it?" "No, keep it" "Yes, delete it"
    [ "$CHOICE" = 2 ] || stop "Nothing was deleted."
  fi
  quietly "Deleting Tride" compose down --volumes --remove-orphans --rmi "${TRIDE_REMOVE_IMAGES:-all}" ||
    stop "Docker could not delete everything. Run the script again."
  if command -v ollama > /dev/null; then
    # Only the copies made here, never a model of the person.
    for model in "$(saved BASE_MODEL)" "$(saved DECISION_MODEL)" ollama/tride-qwen3.5:4b ollama/tride-d3:2b; do
      case "$model" in ollama/tride-*) ollama rm "${model#ollama/}" > /dev/null 2>&1 || true ;; esac
    done
  fi
  rm -f "$FOLDER/.env" "$FOLDER/docker-compose.yml" "$FOLDER/last.log" "$FOLDER/Modelfile"
  rmdir "$FOLDER" 2> /dev/null || true
  say "If you connected an agent, remove it there too:"
  say "  claude mcp remove tride-try"
  say "  codex mcp remove tride-try"
}

is_installed() { [ -f "$FOLDER/.env" ] && [ -f "$FOLDER/docker-compose.yml" ]; }

need_installed() { is_installed || stop "There is no Tride to try out on this computer."; }

saved() { sed -n "s/^$1=//p" "$FOLDER/.env"; }

menu() {
  local running
  running="$(compose ps --services --status running 2> /dev/null | grep -c '^web$' || true)"
  say
  if [ "$running" = 1 ]; then
    say "Tride $(saved TRIDE_VERSION) is running: ${BOLD}$ADDRESS${OFF}"
    say
    choose "What do you want to do?" "Show how to use it" "Change the models" "Stop it, your data stays" "Show the logs" "Delete it" "Exit"
    case "$CHOICE" in
      1) show_ready ;;
      2) change_models ;;
      3) quietly "Stopping Tride" compose stop ;;
      4) compose logs --tail 200 ;;
      5) delete ;;
    esac
  else
    say "Tride $(saved TRIDE_VERSION) is on this computer, but not running."
    say
    choose "What do you want to do?" "Start it" "Change the models" "Show the logs" "Delete it" "Exit"
    case "$CHOICE" in
      1) run ;;
      2) change_models ;;
      3) compose logs --tail 200 ;;
      4) delete ;;
    esac
  fi
}

main() {
  case "${1:-}" in
    "" | start | stop | logs | delete) ;;
    *) stop "Use start, stop, logs or delete, or nothing for the menu." ;;
  esac
  say
  say "${BOLD}Try Tride${OFF}"
  say "${DIM}Runs on this computer in Docker. You can delete all of it at any time.${OFF}"
  say
  check_docker
  if is_installed; then
    PORT="$(saved TRIDE_PORT)"
    ADDRESS="http://localhost:$PORT"
  fi
  case "${1:-}" in
    "") if is_installed; then menu; else install; fi ;;
    start) if is_installed; then run; else install; fi ;;
    stop) need_installed && quietly "Stopping Tride" compose stop ;;
    logs) need_installed && compose logs --tail 200 ;;
    delete) need_installed && delete "${2:-}" ;;
  esac
}

# In the last line, so a download that breaks off runs nothing.
main "$@"
