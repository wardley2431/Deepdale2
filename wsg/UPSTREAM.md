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

`seed_catalogue` installs the comment definitions. `seed_wsg` installs the four
generator mappings and adds new calculated sources once. Subsequent runs preserve
administrator changes, including removed bindings. Stock PSK and Multitone
destinations specialise according to the generated carrier settings, and
non-power-of-two MFSK resolves to MFC. A custom destination takes precedence.

Measurements use the actual rounded samples per symbol. ETD is 1000 times the
symbol length divided by the sample rate. The browser shows silence, fade,
duration and chart time in milliseconds. The existing generation API keeps
pre/post silence in seconds. New CSV previews use time_ms. Older stored CSVs
retain their original time_seconds column.

WSG capture storage is included in database backups. A capture attached to a
Signal File is deleted when that Signal File is deliberately deleted. Generating
a capture does not create a Task or expose generator parameters to trainees.
