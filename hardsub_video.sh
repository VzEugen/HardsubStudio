#!/bin/bash
set -o pipefail

# Проверка аргумента
if [ -z "$1" ]; then
    echo "Usage: $0 input_video set_watermark[y/N]"
    exit 1
fi

input_video="$1"
apply_awk="${2:-n}"

# Имя файла без расширения
base="${input_video%.*}"

subtitle_file="${base}.ass"
output_video="${base}_HS.mp4"

# Проверяем наличие субтитров
if [ ! -f "$subtitle_file" ]; then
    ffmpeg -hide_banner -loglevel error -stats -i "$input_video" -map 0:s:m:language:rus -c:s ass "$subtitle_file" -y
fi

if [ "$apply_awk" = "y" ]; then
    awk '
    /^\[Events\]/ { in_events=1 }
    in_events && /^Format:/ {
        print
        print "Dialogue: 0,0:00:00.00,0:00:02.50,Без теней,Манипулятор,0,10,10,,{\\fad(200,200)\\fs20\\an9\\blur\\3c&HFFDA1D&\\bord1\\3c&H000000&\\c&HFDFDFD&\\fnd_CCTimelord\\b0\\3a&H00&\\4c&H000000&\4a&HFF&}Субтитры всех аниме в ТГ @maniarxi"
        next
    }
    { print }
    ' "$subtitle_file" > "${subtitle_file}.new" && mv "${subtitle_file}.new" "$subtitle_file"
fi

# ffmpeg 8.x on Windows errors out on optional metadata-specifier maps
# (`-map 0:a:m:language:jpn?`), unlike the ffmpeg build in WSL - so decide
# whether a jpn-tagged audio track exists ourselves instead of relying on it.
audio_maps=(-map 0:a:0)
if ffprobe -v error -select_streams a -show_entries stream_tags=language -of csv=p=0 "$input_video" | grep -qi '^jpn$'; then
    audio_maps=(-map 0:a:m:language:jpn -map 0:a:0)
fi

# ffmpeg is a native Windows binary - it doesn't understand Git Bash's
# POSIX-style paths (/c/Users/...) unless Bash auto-converts them, which it
# only does for standalone CLI args, not paths embedded inside a filter
# string. Run through cygpath first so both POSIX and Windows-style inputs
# end up as a real Windows path, then forward-slash it and escape any drive
# colon - ffmpeg's filtergraph parser treats backslash/colon as escape syntax
# and silently eats bare Windows separators (e.g. "downloads\foo.ass" becomes
# "downloadsfoo.ass").
subtitle_file_win="$(cygpath -w "$subtitle_file" 2>/dev/null || echo "$subtitle_file")"
subtitle_file_filter="${subtitle_file_win//\\//}"
subtitle_file_filter="${subtitle_file_filter//:/\\:}"

# AMD AMF hardware encode (RX 9060 XT). cqp is AMF's constant-QP mode - like
# NVENC -cq / x264 -crf, bitrate floats with scene complexity instead of being
# capped near a fixed target (which is what made the first pass, vbr_peak
# with a low b:v, look visibly worse). qvbr and -preanalysis were tried first
# (closer to NVENC's cq+spatial/temporal-aq combo) but both hang indefinitely
# on this GPU/driver - cqp is the stable option that actually completes.
ffmpeg -y \
  -hide_banner \
  -i "$input_video" \
  -vf "ass='$subtitle_file_filter',format=yuv420p" \
  -map 0:v:0 \
  "${audio_maps[@]}" \
  -loglevel error \
  -c:v h264_amf \
  -usage transcoding \
  -quality quality \
  -rc cqp \
  -qp_i 19 \
  -qp_p 19 \
  -qp_b 21 \
  -c:a aac \
  -b:a 192k \
  -ac 2 \
  -progress pipe:1 \
  -nostats \
  "$output_video" |
awk -F= '
/^out_time=/ {
    split($2, t, ".")
    time=t[1]
}
/^speed=/ {
    printf "\rtime=%s speed=%s", time, $2
    fflush()
}
/^progress=end/ {
    print ""
}
'
