#!/bin/sh
# Downloads the public invoices and receipts used for testing (about 600 MB).
set -e
cd "$(dirname "$0")"
mkdir -p data
get() { [ -s "$2" ] || { curl -fL --retry 3 -sS -o "$2.part" "$1" && mv "$2.part" "$2"; }; }
get https://zenodo.org/api/records/8261508/files/FATURA.zip/content data/FATURA.zip
[ "$(md5 -q data/FATURA.zip 2>/dev/null || md5sum data/FATURA.zip | cut -d' ' -f1)" = a25c4f9292630f94774e0ca29d121e82 ] || { echo "FATURA.zip is damaged. Delete it and try again."; exit 1; }
get https://huggingface.co/datasets/naver-clova-ix/cord-v2/resolve/main/data/test-00000-of-00001-9c204eb3f4e11791.parquet data/cord_test.parquet
echo done
