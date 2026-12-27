#!/usr/bin/env bash
# Copies the run history (traces.db: spend, sessions, recorded answers) out of
# its container and keeps the last 30 copies on the host.
#
# The host pulls the copy; the container has no path to where copies live, so
# whoever takes over the container can empty the live file but not these. That
# is also why a copy with FEWER runs than the fullest one kept is saved but
# stops the pruning and fails the run, that night and every night after: an
# emptied history must not push the good copies out.
#
#   ASKRAG_BACKUP_DIR   where copies go (default ~/backups/askrag)
#   ASKRAG_BACKUP_KEEP  how many to keep (default 30)
#
# Restore: see "Backups" in deploy/README.md.
set -euo pipefail

repo=$(cd "$(dirname "$0")/.." && pwd)
dir=${ASKRAG_BACKUP_DIR:-$HOME/backups/askrag}
keep=${ASKRAG_BACKUP_KEEP:-30}
umask 077
mkdir -p "$dir"

new=$(mktemp "$dir/.incoming.XXXXXX")
trap 'rm -f "$new"' EXIT

# VACUUM INTO reads one consistent moment, so a turn being recorded right now
# cannot tear the copy, and it writes a plain single file (the live one is in
# WAL mode, spread over three). The copy leaves over stdout: the container's
# only writable place for it is its own /tmp, and it never sees $dir.
docker compose -f "$repo/deploy/compose.yml" exec -T api python -c '
import os, sqlite3, sys, tempfile
live = sqlite3.connect("file:%s?mode=ro" % os.environ["ASKRAG_TRACES_DB_PATH"], uri=True)
with tempfile.TemporaryDirectory() as tmp:
    live.execute("VACUUM INTO ?", (tmp + "/copy.db",))
    with open(tmp + "/copy.db", "rb") as f:
        sys.stdout.buffer.write(f.read())
' > "$new"

# Prints the number of runs, or fails: a truncated or corrupt copy never gets a
# backup's name. Takes a plain or a gzipped database.
count_runs() {
    python3 - "$1" <<'PY'
import gzip, sqlite3, sys
raw = open(sys.argv[1], "rb").read()
db = sqlite3.connect(":memory:")
db.deserialize(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)
if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
    sys.exit("the copy is corrupt")
print(db.execute("SELECT count(*) FROM runs").fetchone()[0])
PY
}

runs=$(count_runs "$new")
fullest=0
while read -r kept; do
    n=$(count_runs "$kept")
    if [ "$n" -gt "$fullest" ]; then fullest=$n; fi
done < <(find "$dir" -maxdepth 1 -name 'traces-*.db.gz')

out="$dir/traces-$(date -u +%Y%m%dT%H%M%SZ).db.gz"
gzip -c "$new" > "$out.part"
mv "$out.part" "$out"
echo "saved $out ($runs runs)"

if [ "$runs" -lt "$fullest" ]; then
    echo "WARNING: the history shrank from $fullest runs to $runs. Older copies are kept." >&2
    exit 1
fi

find "$dir" -maxdepth 1 -name 'traces-*.db.gz' | sort | head -n "-$keep" | while read -r old; do
    rm -f -- "$old"
    echo "pruned $old"
done
