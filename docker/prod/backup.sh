#!/bin/sh
# Backups (Stage 6.4): the database (pg_dump custom format) and the stored files, into /backups
# (var/backups on the laptop). Each dump is checked to be readable. Keeps 7 daily and 4 weekly
# (Sunday) backups.
#
# Scheduling (sprint 1, S1): the job used to compute the seconds until the next BACKUP_AT and
# sleep once. On this laptop Docker runs in a virtual machine that pauses while the laptop
# sleeps, and a paused machine's sleep does not count down: a "10 hour" sleep ended only after
# 10 hours awake, so backups ran at random times every 3-4 days, and a missed 02:30 was never
# made up. Now the wall clock is read every POLL_SECONDS, and a backup runs whenever the last
# success is older than the most recent BACKUP_AT ("anacron" style): after a resume it catches
# up within a minute. A failed attempt is retried after RETRY_MINUTES, not every poll.
#
#   sh /backup.sh            the scheduler (the container's entrypoint)
#   sh /backup.sh once       one backup now, then exit (docs/runbooks/production.md)
#   sh /backup.sh due        prints "yes" or "no": would the scheduler back up now?
#   sh /backup.sh health     exit 1 when the last backup failed or is older than MAX_AGE_HOURS
#
# NOW (seconds since the epoch) and BACKUPS (the folder) can be set to test the decisions.
set -eu
BACKUP_AT="${BACKUP_AT:-02:30}"
BACKUPS="${BACKUPS:-/backups}"
POLL_SECONDS="${POLL_SECONDS:-60}"
RETRY_MINUTES="${RETRY_MINUTES:-15}"
MAX_AGE_HOURS="${MAX_AGE_HOURS:-26}"

now() { echo "${NOW:-$(date +%s)}"; }

# Seconds since the epoch of a stamp file ("2026-11-14T02:30:00Z"), or 0 when there is none.
stamp_of() {
    if [ -s "$1" ]; then date -d "$(cat "$1")" +%s; else echo 0; fi
}

# The most recent BACKUP_AT (local time, TZ) at or before now.
last_slot() {
    n=$(now)
    today=$(date -d "@$n" +%Y-%m-%d)
    slot=$(date -d "$today $BACKUP_AT" +%s)
    if [ "$slot" -gt "$n" ]; then  # not yet today: yesterday's slot
        yesterday=$(date -d "@$((n - 86400))" +%Y-%m-%d)
        slot=$(date -d "$yesterday $BACKUP_AT" +%s)
    fi
    echo "$slot"
}

due() {
    n=$(now)
    ok=$(stamp_of "$BACKUPS/LAST_OK")
    attempt=$(stamp_of "$BACKUPS/LAST_ATTEMPT")
    if [ "$ok" -ge "$(last_slot)" ]; then echo no; return; fi
    if [ $((n - attempt)) -lt $((RETRY_MINUTES * 60)) ]; then echo no; return; fi
    echo yes
}

health() {
    if [ -f "$BACKUPS/LAST_ERROR" ]; then echo "last backup failed"; return 1; fi
    ok=$(stamp_of "$BACKUPS/LAST_OK")
    age=$(( $(now) - ok ))
    if [ "$age" -gt $((MAX_AGE_HOURS * 3600)) ]; then
        echo "last backup is $((age / 3600)) hours old (limit $MAX_AGE_HOURS)"
        return 1
    fi
    echo "last backup $((age / 3600)) hours ago"
}

one_backup() {
    date -u +%Y-%m-%dT%H:%M:%SZ > "$BACKUPS/LAST_ATTEMPT"
    stamp=$(date -u +%Y%m%dT%H%M%SZ)
    kind=daily
    [ "$(date +%u)" = "7" ] && kind=weekly
    dir="$BACKUPS/$kind-$stamp"
    mkdir -p "$dir.partial"
    if pg_dump -h db -U documind -d documind -Fc -f "$dir.partial/documind.dump" \
        && pg_restore --list "$dir.partial/documind.dump" > /dev/null \
        && tar -C /data -czf "$dir.partial/blobs.tar.gz" blobs; then
        mv "$dir.partial" "$dir"
        rm -f "$BACKUPS/LAST_ERROR"
        date -u +%Y-%m-%dT%H:%M:%SZ > "$BACKUPS/LAST_OK"
        echo "{\"msg\": \"backup done\", \"path\": \"$dir\"}"
    else
        rm -rf "$dir.partial"
        date -u +%Y-%m-%dT%H:%M:%SZ > "$BACKUPS/LAST_ERROR"
        echo "{\"msg\": \"backup FAILED\"}"
        return 1
    fi
    # Retention: the newest 7 daily and 4 weekly.
    ls -1d "$BACKUPS"/daily-* 2>/dev/null | sort -r | tail -n +8 | xargs -r rm -rf
    ls -1d "$BACKUPS"/weekly-* 2>/dev/null | sort -r | tail -n +5 | xargs -r rm -rf
}

case "${1:-}" in
    once) one_backup; exit $? ;;
    due) due; exit 0 ;;
    health) health; exit $? ;;
esac
while true; do
    if [ "$(due)" = "yes" ]; then one_backup || true; fi
    sleep "$POLL_SECONDS"
done
