#!/bin/sh
# Prepare this checkout only. Docker/OS installation is a separate host task.
set -eu

pi_fail() {
    printf 'DEEPDALE setup: %s\n' "$*" >&2
    exit 1
}

pi_help() {
    printf '%s\n' \
        'Usage: sh pi-setup.sh [--host PI_IP_OR_DNS_NAME] [--port PORT]' \
        'Requires 64-bit Raspberry Pi OS/Debian Bookworm or Trixie, Docker and Compose v2.' \
        'Creates a private .env only when absent, then builds and starts the application.' \
        'An existing .env is preserved. Options apply only when generating a new .env.'
}

pi_host=''
pi_port=8000
pi_options=0
while [ "$#" -gt 0 ]; do
    case "$1" in
        --host)
            [ "$#" -ge 2 ] || pi_fail '--host requires one IP address or DNS name.'
            pi_host=$2
            pi_options=1
            shift 2
            ;;
        --port)
            [ "$#" -ge 2 ] || pi_fail '--port requires a port number.'
            pi_port=$2
            pi_options=1
            shift 2
            ;;
        --help|-h) pi_help; exit 0 ;;
        *) pi_help >&2; pi_fail "Unknown argument: $1" ;;
    esac
done

[ "$(uname -s)" = 'Linux' ] || pi_fail 'Run this helper on the Raspberry Pi, using Linux.'
case "$(uname -m)" in
    aarch64|arm64) ;;
    *) pi_fail 'A 64-bit ARM OS is required. Install 64-bit Raspberry Pi OS on a Pi 4/5.' ;;
esac
[ "$(getconf LONG_BIT)" = '64' ] || pi_fail 'The userland is 32-bit; install a 64-bit OS.'
[ -r /etc/os-release ] || pi_fail 'Cannot identify this Linux distribution.'
. /etc/os-release
case "${ID:-}:${VERSION_CODENAME:-}" in
    debian:bookworm|debian:trixie|raspbian:bookworm|raspbian:trixie) ;;
    *) pi_fail 'This helper supports Raspberry Pi OS/Debian Bookworm or Trixie only. See docs/PI.md.' ;;
esac
command -v dpkg >/dev/null 2>&1 || pi_fail 'The Debian dpkg tool is required.'
[ "$(dpkg --print-architecture)" = 'arm64' ] || pi_fail 'The installed OS packages are not ARM64.'
command -v docker >/dev/null 2>&1 || pi_fail 'Install Docker Engine and the Compose plugin first; see docs/PI.md.'
pi_compose_version=$(docker compose version --short 2>/dev/null) || pi_fail 'Docker Compose v2 is required.'
pi_compose_version=${pi_compose_version#v}
pi_major=$(printf '%s' "$pi_compose_version" | cut -d. -f1)
pi_minor=$(printf '%s' "$pi_compose_version" | cut -d. -f2)
case "$pi_major:$pi_minor" in
    *[!0-9:]*|:*|*:) pi_fail 'Could not determine the Docker Compose version.' ;;
esac
if [ "$pi_major" -lt 2 ] || { [ "$pi_major" -eq 2 ] && [ "$pi_minor" -lt 20 ]; }; then
    pi_fail 'Docker Compose 2.20 or later is required for health-aware startup.'
fi
docker info >/dev/null 2>&1 || pi_fail 'Cannot access Docker. Start its service and use an authorized Docker user, or sudo sh pi-setup.sh.'

pi_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$pi_dir"
[ -f manage.py ] && [ -f docker-compose.yml ] || pi_fail 'Keep this helper beside manage.py and docker-compose.yml.'
case "$pi_port" in ''|*[!0-9]*) pi_fail 'Port must be a number from 1 to 65535.' ;; esac
[ "${#pi_port}" -le 5 ] || pi_fail 'Port must be a number from 1 to 65535.'
[ "$pi_port" -ge 1 ] && [ "$pi_port" -le 65535 ] || pi_fail 'Port must be from 1 to 65535.'

if [ -z "$pi_host" ]; then
    pi_host=$(hostname -I 2>/dev/null | awk '{for (i=1; i<=NF; i++) if ($i ~ /^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$/ && $i !~ /^127\./) {print $i; exit}}')
    [ -n "$pi_host" ] || pi_host="$(hostname -s).local"
fi
case "$pi_host" in ''|*[!A-Za-z0-9.-]*) pi_fail '--host must be a single IPv4 address or DNS name, without a scheme, slash or port.' ;; esac

if [ -e .env ] || [ -L .env ]; then
    [ -f .env ] && [ ! -L .env ] || pi_fail '.env must be a regular local file, not a symbolic link.'
    [ -r .env ] || pi_fail 'Cannot read the existing .env; use its owner or the same authorized sudo mode as before.'
    [ "$pi_options" -eq 0 ] || pi_fail 'An .env already exists. Edit it explicitly; --host and --port never overwrite it.'
    printf '%s\n' 'Keeping the existing .env and secrets unchanged.'
else
    command -v openssl >/dev/null 2>&1 || pi_fail 'Install openssl to generate first-run secrets.'
    pi_secret=$(openssl rand -hex 64)
    pi_db_password=$(openssl rand -hex 32)
    pi_hostname=$(hostname -s)
    case "$pi_hostname" in ''|*[!A-Za-z0-9.-]*) pi_hostname=raspberrypi ;; esac
    # Noclobber also prevents a simultaneous setup from replacing another .env.
    (
        umask 077
        set -C
        cat > .env <<EOF
DJANGO_SECRET_KEY=$pi_secret
DJANGO_DEBUG=false
DJANGO_ALLOWED_HOSTS=localhost,127.0.0.1,$pi_hostname,$pi_hostname.local,$pi_host
POSTGRES_DB=deepdale2
POSTGRES_USER=deepdale2
POSTGRES_PASSWORD=$pi_db_password
DEEPDALE_PORT=$pi_port
DEEPDALE_BIND_ADDRESS=0.0.0.0
MAX_UPLOAD_BYTES=10485760
GUNICORN_WORKERS=2
GUNICORN_THREADS=2
GUNICORN_TIMEOUT=60
SEED_CATALOGUE=1
SEED_WSG=1
DJANGO_HTTPS=0
DJANGO_TRUST_PROXY_HEADERS=0
DJANGO_CSRF_TRUSTED_ORIGINS=
EOF
    ) || pi_fail 'Could not create .env without replacing an existing file.'
    unset pi_secret pi_db_password
    printf '%s\n' 'Created a private .env with unique secrets and the Pi address.'
fi

if grep -Eq '^[[:space:]]*(DJANGO_SECRET_KEY|POSTGRES_PASSWORD|DJANGO_ALLOWED_HOSTS)=.*REPLACE_WITH' .env; then
    pi_fail 'The existing .env still contains example placeholders. Edit it and rerun; it has been preserved.'
fi

# Never display the expanded Compose configuration: it contains the secrets.
docker compose config --quiet
docker compose pull db
docker compose build --pull
docker compose up -d --wait --wait-timeout 300
docker compose exec -T web python manage.py check
docker compose exec -T web python -c "import urllib.request; print('Local health:', urllib.request.urlopen('http://127.0.0.1:8000/health/', timeout=5).status)"
docker compose ps
pi_mapping=$(docker compose port web 8000 | head -n 1)
pi_display_port=${pi_mapping##*:}
printf '\nOpen http://%s:%s/ from a computer on the same LAN.\n' "$pi_host" "$pi_display_port"
printf '%s\n' \
    'If the Pi address changed, add it to DJANGO_ALLOWED_HOSTS in .env and recreate web.' \
    'Create the first Administrator using an interactive password prompt:' \
    '  docker compose exec web python manage.py create_administrator --username admin' \
    'Use sudo for that command too if sudo was required for this helper.'
