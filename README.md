# DEEPDALE 2

Deepdale 2 is a self-hosted classroom training application. Sign in once and select a workspace.

| Workspace | What you can do |
| --- | --- |
| Training | Set practical tasks, record measurements, attach evidence, review logs and release results. |
| WSG2 | Generate and inspect a signal, download it and create a Training task with the measurements filled in. Instructors and administrators have access. |
| Deepdale Live | Host a saved or new quiz, join with a six-digit PIN and follow the leaderboard. |
| Theory tests | Build reusable tests, assign them to a course, save drafts, mark submissions automatically and release results. |

## Raspberry Pi trial

Use a Pi 4 or 5 with **64-bit Raspberry Pi OS or Debian Bookworm/Trixie**, Git, OpenSSL, Docker Engine and Docker Compose v2.20 or later. Follow the [Pi setup guide](docs/PI.md) to check your OS and install prerequisites. You need internet access for the first build.

```sh
git clone https://github.com/wardley2431/Deepdale2.git
cd Deepdale2
sudo sh pi-setup.sh
sudo docker compose exec web python manage.py create_administrator --username admin
```

Choose a unique password at the prompt. Open the LAN address printed by setup, sign in as `admin` and create a trial course and users. There is no default administrator or shared password. The new database starts with editable catalogue entries and WSG2 mappings. Existing accounts, quiz banks and class records from other installations are not imported.

This setup uses HTTP on the local network. Use test data and keep the Pi on a trusted LAN. Avoid forwarding its port to the internet. The [deployment guide](docs/DEPLOYMENT.md) covers HTTPS, backups and offline operation. The public repository contains source code. Keep your private `.env`, database, screenshots, recordings and credential PDFs off GitHub.

## From a generated signal to a task

1. Open **WSG2** as an instructor or administrator. Choose 2-FSK, M-FSK, M-PSK or Multitone and set the signal parameters.
2. Generate the capture, inspect its waveform and spectrum, then choose the option to create a task. Review and correct the suggested reference values.
3. Save the references, select a course and name the task. All common and modulation-specific comments start selected. Review any marked **Blank** before saving.
4. Learners can download the WAV or .16t from the active task and submit a log. The instructor's reference values and CSV are kept out of the learner download.

## Practical comments

Administrators can open **Options → Comment matrix** to see the active comments for each modulation. Select a row or column heading to edit the assignments. Use **Add comment** for a new measurement, set its unit, marks and tolerance, then choose the applicable modulations or mark it common. Check the trial tolerances before using scores for assessment.

- The initial catalogue covers OOK, FSK, MFSK, MFC, MSK, BPSK, QPSK, MTPSK and MTFSK. PSK and Multitone remain available for older tasks and other captures.
- OOK adds only ETD and modulation rate to the common comments. MFSK and MFC use **Shift**. MTFSK keeps the shared multitone comments and uses ETD, modulation rate, excursion and SMI.
- Signal durations use **ms**. Start and stop are UTC timestamps. In a manual Signal File, **Calculate missing values** fills gaps for review. For example, eight MFSK levels with a 20 ms ETD give 50 baud, three bits per baud and 150 bps.
- When creating a task, **Add all comments** selects every active comment. **Relevant comments** restores the defaults. Individual selections can be adjusted. Existing tasks keep their saved selections.
- A selected comment marked **Blank** expects an empty answer. A trainee who enters a value receives the configured penalty. Review older Signal Files for missing references before using them in new tasks. Comments outside the modulation's assignments always expect an empty answer when added to a new task.

## Running a theory test

In **Theory tests**, an instructor or administrator creates questions and combines them into an ordered test with marks and a pass threshold. Supported answers are single choice, select all, true or false, numbers with a tolerance and short text with accepted answers. Select-all requires the exact set. There is no manual marking.

Assign the test to a course. Each assignment keeps a copy of the test so later edits do not change existing assessments. Each learner can resume a draft and submit once. Submission locks the answers and calculates the mark immediately. The instructor releases results to learners when ready. Submissions received after a release need another release.

## Structure and data model

```text
deepdale2/
  accounts/       Custom User, ranks, group permissions, password workflows
  catalogue/      Modulations, measurement definitions, choices, scoring settings
  training/       Courses, Signal Files, Tasks, groups, Logs, private evidence
  live_quiz/      Live PIN quizzes, reusable question bank, scores and room state
  wsg/            Waveforms, downloads and task reference mappings
  theory/         Question bank, tests, assignments and automatic marking
  audit/          Durable action identities and before/after changes
  services/       Scoring, submission/release, credentials, deletion, uploads
  config/         PostgreSQL production settings; isolated SQLite test settings
  templates/      Server-rendered operational web interface
  static/         Local Bootstrap 5, application styles and clipboard JavaScript
  tests/          Independent scoring, workflow, security and deletion tests
  docs/           Setup, deployment, architecture and transfer guides
  Dockerfile
  docker-compose.yml
  requirements.txt
```

`User` uses Django groups named Trainee, Instructor and Administrator. An application Administrator is separate from a technical Django superuser. Users have a controlled Rank and one current/default Course. Instructors can access all Courses; their alignment preselects forms and Log filters. Moving a trainee preserves the Course recorded on their old Logs.

`MeasurementField` defines the field's type, unit, marks, tolerance, order and common/active status. `ModulationField` associates one field with multiple modulation types; `FieldChoice` defines optional choice values. `SignalValue` and `LogValue` use typed relational columns. Adding a modulation or field does not require a new Python model. Scoring uses the saved catalogue and task selections. Frequency's initial unit is blank pending domain confirmation.

`SignalFile` holds reference measurements, not the external training material. A `Task` defaults to relevant comments and can include the entire active catalogue. Unselected fields are hidden and ignored. Selected blank references mean the trainee should leave the answer blank. A `Log` is unique per trainee/Task. Submitted field results and evidence marks preserve a relational scoring snapshot.

## Windows and offline prerequisites

To send the complete application as **one plain text file**, use [the transfer guide](docs/TRANSFER.md). Run `python .\tools\Build-SingleFile.py` to create `output/transfer/DEEPDALE2_COMPLETE.txt`. The file contains readable source and recreates the project when run with Python on the destination. Credentials and runtime data are excluded. Dependencies or Docker images must already be available on an offline host.

- Docker Desktop with Linux containers and Docker Compose v2 on the Windows host.
- Permission to publish the selected host port to the local network.
- A connected preparation machine for the initial image build, or prebuilt images transferred from that machine.
- Git for source control. For direct development, Python 3.12 or later is also useful.

Local test settings use SQLite. Docker deployments use PostgreSQL.

## Start with Docker on Windows

In PowerShell, from this directory:

```powershell
Copy-Item .env.example .env
notepad .env
docker compose config --quiet
docker compose build
docker compose up -d
docker compose ps
docker compose logs --tail 100 web
docker compose exec web python manage.py create_administrator --username admin
docker compose exec web python manage.py check
```

Replace the example Django secret and database password with long random values. Set `DJANGO_ALLOWED_HOSTS` to `localhost,127.0.0.1` plus the Windows host's actual LAN IP address and/or DNS name. Do not include URL schemes or ports in allowed hosts. Set `DEEPDALE_PORT` if port 8000 is unsuitable. `.env` is ignored by Git and excluded from Docker builds. Keep it on the host and protect its access.

The web entrypoint applies migrations, seeds the catalogue and WSG2 mappings, and collects static assets. The application starts after PostgreSQL passes its health check. Gunicorn uses two workers with two threads each by default. Check performance on your own hardware before using it for a class.

Open `http://localhost:8000/` on the host or `http://<Windows-host-LAN-IP>:8000/` from another LAN computer. The basic configuration uses HTTP for the specified closed LAN. For HTTPS configuration and host validation, see [the deployment guide](docs/DEPLOYMENT.md).

The `create_administrator` command prompts for a password and creates an application Administrator without technical superuser/staff status. Sign in to the normal DEEPDALE interface to provision Courses and users. If an emergency technical superuser is needed, run `docker compose exec web python manage.py createsuperuser`; technical administration is at `/technical-admin/`. There is no public registration. Normal operational administration uses Courses, Users and Options rather than requiring Django Admin.

## Run a classroom quiz

1. Sign in with an Instructor or Administrator account and choose **Deepdale Live**. Build a quiz or load a saved lesson from the question bank. Select **Create Session** to get a six-digit PIN and a learner link.
2. Learners sign in with their existing DEEPDALE 2 accounts and choose **Deepdale Live**, then enter the PIN. The learner link prefills the PIN and goes to the same room. Names are taken from the signed-in accounts.
3. Start the quiz, let learners answer, then reveal the results and advance to the next question. Timing, scoring and leaderboards work within the live room. The host who created a room controls it.

Live uses the same application server, sign-in and PostgreSQL database as Training. No extra install or Internet connection is needed. Live scores stay in the quiz room and do not become Training Logs or exam marks. The standalone project's previously saved question bank or rooms are not automatically copied into DEEPDALE 2.

## First working assessment

1. The Administrator creates a Course and adds trainee rows. Saving creates the Course and accounts in one transaction and downloads one credential PDF page per trainee.
2. Print the PDF and distribute each page to its trainee. Temporary passwords exist in memory for the PDF; only password hashes are stored. The download is marked private/no-store.
3. Trainees log in and must change their temporary password before accessing Tasks. Administrator password resets create another printable page and force another change.
4. Create an Instructor user. The Instructor selects their default Course, creates a Signal File and fills its references. Leave intentionally irrelevant reference fields blank.
5. The Instructor creates a Task, selects the assessed fields, optionally labels one or two required screenshots, and chooses normal or Exam Mode.
6. A trainee saves a Draft Log, enters selected measurements, uploads PNG/JPEG evidence or pastes a Windows snip with Ctrl+V into a focused evidence area, then saves and confirms submission.
7. Automatic marks are available immediately for normal training. Required screenshots remain pending until an Instructor approves or rejects each image and optionally comments.
8. Exam feedback is concealed in trainee HTML until deliberate Instructor release. Grouped exams use the Assessment Group release action. Pending screenshot review blocks release.

An Administrator may reset a lost temporary password. The application cannot retrieve the original plaintext password later.

## Scoring and assessment policy

Decimal comparisons include both tolerance boundaries: reference 100 with ±5 accepts 95 through 105. Correct expected answers receive the configured marks; missing or incorrect expected answers receive zero without an extra penalty. Entering any value, including numeric zero, against a selected blank reference incurs the global irrelevant-field penalty. Such fields add no positive available marks. Penalties accumulate and reduce other marks; final awarded marks and percentage are capped at zero.

Fixed date/time answers compare UTC minutes. Recent-window scoring accepts the reference minute back through the configured duration in minutes, inclusive. An omitted duration permits only the reference minute. All operational times are displayed as Zulu; Django timezone support and UTC storage are enabled.

Submission captures expected/submitted values, display labels, type, unit, tolerance, field marks, penalties, screenshot marks, time rules, exam mode and pass threshold. Recalculation uses these snapshots rather than changed global values. A submitted Task's assessment structure is locked in the normal editing workflow; create another Task to change that assessment. Instructors may reopen normal submissions into the same Draft Log, retaining images and clearing previous scores/reviews. Exam submissions cannot be reopened.

Assessment Groups average Task percentages equally, irrespective of their raw marks. Missing submissions or pending evidence yield an incomplete/provisional group rather than a final average. The default pass threshold is 80%, inclusive. The latest submitted member Log's snapshotted pass threshold governs the completed group, so changing global settings does not rewrite its historical threshold. Later member submissions after a release require another deliberate release.

## Development/sample data

Generate examples only in an isolated development installation:

```powershell
docker compose exec -e DJANGO_DEBUG=1 web python manage.py seed_demo --development
```

The command requires both DEBUG and `--development`. It creates SCC Test Course, one Administrator, one Instructor and three trainees, the known catalogue, progressive FSK/PSK tasks, screenshot review examples, individual/grouped exams and mixed submitted answers. It prints newly generated development credentials once. Rerunning does not reset existing passwords. Do not seed examples into operational data or leave DEBUG enabled on the live web service.

## Tests and checks

The ARM64 workflow builds the Docker image, starts PostgreSQL, checks application health and runs the Django tests. A successful run does not establish capacity for a particular Pi or class size.

Run the database-backed suite in the PostgreSQL container environment:

```powershell
docker compose exec web python manage.py check
docker compose exec web python manage.py makemigrations --check --dry-run
docker compose exec -e DJANGO_HTTPS=0 -e DJANGO_TRUST_PROXY_HEADERS=0 web python manage.py test tests --noinput
```

The configured PostgreSQL role created by the standard image can create the temporary Django test database. The tests use temporary screenshot directories and clean up after themselves. Run them on a staging installation; do not use test settings to run the operational service.

For standalone Python development/testing:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:DJANGO_SETTINGS_MODULE = 'config.test_settings'
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py test tests --noinput
.\.venv\Scripts\python.exe manage.py check
```

`config.test_settings` explicitly selects SQLite and a development-only secret. It is a convenience for isolated tests, not the Docker or production configuration. The test runner creates and destroys its own test database. Production PostgreSQL row-lock/concurrency behavior still requires container verification. Local tests cover login/forced password change/reset, object privacy, dynamic field relationships, Draft/submission locks, scoring boundaries/snapshots, screenshots, exam/group release, credential atomicity, auditing and every requested destructive cascade.

## Offline assets and persistent data

Bootstrap 5.3.8 CSS/JavaScript and its MIT license are stored under `static/vendor/`. Application JavaScript is vanilla JS for clipboard paste and form rows. There are no CDN fonts, scripts or runtime Internet services. Dependencies are installed at image build time. Transfer both web and PostgreSQL images before starting on an offline host; see [offline image preparation](docs/DEPLOYMENT.md#offline-image-preparation).

The Compose named volumes `postgres_data` and `screenshot_media` persist database and image files. Ordinary `docker compose down` retains both. Screenshots are served through an authenticated object-permission view, with private/no-store responses. There is no public media URL mapping and WhiteNoise serves only collected static files. Take consistent backups of the database, media volume and host `.env`; recovery guidance is in [the deployment guide](docs/DEPLOYMENT.md#backup-and-recovery).

## Deliberate deletion behavior

- Only Administrators delete users or Courses. Deleting a trainee removes their Logs and screenshots. Deleting an Instructor removes their owned Tasks and those Tasks' Logs/screenshots.
- Instructors may delete any Task, removing its Logs/screenshots. Trainees cannot delete submitted Logs.
- Deleting a Course removes its trainees and Tasks with dependent Logs/screenshots. Aligned Instructor accounts survive with a cleared alignment. Historical Logs for a moved trainee follow their surviving trainee/Task; the historical Course reference is nullable.
- An Instructor cannot delete a Signal File used by any Task. An Administrator can explicitly confirm the cascade of its dependent Tasks, Logs and screenshots.
- Catalogue definitions used by operational records are protected. Deactivate them or remove references deliberately. Deleting an Assessment Group ungroups its Tasks and keeps them.
- Evidence files are physically deleted after a successful transaction commits. Operational score snapshots disappear with their Logs. Audit entries retain actor/object text, before/after data and useful cascade context after objects are removed.

Foreign keys use CASCADE for operational ownership; SET_NULL for useful surviving alignments, creators, reviewers and historical references; PROTECT for referenced Signal Files and catalogue definitions. Role-dependent Course/Signal File deletion is explicit service logic. Confirmation pages explain impacts. Deletion is irreversible without backup restoration. **`docker compose down --volumes` also destroys persistent storage.**
