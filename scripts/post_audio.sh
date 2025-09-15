#!/usr/bin/env bash
set -euo pipefail
IFS=$'\n\t'

usage() {
  cat <<'USAGE'
Usage: post_audio.sh --video VIDEO.mp4 [--audio_dir DIR | --audio_files f1.mp3 f2.m4a ...]
                     [--out OUT.mp4] [--bitrate 192k] [--codec aac]
                     [--fade 3] [--crossfade 0] [--loudnorm] [--report report.tsv]

Rules:
  - If playlist duration >= video: trim to video length and fade out the last --fade seconds.
  - If playlist duration <  video: loop playlist and cut at video length; fade out the last --fade seconds.
  - Video stream is copied (no re-encode). Audio is encoded per --codec/--bitrate.
USAGE
}

# Defaults
OUT=""
BITRATE="192k"
ACODEC="aac"
FADE="3"
CROSSF="0"
LOUDNORM=0
REPORT=""
VIDEO=""
AUDIO_DIR=""
declare -a AUDIO_FILES=()

die() { echo "Error: $*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

# Parse args
while [[ $# -gt 0 ]]; do
  case "$1" in
    --video) VIDEO="$2"; shift 2;;
    --audio_dir) AUDIO_DIR="$2"; shift 2;;
    --audio_files) shift; while [[ $# -gt 0 && "$1" != --* ]]; do AUDIO_FILES+=("$1"); shift; done;;
    --out) OUT="$2"; shift 2;;
    --bitrate) BITRATE="$2"; shift 2;;
    --codec) ACODEC="$2"; shift 2;;
    --fade) FADE="$2"; shift 2;;
    --crossfade) CROSSF="$2"; shift 2;;
    --loudnorm) LOUDNORM=1; shift;;
    --report) REPORT="$2"; shift 2;;
    -h|--help) usage; exit 0;;
    *) die "Unknown arg: $1";;
  esac
done

[[ -n "$VIDEO" ]] || { usage; die "--video is required"; }
[[ -f "$VIDEO" ]] || die "Video not found: $VIDEO"
have ffmpeg || die "ffmpeg not found"
have ffprobe || die "ffprobe not found"
have bc || die "bc not found"

# --- Helpers: durations and progress ---
dur_of() {
  ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 "$1"
}

sum_durations() {
  local total=0
  for f in "$@"; do
    local d
    d=$(dur_of "$f" || echo 0)
    # sum using bc for float
    total=$(echo "$total + $d" | bc -l)
  done
  # print as seconds float
  echo "$total"
}

draw_bar() {
  local pct="$1"; local label="$2"
  local width=30
  local fill=$(( pct * width / 100 ))
  local rest=$(( width - fill ))
  printf "\r%s [" "$label"
  printf '%0.s#' $(seq 1 $fill)
  printf '%0.s-' $(seq 1 $rest)
  printf "] %3d%%" "$pct"
}

run_ffmpeg_with_progress() {
  local label="$1"; shift
  local total_seconds="$1"; shift
  # Fallback if total unknown
  if [[ -z "$total_seconds" || "$total_seconds" == "0" ]]; then
    ffmpeg "$@"
    return $?
  fi
  local total_us
  total_us=$(python - <<PY
t=$total_seconds
print(int(float(t)*1_000_000) or 1)
PY
)
  # Run ffmpeg with progress to stdout and parse out_time_ms
  local line out_ms=0 pct=0
  # shellcheck disable=SC2068
  ffmpeg -hide_banner -nostats -progress - "$@" 2>/dev/null | while IFS= read -r line; do
    case "$line" in
      out_time_ms=*)
        out_ms=${line#out_time_ms=}
        # percent = out_ms / total_us * 100
        pct=$(python - <<PY
o=${out_ms:-0}; tot=$total_us
print(int(min(100, (int(o) * 100)//int(tot))))
PY
)
        draw_bar "$pct" "$label"
        ;;
      progress=end)
        draw_bar 100 "$label"; echo
        ;;
    esac
  done
}

# Collect audio files
declare -a exts=(mp3 m4a aac wav flac ogg)
if [[ -n "$AUDIO_DIR" ]]; then
  [[ -d "$AUDIO_DIR" ]] || die "Audio dir not found: $AUDIO_DIR"
  # Build case-insensitive name predicates without relying on IFS splitting
  expr=( )
  for ext in "${exts[@]}"; do
    expr+=( -iname "*.${ext}" -o )
  done
  # Drop trailing -o
  if (( ${#expr[@]} > 0 )); then expr=( "${expr[@]:0:${#expr[@]}-1}" ); fi
  while IFS= read -r -d '' f; do AUDIO_FILES+=("$f"); done < <(find "$AUDIO_DIR" -type f \( "${expr[@]}" \) -print0 | sort -z)
fi

[[ ${#AUDIO_FILES[@]} -gt 0 ]] || die "No audio files provided/found"

# Workspace
workdir="$(mktemp -d -t postaud_XXXXXXXX)"
trap 'rm -rf "$workdir"' EXIT
list="$workdir/list.txt"
playlist_raw="$workdir/playlist_raw.m4a"
playlist_cf="$workdir/playlist_cf.m4a"
playlist="$workdir/playlist_final.m4a"

# Optional loudness normalize per track, write a temp list for concat
> "$list"
norm_files=()
for f in "${AUDIO_FILES[@]}"; do
  if [[ $LOUDNORM -eq 1 ]]; then
    nf="$workdir/$(basename "$f").norm.m4a"
    ffmpeg -v error -y -i "$f" -filter:a loudnorm -c:a aac -b:a "$BITRATE" "$nf"
    norm_files+=("$nf")
  else
    norm_files+=("$f")
  fi
done

# Build playlist:
# If no crossfade: use concat demuxer (safe, re-encode to common AAC)
if (( $(echo "$CROSSF <= 0" | bc -l) )); then
  # No crossfade
  > "$list"
  for f in "${norm_files[@]}"; do
    printf "file '%s'\n" "$f" >> "$list"
  done
  # Estimate duration as sum of track durations
  pl_dur=$(sum_durations "${norm_files[@]}")
  run_ffmpeg_with_progress "Building playlist" "$pl_dur" -y -v error -f concat -safe 0 -i "$list" -vn -c:a aac -b:a "$BITRATE" "$playlist_raw"
  cp "$playlist_raw" "$playlist"
else
  # Crossfade between consecutive tracks using filter_complex
  # Build filter graph: a0[a0]; a1[a1]; ... then acrossfade chain
  # We will re-encode to AAC once at the end.
  mapfile -t inargs < <(printf -- "-i\n%s\n" "${norm_files[@]}")
  filter=""
  # Label inputs as [a0],[a1],...
  for i in "${!norm_files[@]}"; do
    filter+="[${i}:a]anull[a${i}];"
  done
  # Chain acrossfade with duration=CROSSF
  # Start from a0,a1 -> af1 ; af1,a2 -> af2 ; ... final label is [amix]
  prev="a0"
  for ((i=1; i<${#norm_files[@]}; i++)); do
    cur="a${i}"
    out="af${i}"
    filter+="[${prev}][${cur}]acrossfade=d=${CROSSF}:c1=tri:c2=tri[${out}];"
    prev="${out}"
  done
  filter="${filter%?}" # drop trailing ;
  # Estimate duration: sum(track) - crossfade*(n-1)
  pl_dur=$(sum_durations "${norm_files[@]}")
  cf=$(python - <<PY
n=${#norm_files[@]}; d=$pl_dur; x=$CROSSF
print(max(0.0, float(d) - max(0, n-1)*float(x)))
PY
)
  run_ffmpeg_with_progress "Crossfading" "$cf" -y -v error "${inargs[@]}" -filter_complex "$filter" -map "[${prev}]" -c:a aac -b:a "$BITRATE" "$playlist"
fi

# Durations
vdur=$(ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 "$VIDEO")
adur=$(ffprobe -v error -show_entries format=duration -of default=nw=1:nk=1 "$playlist")

# Decide trim vs loop
# If audio >= video: trim + final fade out
# Else: loop audio and cut at video end
out="${OUT:-$(dirname "$VIDEO")/$(basename "${VIDEO%.*}")_with_audio.mp4}"

# Build audio filter to apply end fade at (vdur - FADE), guard if vdur < FADE
fade_start=$(python - <<PY
v=$vdur; f=$FADE
print(max(0.0, v - f))
PY
)

if python - <<PY
v=$vdur; a=$adur
import sys
sys.exit(0 if a >= v else 1)
PY
then
  # Trim and fade out
  run_ffmpeg_with_progress "Muxing audio" "$vdur" -y -v error -i "$VIDEO" -i "$playlist" \
    -filter:a "atrim=0:$vdur,asetpts=N/SR/TB,afade=t=out:st=$fade_start:d=$FADE" \
    -c:v copy -c:a "$ACODEC" -b:a "$BITRATE" -shortest "$out"
else
  # Loop audio to fill video and fade last seconds
  run_ffmpeg_with_progress "Muxing audio" "$vdur" -y -v error -i "$VIDEO" -stream_loop -1 -i "$playlist" \
    -filter:a "atrim=0:$vdur,asetpts=N/SR/TB,afade=t=out:st=$fade_start:d=$FADE" \
    -c:v copy -c:a "$ACODEC" -b:a "$BITRATE" -shortest "$out"
fi

# Report (optional)
if [[ -n "$REPORT" ]]; then
  {
    echo -e "key\tvalue"
    echo -e "video\t$VIDEO"
    echo -e "output\t$out"
    echo -e "video_duration\t$vdur"
    echo -e "audio_duration_before_fit\t$adur"
    echo -e "bitrate\t$BITRATE"
    echo -e "codec\t$ACODEC"
    echo -e "fade_seconds\t$FADE"
    echo -e "crossfade_seconds\t$CROSSF"
    echo -e "loudnorm\t$LOUDNORM"
    echo -e "tracks\t${#AUDIO_FILES[@]}"
    for f in "${AUDIO_FILES[@]}"; do echo -e "track\t$f"; done
  } > "$REPORT"
fi

echo "Done: $out"