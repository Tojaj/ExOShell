#!/usr/bin/bash
# Report how much of a built image is new compared with a published one.
#
#   scripts/compare-image-layers.sh ARCHIVE PUBLISHED
#
# ARCHIVE comes from scripts/build-base-image.sh and PUBLISHED is a registry
# reference. Prints Markdown. An unexpected new layer usually means that a build
# step stores a log, a cache or a timestamp (ADR-0072).
set -euo pipefail

if [[ $# -ne 2 ]]; then
  echo "usage: $0 ARCHIVE PUBLISHED" >&2
  exit 2
fi
new="$(skopeo inspect --raw "oci-archive:$1")"
steps="$(skopeo inspect --config "oci-archive:$1")"
if ! old="$(skopeo inspect --raw "docker://$2")"; then
  echo "Could not read $2; layers were not compared."
  exit 0
fi

jq --null-input --raw-output --arg published "$2" \
  --argjson new "$new" --argjson old "$old" --argjson steps "$steps" '
  def mb: . / 100000 | round / 10;
  [$old.layers[].digest] as $have
  | [$steps.history[] | select(.empty_layer | not) | .created_by // ""] as $by
  | [$new.layers | to_entries[] | .value + {
      step: ($by[.key] | gsub("\\s+"; " ") | sub("^RUN \\|[0-9]+ .*? /bin/sh -c "; "RUN ")
             | gsub("--mount=\\S+ (\\\\ )?"; "") | gsub("[`|]"; " ") | .[0:80])
    }] as $layers
  | [$layers[] | select(.digest as $d | $have | index($d) | not)] as $changed
  | "Compared with `\($published)`: \($changed | length) of \($layers | length) layers are new, "
    + "\([$changed[].size] | add // 0 | mb) MB of \([$layers[].size] | add | mb) MB.\n",
    if ($changed | length) > 0 then
      "| New layer | MB |", "| --- | --- |", ($changed[] | "| `\(.step)` | \(.size | mb) |")
    else empty end'
