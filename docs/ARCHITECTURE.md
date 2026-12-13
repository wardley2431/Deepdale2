# DEEPDALE 2 architecture

One Django service handles authentication and access control for all four workspaces.
The browser loads local assets. PostgreSQL stores application records and generated
captures. A private volume holds screenshots.

## Application boundaries

- **wsg** generates waveforms, stores captures and maps settings to reference fields.
- **theory** stores question banks, test definitions, frozen assignments, attempts and results.
- **live_quiz** holds classroom quizzes, PIN sessions, answers and leaderboards.

- `config`: environment settings, routing and WSGI.
- `accounts`: custom AbstractUser from the initial migration, controlled ranks,
  named group permissions, forced password change and operational account UI.
- `catalogue`: relational modulation/measurement definitions, predefined choices,
  shared applicability and the singleton scoring defaults.
- `training`: Courses, reusable Signal Files and typed references, Tasks and
  selected fields, Groups, draft/submitted Logs, typed answers and private evidence.
- `audit`: durable committed-action records retaining textual identities.
- `services`: reusable independent scoring, atomic submission/review/release,
  credential/PDF generation, image normalization and explicit destructive deletion.

The cross-app User/Course relationship is resolved in the initial migration set.
The custom user must be retained before any production database is initialized.
Application Administrators are regular users with group permissions. They are
distinct from Django superusers and are not granted technical-admin staff status.
Email remains the optional inherited AbstractUser field.

## Measurement catalogue

`MeasurementField` defines a stable key, label, type, optional unit, points,
tolerance, common flag, active status and ordering. `ModulationField` associates
one field with many modulations. `FieldChoice` provides relational choice values.
The MOD1 seed defines 33 comments, nine specific modulations and two fallback
modulations. Frequency starts with an empty unit pending domain confirmation.
Each catalogue import records its version in `CatalogueImport` in the same
transaction as its changes. Subsequent starts preserve administrator edits.
WSG2 chooses a specific modulation for recognised stock configurations and
keeps custom destinations. Its legacy configuration stores pre/post durations
in seconds. The interface and new CSV time columns use milliseconds.

`SignalValue` and `LogValue` use a common typed strategy with nullable Decimal and
timezone-aware datetime columns and a text column for text/choice data. No row or
an empty typed value represents an intentionally blank reference. `TaskField`
records the selection. Fields outside that relationship are hidden and ignored.
New tasks start with all active common and applicable comments. Adding an
unrelated comment sets `TaskField.expect_blank`, so a stale reference cannot
become the answer. Existing selections retain their previous scoring behaviour.
Existing field types cannot be changed through Options once referenced by data.
Reference/configuration rows are protected from accidental deletion when in use.

Signal Files hold reference measurements, not actual training materials. Their
creator survives as a nullable relation. Tasks reuse a Signal File and select
different subsets for progressive training. All Instructors manage all courses
and tasks. Their current Course alignment only establishes UI defaults.

## Submission and scoring

The database enforces one Log per trainee/Task. A Log preserves its historical
Course when a trainee is moved; submission derives the owner from authentication
and rechecks current Course and Task availability. Submitted responses are locked.
Only ordinary submissions may be reopened, retaining the same Log and screenshots.

At submission, each assessed field becomes a relational `FieldResult` retaining
key, name, data type, unit, reference answer, submitted answer, tolerance, available
marks, awarded marks, penalty, status and scoring rule. The Log snapshots global
penalty, screenshot points, pass threshold, exam flag and time configuration.
Evidence rows snapshot requirement labels and available marks. Recalculation after
manual evidence review reads these saved results; it never reads current defaults.

Numeric bounds are inclusive plus/minus Decimal tolerances. Correct expected
fields get full points; wrong/missing expected answers get zero with no penalty.
Blank references have zero available positive marks. Nonblank answers for them
deduct the configured positive penalty magnitude. Negative automatic subtotals are
retained for explanation; final awarded marks/percentage are clamped at zero.
If no positive marks are available, percentage is zero. Text and choice identifiers
are exact case-sensitive matches after surrounding whitespace trimming.

All operational dates are UTC and display as Zulu. Fixed datetime comparison
truncates both values to a minute. Recent scoring uses an explicit UTC reference
and an inclusive look-back interval expressed in integer minutes. An omitted
look-back means the reference minute only. A blank Signal reference retains the
irrelevant-field rule even on a recent-time Task.

Missing required screenshots remain explicit pending evidence rows. An Instructor
may reject a missing screenshot for zero marks, but may not approve it. Automatic
feedback appears immediately for normal Tasks; final results remain pending while
any screenshot is unreviewed. Approval awards the saved screenshot points;
rejection awards zero. Comments are audited and obey exam concealment.

Mutations lock and refresh their acting account before domain rows. Submission
locks only the Task and Log rows, not every joined Course/Signal/User row. Rare
destructive deletion and password-reset operations lock accounts in ascending ID
order before targets. This also accounts for audit actor foreign-key checks and
avoids reversing account/domain lock order. PostgreSQL concurrency still requires
execution on the target backend; SQLite tests cannot verify row-lock behavior.

Group results average final Task percentages equally, including inactive member
Tasks; every member must have a submitted, fully reviewed Log for a final average.
The latest submitted member Log's saved pass threshold governs the group. This
policy avoids silently applying later global changes to an existing result.
Assessment configuration is locked through the UI after submitted Logs exist;
different assessment definitions require a new Task.

Exam feedback is excluded from trainee response templates until deliberate release.
Grouped exams release together. Any pending evidence in the relevant submitted
Logs blocks the release transaction. A later submission does not inherit an earlier
release; an Instructor must deliberately release it again.

## Credentials and evidence

Course/trainee provisioning is one transaction. Each account receives a unique
random temporary password, stored only as Django's password hash. PDF creation
occurs before the transaction commits so generation failure rolls back provisioning.
Plaintext exists only in transient process/PDF response memory and the downloaded
printout. Credentials cannot be downloaded again; reset regenerates them. PDF
responses have private/no-store headers. The first login is restricted by middleware
to password change and logout. Password resets invalidate existing Django sessions
through the changed password hash.

Images accept decoded PNG/JPEG only, enforce byte/pixel limits, reject animation
and decompression bombs, and are re-encoded to strip arbitrary payload/metadata.
Random server filenames go into the private media Docker volume. No public media
route exists. Authenticated streaming checks owner or Instructor submitted access;
Administrators can inspect operational drafts as necessary. CSRF applies to changes.
Clipboard JavaScript populates the normal upload field; server validation is identical.
Removal/cascade cleanup executes after database commit to protect rollback semantics.

## Deletion and audit

The deletion service explicitly checks authority and records impacts in a transaction.
User deletion cascades their Logs and created Tasks; Task deletion cascades Logs;
Log deletion cascades values, snapshots and evidence. Course deletion explicitly
deletes its trainee accounts then cascades its Tasks. Instructor Course alignments
use SET_NULL and remain intact. Signal-to-Task is PROTECT: an Instructor cannot
delete a used Signal File; an Administrator explicitly deletes dependent Tasks first
after the confirmation page warns of loss. Group deletion ungroups surviving Tasks.
Rank and nullable audit/creator/reviewer links use SET_NULL. Field/catalogue references
use PROTECT where historical/reference data would otherwise become ambiguous.

Audit before/after JSON is used for human-readable diffs only, never measurement
storage or scoring. Audit entries retain actor/object names and IDs after deletion;
sensitive password fields are removed. Settings Audit filters configuration changes.
Deletion does not preserve a separate transcript or deleted score repository.

## Expensive decisions and limits

The initial custom User, stable field keys/types, typed values, one-Log constraint,
relational snapshots and destructive relationships are the important foundation
choices. Additional field definitions/modulations need configuration, not migrations.
New data types or scoring methods may need a focused service extension.

Production always uses PostgreSQL. `config.test_settings` explicitly uses SQLite
for local checks/demos, never a silent deployment fallback. Local tests cannot prove
PostgreSQL concurrency or container volume ownership; Docker/PostgreSQL deployment
must be verified on the target machine. Gunicorn/WhiteNoise and PostgreSQL are
containerized, with persistent database/media volumes and no runtime Internet calls.
Offline deployment requires exporting prebuilt images from a connected preparation
machine; the closed network cannot build missing base images or dependencies.

Next work should verify the supplied containers on Windows Docker, exercise two
simultaneous submission/release sessions against PostgreSQL, and then validate the
remaining units/time-scoring conventions with instructors before extending the
catalogue. No analytics, permanent results repository or external integration is added.
