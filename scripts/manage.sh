#!/usr/bin/env bash
set -Eeuo pipefail
project=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
cd -- "$project"
if [[ $EUID != 0 ]]; then echo "Run with sudo on the deployment instance." >&2; exit 1; fi
if [[ "$project" == *'"'* || "$project" == *'%'* || "$project" == *$'\n'* || "$project" == *'\'* ]]; then
    echo "Use an installation path without quotes, percent signs, newlines or backslashes." >&2; exit 1
fi
umask 077
exec 9>"$project/.deploy.lock"
flock 9
compose=(docker compose)
local_image="hdu-campus-lost-found:local"
previous_image="hdu-campus-lost-found:rollback"

prepare() {
    install -d -m 0750 -o 10001 -g 10001 data backups
    if [[ ! -f .env ]]; then
        install -m 0640 -o root -g 10001 .env.example .env
        echo "Wrote .env. Fill in the deployment values before continuing." >&2
        exit 1
    fi
    chown root:10001 .env
    chmod 0640 .env
    "${compose[@]}" config --quiet
}
validate() {
    local domain
    domain=$("${compose[@]}" config --format json | python3 -c '
import json, re, sys
data = json.load(sys.stdin)
env = data["services"]["app"]["environment"]
domain = data["services"]["caddy"]["environment"]["DOMAIN"]
if not re.fullmatch(r"(?=.{4,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,63}", domain) or domain.endswith((".invalid", ".localhost", ".test", ".example")):
    sys.exit("Set DOMAIN to the public site hostname.")
if len(env.get("SECRET_KEY", "")) < 32:
    sys.exit("Set SECRET_KEY to at least 32 characters.")
if not env.get("ADMIN_USER") or not env.get("ADMIN_PASSWORD_HASH", "").startswith(("scrypt:", "pbkdf2:")):
    sys.exit("Set ADMIN_USER and a Werkzeug password hash.")
if env.get("SMTP_MODE") not in ("tls", "starttls"):
    sys.exit("Use SMTP_MODE=tls or starttls.")
smtp = [env.get(k) for k in ("SMTP_HOST","SMTP_FROM")]
if any(smtp) and not all(smtp):
    sys.exit("Set both SMTP_HOST and SMTP_FROM to enable email.")
if env.get("REQUIRE_CHAT_PROFILE") == "1" and not all(smtp):
    sys.exit("Configure SMTP before requiring verified email for chat.")
if bool(env.get("SMTP_USER")) != bool(env.get("SMTP_PASSWORD")):
    sys.exit("Set both SMTP_USER and SMTP_PASSWORD for authenticated SMTP.")
amap = [env.get(k) for k in ("AMAP_KEY","AMAP_SECURITY_CODE","AMAP_CENTER")]
if any(amap):
    try:
        lon, lat = map(float, amap[2].split(","))
        if not all(amap) or not -180 <= lon <= 180 or not -90 <= lat <= 90:
            raise ValueError
    except (ValueError, AttributeError):
        sys.exit("Set AMAP_KEY, AMAP_SECURITY_CODE and a valid AMAP_CENTER together.")
print(domain)
')
    if ! getent ahosts "$domain" >/dev/null; then
        echo "DNS does not resolve $domain." >&2
        return 1
    fi
}
run() { "${compose[@]}" run --rm --no-deps app python -m flask --app wsgi "$@"; }
start() {
    "${compose[@]}" up -d --no-build --wait --wait-timeout 105 && external_check
}
external_check() {
    local domain
    domain=$("${compose[@]}" config --format json | python3 -c 'import json,sys; print(json.load(sys.stdin)["services"]["caddy"]["environment"]["DOMAIN"])')
    curl --fail --silent --show-error --connect-timeout 5 --max-time 9 --retry 8 --retry-all-errors --retry-delay 5 \
        --resolve "$domain:443:127.0.0.1" "https://$domain/healthz"
}
make_backup() {
    run backup --config /run/campus/config.env "$@" | tr -d '\r' | tail -n 1
}
setup_timers() {
    local task schedule
    for task in cleanup backup; do
        schedule=hourly
        [[ $task == cleanup ]] || schedule=daily
        cat > "/etc/systemd/system/campus-$task.service" <<EOF
[Unit]
Description=Campus lost and found $task
Requires=docker.service
After=docker.service
[Service]
Type=oneshot
ExecStart=/bin/bash "$project/scripts/manage.sh" $task
EOF
        cat > "/etc/systemd/system/campus-$task.timer" <<EOF
[Unit]
Description=Run campus lost and found $task
[Timer]
OnCalendar=$schedule
Persistent=true
[Install]
WantedBy=timers.target
EOF
    done
    systemctl daemon-reload
    systemctl enable --now campus-cleanup.timer campus-backup.timer
}
valid_snapshot() {
    [[ "$1" =~ ^[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}$ && -f "backups/$1/config.env" ]]
}
restore_config() {
    install -m 0640 -o root -g 10001 "backups/$1/config.env" .env
}
restore_data() {
    run restore "$1" --offline
}
command=${1:-help}
case "$command" in
    init)
        prepare
        validate
        if [[ -n $("${compose[@]}" ps -q app) ]]; then
            external_check
            setup_timers
            exit 0
        fi
        "${compose[@]}" build app
        run migrate
        run cleanup
        start
        setup_timers
        ;;
    health)
        prepare
        "${compose[@]}" exec -T app python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/healthz',timeout=5).read().decode())"
        external_check
        ;;
    cleanup)
        prepare
        run cleanup
        ;;
    backup)
        prepare
        make_backup
        ;;
    update)
        prepare
        validate
        current=$("${compose[@]}" ps -q app)
        if [[ -z "$current" ]]; then echo "Run init before update." >&2; exit 1; fi
        docker tag "$(docker inspect --format '{{.Image}}' "$current")" "$previous_image"
        "${compose[@]}" build app
        "${compose[@]}" stop caddy app
        if ! snapshot=$(CAMPUS_IMAGE="$previous_image" make_backup) || ! valid_snapshot "$snapshot"; then
            echo "Pre-update backup failed. Restarting the existing image." >&2
            docker tag "$previous_image" "$local_image"
            start
            exit 1
        fi
        printf '%s\n' "$snapshot" > .rollback-snapshot
        if run migrate && run cleanup && start; then
            echo "Updated. Rollback snapshot: $snapshot"
        else
            echo "Update failed. Restoring $snapshot." >&2
            "${compose[@]}" stop caddy app
            docker tag "$previous_image" "$local_image"
            restore_config "$snapshot"
            restore_data "$snapshot"
            start
            exit 1
        fi
        ;;
    rollback|restore)
        prepare
        snapshot=${2:-}
        if [[ $command == rollback ]]; then snapshot=$(cat .rollback-snapshot); fi
        if [[ "${3:-}" != --yes ]] || ! valid_snapshot "$snapshot"; then
            echo "Usage: manage.sh restore SNAPSHOT --yes or manage.sh rollback -- --yes" >&2; exit 1
        fi
        run verify-backup "$snapshot"
        current=$("${compose[@]}" ps -aq app)
        current_image=$(docker inspect --format '{{.Image}}' "$current")
        "${compose[@]}" stop caddy app
        if ! safety=$(make_backup --preserve "$snapshot") || ! valid_snapshot "$safety"; then
            echo "Safety backup failed. Starting the existing release." >&2
            start
            exit 1
        fi
        if [[ $command == rollback ]]; then docker tag "$previous_image" "$local_image"; fi
        if restore_config "$snapshot" && restore_data "$snapshot" && start; then
            echo "Restored $snapshot. Pre-restore backup: $safety"
        else
            echo "Restore failed. Returning to pre-restore snapshot $safety." >&2
            "${compose[@]}" stop caddy app
            docker tag "$current_image" "$local_image"
            restore_config "$safety"
            restore_data "$safety"
            start
            exit 1
        fi
        ;;
    timers)
        prepare
        setup_timers
        ;;
    *)
        echo "Usage: bash scripts/manage.sh {init|health|cleanup|backup|update|timers|restore SNAPSHOT --yes|rollback -- --yes}"
        [[ $command == help ]]
        ;;
esac
