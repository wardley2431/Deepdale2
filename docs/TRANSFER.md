# Transfer the complete project as one plain text file

Send `DEEPDALE2_COMPLETE.txt`. It is a complete, readable Python source file saved with the `.txt` extension. It contains the application code, templates, local Bootstrap assets and license, database migrations, tests, deployment files and documentation. Its source is written directly as text: there is no ZIP, compressed payload or base64-encoded archive.

Python recreates the original project structure from that text. The Django application itself retains its existing modules and behavior. This reduces the number of files to send to **one** while preserving the application's normal structure on the destination.

Passwords, real `.env` files, operational databases, screenshots, generated credentials, backups, Git history, caches and installed development dependencies are excluded. The transfer file is a source release, not an operational backup or a standalone Python/Docker runtime.

## Create the complete text file

From the source project's `deepdale2` directory, run with Python 3.12 or later:

```powershell
python .\tools\Build-SingleFile.py
```

The builder writes `output/transfer/DEEPDALE2_COMPLETE.txt` and prints its SHA256 checksum. Send that one complete text file using the destination's permitted transfer process. Keep the printed checksum with the release record. All source contents and per-file hashes are embedded in the text file; no additional manifest needs to be sent.

Regenerate the text file after making source changes so it contains the latest complete project. Review the generated text before transferring it. The builder and reconstruction code use only Python's standard library and do not install packages or make network requests.

## Check and recreate the project

On the destination, use Python 3.12 or later, installed on the host or available inside an existing Docker image as described below. Python runs this file directly even though its extension is `.txt`; renaming is unnecessary. Save the complete contents as a UTF-8 file, then run:

```powershell
Get-FileHash .\DEEPDALE2_COMPLETE.txt -Algorithm SHA256
python .\DEEPDALE2_COMPLETE.txt --list
python .\DEEPDALE2_COMPLETE.txt --destination 'C:\Deepdale2'
```

Compare the text file's SHA256 with the recorded preparation value. `--list` displays the embedded file paths without creating the project. The destination must be new: an existing file or directory is refused. Choose a different destination for a later release, preserving the installed `.env`, database and screenshots.

The reconstruction checks every embedded path and content hash before writing. It creates the source in a new staging directory and moves it into the requested destination only after all files are written. It does not run the application, create user accounts, install dependencies or modify an existing deployment.

Verify the reconstructed contents at any time:

```powershell
python .\DEEPDALE2_COMPLETE.txt --verify --destination 'C:\Deepdale2'
```

This checks the embedded source files against their hashes. New runtime files such as `.env` and uploaded screenshots are outside the source inventory and are retained.

If Docker is installed with Linux containers and `deepdale2-web:1` is already loaded, its Python runtime can recreate the project without installing Python on the host. Run this from the directory containing the transferred text file:

```powershell
$transferLocation = (Get-Location).Path
docker run --rm --pull never --user 0:0 --entrypoint python --mount "type=bind,source=$transferLocation,target=/transfer" deepdale2-web:1 /transfer/DEEPDALE2_COMPLETE.txt --destination /transfer/deepdale2
```

This creates `deepdale2/` in that directory. The entrypoint override runs only the reconstruction script. It leaves the application startup and database untouched. This Docker command requires target-host verification; Docker was unavailable in the development workspace.

## Run the application

The text file supplies **source only**. An offline destination also needs approved installations of the application's runtime and dependencies. It cannot obtain those from this text file.

For the supplied Docker deployment, Docker with Linux containers and Compose v2 must be installed, and both `deepdale2-web:1` and `postgres:17` must already be available as images matching this source release and the host CPU architecture. Follow `docs/DEPLOYMENT.md` for image preparation where the destination's transfer process permits image files. If it accepts only text, have the required images provisioned through its approved software installation process.

On a fresh offline host with the matching images already available:

```powershell
Set-Location 'C:\Deepdale2'
Copy-Item .env.example .env
notepad .env
docker compose config --quiet
docker compose up -d --no-build --pull never
docker compose exec web python manage.py seed_catalogue
docker compose exec web python manage.py create_administrator --username admin
```

Replace both secret placeholders in `.env` and configure the actual LAN IP/DNS names and host port before startup. The copy command is for a fresh installation; preserve the configured `.env` on an existing host. Complete the target-host verification and backup checks in `docs/DEPLOYMENT.md` before operational use. Docker and PostgreSQL execution could not be verified in the development workspace because Docker was unavailable.

On a connected development/preparation host, the ordinary build instructions in `README.md` can be used. The complete text file does not replace the operational backup of a live installation.
