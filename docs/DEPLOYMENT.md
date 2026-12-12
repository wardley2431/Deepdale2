# Windows Docker deployment

Run Docker Desktop in Linux-container mode with Docker Compose v2. All commands below are PowerShell-friendly and assume the current directory is `deepdale2`.

## Configuration and startup

Copy `.env.example` to `.env`, replace both secret placeholders, and set the Windows host's LAN IP/DNS names in `DJANGO_ALLOWED_HOSTS`. `POSTGRES_DB`, `POSTGRES_USER`, and `POSTGRES_PASSWORD` configure the separate PostgreSQL container and Django's connection. PostgreSQL is not published on a host port. `MAX_UPLOAD_BYTES` limits each screenshot (example 10 MiB); files must decode as a single PNG/JPEG image and are re-encoded before storage. The service also enforces a pixel limit to reject oversized decoded images.

```powershell
Copy-Item .env.example .env
docker compose config --quiet
docker compose build
docker compose up -d
docker compose ps
docker compose logs --tail 100 db web
docker compose exec web python manage.py seed_catalogue
docker compose exec web python manage.py create_administrator --username admin
docker compose exec web python manage.py check
```

Use `docker compose config --quiet` instead of displaying the expanded configuration, which would include your environment secrets. Startup waits for `pg_isready`, applies Django migrations and collects local static files. Web health checks request `/health/`, which checks database connectivity without disclosing configuration. The web container runs as UID/GID 10001. Named media volumes inherit the prepared directory ownership. The default exposed application port is 8000.

Allow the chosen port in the Windows firewall only for the intended private LAN profile/subnet. Validate access from a second LAN computer using the configured host IP/DNS name. The application does not load assets from an Internet CDN and does not require an Internet route once images are present.

The initial Compose configuration has one web service with two Gunicorn workers and two threads each. Measure performance with representative uploads/reviews and approximately 60 concurrent sessions before operational rollout. Adjust `GUNICORN_WORKERS`, `GUNICORN_THREADS`, and host resources after measurement. Keep a single web service during schema migration; plan coordinated migrations before adding separate replicas.

## Target-host verification

Completed development validation on 2 October 2026: 93 Django tests passed using the SQLite test backend; migrations applied; Django checks and migration drift checks were clean. Production HTTPS settings passed `check --deploy` with zero issues, and WhiteNoise collected 134 static sources with 374 postprocessed outputs. Browser smoke tests covered 18 Administrator routes, trainee credential change, draft measurement entry, clipboard/file evidence, submission locking, pending review and concealed exam feedback. Desktop/tablet checks produced no JavaScript errors or external network requests. These checks do not replace the Docker/PostgreSQL checks below. The default HTTP configuration may emit Django's HTTPS/security-cookie deployment recommendations; the HTTPS configuration enables those protections explicitly.

Docker was unavailable in the implementation workspace; image build, Linux entrypoint execution, PostgreSQL migrations/locks and Compose startup remain unverified there. Before operational use, run these checks on the target or equivalent staging host:

For an offline installation with transferred images, replace `docker compose up -d --build` below with `docker compose up -d --no-build --pull never`. The remaining verification commands use the running containers and need no Internet access.

```powershell
docker compose config --quiet
docker compose up -d --build
docker compose ps
docker compose exec web python manage.py showmigrations
docker compose exec web python manage.py makemigrations --check --dry-run
docker compose exec web python manage.py test tests --noinput
Invoke-RestMethod http://localhost:8000/health/
```

Confirm both services are healthy. Verify the complete Administrator → credential PDF → forced trainee password change → Instructor Signal File/Task → screenshot paste/upload → submit → review → exam release workflow. Confirm unauthorized evidence URLs fail and Bootstrap loads while the host has no Internet route. Restart with `docker compose down` followed by `docker compose up -d`, then verify Course/Log/evidence persistence. Validate backup restoration before relying on the deployment for operational work.

## Offline image preparation

For source transfer where only plain text files are allowed, create **one complete text file**:

```powershell
python .\tools\Build-SingleFile.py
```

Send `output/transfer/DEEPDALE2_COMPLETE.txt`, then follow [the transfer guide](TRANSFER.md) to recreate the project with Python. The text file includes the complete readable source, templates, local assets, migrations, tests and instructions. It contains no Docker images or installed Python dependencies. If the destination only accepts text, those runtime requirements must already be available through its approved software installation process.

The following image-export procedure is for hosts whose approved transfer process permits Docker image files. It is separate from the plain text source transfer.

On an Internet-connected preparation machine with the same CPU architecture and Docker Linux-container environment:

```powershell
docker compose build --pull
docker pull postgres:17
docker image inspect deepdale2-web:1 postgres:17 --format '{{.RepoTags}} {{.Id}}'
docker save --output deepdale2-images.tar deepdale2-web:1 postgres:17
Get-FileHash deepdale2-images.tar -Algorithm SHA256
```

Where permitted, transfer the complete `deepdale2-images.tar` file and record its checksum using your approved closed-network transfer procedure. Recreate the source directory from the complete text file. Record the image IDs/checksum with the release. The example base-image tags follow their major release families; for a repeatable release retain the exported images and recorded IDs, or pin an approved digest before rebuilding.

On the offline Windows Docker host:

```powershell
Get-FileHash deepdale2-images.tar -Algorithm SHA256
docker load --input deepdale2-images.tar
Copy-Item .env.example .env
notepad .env
docker compose config --quiet
docker compose up -d --no-build --pull never
docker compose exec web python manage.py seed_catalogue
docker compose exec web python manage.py create_administrator --username admin
```

Compare the checksum before loading. The archive already contains the Python runtime/dependencies and PostgreSQL image. Avoid `build`, `pull` or `pip install` on the closed host. No Internet access is needed by the running application. Do not transfer a populated development database or sample credential outputs as part of production installation.

## HTTPS

The supplied default serves HTTP on the specified closed LAN. If HTTPS is required, put the web service behind a trusted TLS reverse proxy, configure the proxy's exact HTTPS hostname in `DJANGO_CSRF_TRUSTED_ORIGINS`, and set `DJANGO_HTTPS=1` and `DJANGO_TRUST_PROXY_HEADERS=1`. The latter explicitly trusts the proxy's `X-Forwarded-Proto: https` header. The proxy must overwrite forwarded headers, and direct web-container access must be restricted so clients cannot forge those headers. Secure cookies, HTTPS redirection and HSTS apply when HTTPS is enabled; `/health/` is exempt from redirection for the container's local HTTP health check. Verify the proxy setup and login from a LAN client before rollout. Certificate/proxy installation is outside this initial Compose foundation.

## Backup and recovery

Back up PostgreSQL and media together while web writes are stopped. Keep `.env` separately in protected host storage. The following example stores an archive in the existing private media volume so no extra backup utility image is required; export it immediately and delete that temporary archive from the source volume afterward.

```powershell
docker compose stop web
docker compose exec db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f /tmp/deepdale2.dump'
docker compose cp db:/tmp/deepdale2.dump ./deepdale2.dump
docker compose run --rm --no-deps --entrypoint sh web -c 'tar --exclude=./deepdale2-media.tar -cf /app/media/deepdale2-media.tar -C /app/media .'
docker compose cp web:/app/media/deepdale2-media.tar ./deepdale2-media.tar
docker compose run --rm --no-deps --entrypoint sh web -c 'rm /app/media/deepdale2-media.tar'
docker compose exec db rm /tmp/deepdale2.dump
docker compose start web
```

The stopped web container remains available for `docker compose cp`. Keep the exported dump, media archive, source release and `.env` in restricted backup storage; these contain personal operational records or secrets. Backup commands have not been executed in the implementation workspace.

Restore only to an empty staging/recovery installation with matching source and migrations, then verify before replacing a live deployment:

```powershell
docker compose up -d db
docker compose cp ./deepdale2.dump db:/tmp/deepdale2.dump
docker compose exec db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists /tmp/deepdale2.dump'
docker compose run --rm --no-deps --entrypoint sh web -c 'mkdir -p /app/media'
docker compose create web
docker compose cp ./deepdale2-media.tar web:/app/media/deepdale2-media.tar
docker compose run --rm --no-deps --entrypoint sh web -c 'tar -xf /app/media/deepdale2-media.tar -C /app/media && rm /app/media/deepdale2-media.tar'
docker compose up -d --no-build --pull never
docker compose exec web python manage.py check
```

Wait until PostgreSQL is healthy before restoring. Restore archives created by your own deployment process. Check media ownership remains UID/GID 10001 and verify several private evidence images after recovery. This procedure preserves current files; a live or non-empty replacement needs an explicit cleanup/restoration plan. It is intentionally not an automatic destructive script.

## Maintenance

```powershell
docker compose logs --tail 100 web db
docker compose restart web
docker compose down
docker compose up -d --no-build --pull never
```

Ordinary down/restart retains both volumes. **Do not use `docker compose down --volumes` unless you intend to erase the database and uploaded evidence.** Changing `POSTGRES_PASSWORD` in `.env` does not change the password inside an already initialized PostgreSQL volume; coordinate a database-role password change and restart the web service. Prepare future updated images on a connected machine, back up first, and transfer an approved release before migration.

Deletion in the application also physically removes screenshot files after transaction commit. Logs are operational assessment records, not permanent transcripts. Preserve official examination results in the designated external system and use backups for recovery requirements.
