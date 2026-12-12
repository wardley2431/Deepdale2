# WSG2 integration provenance

Source repository: https://github.com/wardley2431/WSG2

Files fetched through the GitHub connector:

- `server.py`: blob `a893ac8b21c5dafd6d4fc92b6d956b5aef488454`
- `static/app.js`: blob `3f1465a3ca8fb4ca11b21d0c6d01af821c2364c6`
- `static/index.html`: blob `52a4c2cfc22f016a5f8fd576f41416d6d17f3dfd`
- `static/styles.css`: blob `04614f08526c5b8ba2c8790e1fba78100e5e8a6f`

The standard-library waveform algorithms, deterministic payloads and impairments,
plot calculations, and PCM/WAV/CSV exports are retained. The standalone HTTP
server and expiring process dictionary are replaced with Django authentication,
CSRF-protected views, and persistent database capture rows. File download names
are neutral, and trainee access is checked through the current active Task.

Additional guards reject oversized generation workloads before allocation and
reject invalid payload modes and non-finite JSON numbers. The original sample
limit is retained. Stored PCM is shared across Django workers and survives
container restarts with the PostgreSQL volume.

`seed_wsg` inserts missing catalogue entries and mode mappings. Existing mappings,
conversion multipliers, deleted mapping rows, and edited measurement definitions
are preserved. Automatic defaults cover only deterministic source measurements;
unsupported signal characteristics are left for Instructor review. The actual
modulation rate uses sample rate divided by the rounded samples-per-symbol value.

WSG capture storage is included in database backups. A capture attached to a
Signal File is deleted when that Signal File is deliberately deleted. Generating
a capture does not create a Task or expose generator parameters to trainees.
