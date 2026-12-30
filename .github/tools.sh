#!/usr/bin/env bash
# Puts exact versions of the scanners into a folder, after comparing each download with its known fingerprint.
# To update one, change its version and copy the new SHA-256 from its release page.
#   .github/tools.sh FOLDER NAME...
set -euo pipefail
folder=$1
shift
mkdir -p "$folder"

fetch() { # address, fingerprint, file
  curl --fail --silent --show-error --location --retry 3 --output "$3" "https://github.com/$1"
  echo "$2  $3" | sha256sum --check --quiet
}

for name in "$@"; do
  case $name in
    actionlint)
      fetch rhysd/actionlint/releases/download/v1.7.12/actionlint_1.7.12_linux_amd64.tar.gz \
        8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8 "$folder/$name.tar.gz" ;;
    gitleaks)
      fetch gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_linux_x64.tar.gz \
        551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb "$folder/$name.tar.gz" ;;
    grype)
      fetch anchore/grype/releases/download/v0.124.0/grype_0.124.0_linux_amd64.tar.gz \
        eac3d7bfde660dcf286c32da3e470e1dd957fe5fe31bf4b32967587b35fb28fe "$folder/$name.tar.gz" ;;
    osv-scanner)
      fetch google/osv-scanner/releases/download/v2.8.1/osv-scanner_linux_amd64 \
        57f5f728d1d2e5fe74c38e9e900d3ce707316b206360cfc3a798eb997d183b1f "$folder/$name"
      chmod +x "$folder/$name" ;;
    *) echo "Unknown tool: $name" >&2; exit 1 ;;
  esac
  if [ -f "$folder/$name.tar.gz" ]; then tar -xzf "$folder/$name.tar.gz" -C "$folder" "$name"; fi
done
