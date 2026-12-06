#!/usr/bin/env bash
set -euo pipefail

archive_name="stockfish-linux-x86-64-universal.tar.gz"
archive_url="https://github.com/official-stockfish/Stockfish/releases/download/sf_19/${archive_name}"
archive_sha256="9defc0d4e55d49c65a6d042f3e571a39fcea499ade6dbe741b53b8c65e03611f"
project_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
install_dir="${project_root}/.tools/stockfish-19"
archive_path="${install_dir}/${archive_name}"

if [[ "$(uname -s)" != "Linux" || "$(uname -m)" != "x86_64" ]]; then
    echo "This installer supports Linux x86-64. Download the matching official asset from:" >&2
    echo "https://github.com/official-stockfish/Stockfish/releases/tag/sf_19" >&2
    exit 1
fi

mkdir -p "${install_dir}"
temporary_dir="$(mktemp -d "${TMPDIR:-/tmp}/stockfish-19.XXXXXX")"
trap 'rm -rf -- "${temporary_dir}"' EXIT
curl --fail --location --retry 3 "${archive_url}" --output "${archive_path}"
printf '%s  %s\n' "${archive_sha256}" "${archive_path}" | sha256sum --check

tar --extract --gzip --file "${archive_path}" --directory "${temporary_dir}"
engine_path="$(find "${temporary_dir}" -type f \
    \( -name 'stockfish-linux-x86-64-universal' \
       -o -name 'stockfish-ubuntu-x86-64-avx2' \
       -o -name 'stockfish-ubuntu-x86-64' \) -print -quit)"
if [[ -z "${engine_path}" ]]; then
    echo "The official archive did not contain a supported Stockfish executable." >&2
    exit 1
fi

install -m 0755 "${engine_path}" "${install_dir}/stockfish"
rm -rf "${temporary_dir}"
rm "${archive_path}"
echo "Installed Stockfish 19 at ${install_dir}/stockfish"
