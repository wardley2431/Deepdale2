# Run DEEPDALE 2 on a Raspberry Pi

Use a Raspberry Pi 4 or 5 running **64-bit Raspberry Pi OS or Debian Bookworm/Trixie**, with Internet access for the initial Docker image build. The helper deliberately rejects 32-bit operating systems and unrecognized distributions. No Python installation is required on the Pi host: Python and application packages run inside Docker.

This is a LAN deployment of the same Django application, PostgreSQL database and private evidence storage. Training, Deepdale Live, Theory tests and WSG2 Signal Generator share the existing DEEPDALE login. Live state, generator mappings and generated captures are kept in PostgreSQL. This setup does not publish an Internet website or install a TLS proxy.

## 1. Prepare the Pi

Check the operating system:

```sh
uname -m
getconf LONG_BIT
dpkg --print-architecture
cat /etc/os-release
```

The first three results should be `aarch64`, `64`, and `arm64`. A 64-bit kernel with `armhf` userland is not supported. Install a 64-bit OS rather than trying to compile the Python dependencies for 32-bit ARM.

Install Git and OpenSSL if needed:

```sh
sudo apt update
sudo apt install -y git openssl
```

Install **Docker Engine and Docker Compose plugin v2.20 or newer** using [Docker's Debian installation instructions](https://docs.docker.com/engine/install/debian/). Docker explicitly directs 64-bit Raspberry Pi users to its Debian ARM64 packages; the separate [32-bit Raspberry Pi OS instructions](https://docs.docker.com/engine/install/raspberry-pi-os/) are for a different architecture. Use the Debian release codename reported by `/etc/os-release`, and skip installation if a functioning Docker Engine/Compose is already installed.

```sh
sudo systemctl enable --now docker
sudo docker compose version
sudo docker info
```

The `docker` group is optional; follow [Docker's post-install instructions](https://docs.docker.com/engine/install/linux-postinstall/) if you prefer to run Docker without `sudo`. Group membership grants powerful access to the host. Reconnect your SSH session after changing group membership.

## 2. Download the project and start it

Download and start the project with these commands.

```sh
git clone https://github.com/wardley2431/Deepdale2.git
cd Deepdale2
sh pi-setup.sh
```

If your account requires `sudo` to access Docker, use `sudo sh pi-setup.sh` instead. Use the same authorized mode for subsequent Docker commands. A `.env` created with `sudo` is root-owned and private; do not make it world-readable to work around that.

For an explicit LAN address or a different port on the **first** setup:

```sh
sh pi-setup.sh --host 192.168.1.50 --port 8000
```

Use your actual Pi address. The helper discovers the first local IPv4 address when `--host` is omitted, and also includes the Pi's hostname and `.local` hostname in allowed hosts. The command prints a LAN URL after startup. Reserve the Pi's address in DHCP, or update `DJANGO_ALLOWED_HOSTS` if its address changes.

The helper:

1. Verifies Linux, ARM64 userland, supported OS, Docker access, and Compose support.
2. Creates `.env` with `0600` permissions and cryptographically random Django/database secrets **only when no `.env` exists**. It never prints the secrets or replaces an existing file.
3. Validates Compose without displaying secrets, pulls/builds native images, and starts the two services with health-aware waiting.
4. Runs Django migrations, `seed_catalogue`, `seed_wsg`, and local static collection through the web entrypoint. Both seed commands are idempotent; no sample trainee passwords or default Administrator are created.
5. Checks Django and the local database-backed `/health/` endpoint, then prints the service state and web address.

Rerunning `sh pi-setup.sh` preserves `.env`, database and uploaded evidence. When `.env` already exists, change its host/port explicitly with an editor; passing `--host`/`--port` refuses to overwrite it. Existing example placeholders must be replaced before startup. The script does not install Docker, change host users/firewall settings, or remove containers/volumes.

## 3. Create the first Administrator and sign in

Run this interactive command in another terminal if needed:

```sh
docker compose exec web python manage.py create_administrator --username admin
```

Add `sudo` before `docker` if required. The command prompts for a password and confirmation without putting the password in command history or `.env`. It creates an application Administrator with no technical Django staff/superuser privileges. There is no built-in shared password and no public registration. Repeating this command for an existing username does not reset the account.

Open the URL printed by the helper, for example `http://192.168.1.50:8000/`, from another computer on the same LAN. Sign in and choose a tool from the launcher; Training, Deepdale Live, Theory tests and WSG2 links appear according to your account's role. Administrators can create Instructor and trainee accounts through Users. New temporary credentials trigger the existing first-login password change.

For emergency technical Django administration, use a separate account:

```sh
docker compose exec web python manage.py createsuperuser
```

Technical administration is at `/technical-admin/`. Normal administration uses the regular application pages.

## Configuration and persistence

The private `.env` file controls allowed hosts, the published port, secrets and worker settings. Defaults expose port 8000 on LAN interfaces, set `DEBUG=false`, and use two Gunicorn workers with two threads each as a Pi starting point. Validate performance with your actual course and number of users; no 60-user Pi load test has been performed.

`DEEPDALE_BIND_ADDRESS=0.0.0.0` allows LAN access. Set it to `127.0.0.1` when a local reverse proxy should be the only entry point. To change the port, edit `DEEPDALE_PORT`, then run `docker compose up -d`. Host-side Docker port publishing and the Pi/network firewall must permit the chosen connection. This setup does not modify firewall rules or create router port forwarding.

`SEED_CATALOGUE=1` and `SEED_WSG=1` enable the startup imports. These are the defaults. The MOD1 update installs the new comments and WSG2 mappings once, preserves saved task selections and keeps administrator changes on subsequent starts.

If you disabled automatic imports and want the MOD1 update, run both commands after the rebuild, in this order. Use `sudo` if required for Docker.

```sh
docker compose exec web python manage.py seed_catalogue
docker compose exec web python manage.py seed_wsg
```

Sign in with your existing administrator account and open **Options → Comment matrix** to check the assignments. Review blank references before creating new tasks from previously saved Signal Files. You can ignore the first-administrator prompt at the end of setup on an existing installation.

Compose maintains two named volumes:

| Volume | Contents |
| --- | --- |
| `postgres_data` | Courses, users, assessment Logs, Live state, generator mappings/captures and other database records |
| `screenshot_media` | Private uploaded screenshot evidence |

Ordinary `docker compose down`, reboot, rebuild, or restart preserves these volumes. Both containers restart automatically with Docker after reboot. Screenshots remain accessible only through the permission-checked application endpoint. Database port 5432 is not exposed on the Pi. Container logs rotate to limit their disk use.

Keep the checkout directory and Compose project name consistent during updates: Compose scopes named volumes by project name. **Do not run `docker compose down --volumes` or delete `.env` for a normal update.** Deleting volumes erases data; replacing an existing database password in `.env` does not change the password inside an initialized PostgreSQL volume. Keep protected backups of database, media and `.env`; the general backup/recovery procedure is in [DEPLOYMENT.md](DEPLOYMENT.md#backup-and-recovery).

For HTTPS, configure a trusted reverse proxy as described in [DEPLOYMENT.md](DEPLOYMENT.md#https). Enable `DJANGO_HTTPS=1` and `DJANGO_TRUST_PROXY_HEADERS=1` only with that proxy configured to overwrite forwarded headers and with direct backend access restricted. The local health endpoint remains exempt from HTTPS redirection for container checks.

## Checks, troubleshooting and updates

```sh
docker compose ps
docker compose logs --tail 100 db web
docker compose exec web python manage.py check
docker compose exec web python manage.py showmigrations
curl --fail http://127.0.0.1:8000/health/
```

Use the configured port for the host `curl` command. A healthy response is `{"status": "healthy"}`. Use `docker compose config --quiet` for configuration validation; avoid printing expanded configuration because it includes secrets.

If another computer cannot connect, check the Pi address, published port, LAN/firewall access, and `DJANGO_ALLOWED_HOSTS`. If startup is unhealthy, inspect the logs rather than deleting volumes. A missing WSG import asset, missing migration, invalid environment value, image download failure or exhausted disk can prevent startup. Correct the issue and rerun the helper.

Before updating, take and verify backups. Pull the approved source revision in this same checkout, then rebuild/restart:

```sh
git pull --ff-only
sh pi-setup.sh
docker compose ps
```

If Docker needs `sudo`, use `sudo sh pi-setup.sh` for setup and `sudo docker ...` for Docker checks. Run `git pull` as the checkout's owner. The helper pulls the PostgreSQL 17 image and configured Python base image before rebuilding, so setup/updates need Internet access. Compose selects the Pi's native architecture. The PostgreSQL image remains on major version 17; database major upgrades require a separate planned migration. For an ordinary restart with images already present and no Internet route, use `docker compose up -d --no-build --pull never`.

For automated checks, use an isolated staging installation with sufficient disk space:

```sh
docker compose exec web python manage.py makemigrations --check --dry-run
docker compose exec -e DJANGO_HTTPS=0 -e DJANGO_TRUST_PROXY_HEADERS=0 web python manage.py test tests --noinput
```

The Django test runner creates a separate temporary test database; use staging when validating a release. Also verify Administrator login, Training tasks, Live quiz PIN joining, WSG signal generation/review, theory submission and release, and private screenshot upload/retrieval from a LAN browser after installation or updates.

## ARM64 compatibility and verification limits

The [official Python image catalogue](https://github.com/docker-library/official-images/blob/master/library/python) lists ARM64 for `python:3.12-slim-bookworm`, and the [PostgreSQL image catalogue](https://github.com/docker-library/official-images/blob/master/library/postgres) lists ARM64 for PostgreSQL 17. No AMD64 platform is forced in Compose; native builds work for both Pi ARM64 and the existing AMD64 Docker environment.

The pinned [psycopg-binary 3.3.6](https://pypi.org/project/psycopg-binary/3.3.6/) and [Pillow 12.3.0](https://pypi.org/project/pillow/12.3.0/) releases publish CPython 3.12 manylinux ARM64 wheels. [ReportLab 4.4.9](https://pypi.org/project/reportlab/4.4.9/) publishes a platform-independent Python wheel. The Debian Bookworm base supplies compatible glibc; the image installs wheels only and fails clearly if an unsupported dependency/platform combination is introduced. Dependency installation occurs during image build, and normal browser operation still uses local assets without Internet services.

These image/package architecture checks are based on primary publisher metadata. The [ARM64 workflow](https://github.com/wardley2431/Deepdale2/actions/workflows/pi.yml) checks the Compose deployment on an ARM64 Linux runner. Physical Raspberry Pi hardware and classroom load still need local validation. Complete the installation and browser checks on the target Pi before relying on it for a class.
