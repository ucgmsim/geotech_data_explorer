# Test fixtures

`curated.sql`, `site_context.sql` and `vs30_estimates.sql` hold the tables of
the three databases as `geotech_extract` v1.0.0 makes them. `tests/builders.py`
fills them with made-up records.

They were made with the script below, run from the checkout of
`geotech_extract` at tag `v1.0.0`, with `OUT` the absolute path of this folder.
Run it again when the app moves to another schema version.

```bash
cd <checkout of geotech_extract> && OUT="$OUT" .venv/bin/python - <<'PY'
import os
from pathlib import Path
from geotech_extract.db import schema, shape
from geotech_extract.vs30 import shape as vs30_shape

out = Path(os.environ["OUT"])
head = "-- The tables of {name} as geotech_extract v1.0.0 makes them (version {v}).\n-- Made by the command in README.md beside this file. Do not edit.\n\n"
made = {
    "curated": (schema.statements(shape.CURATED), schema.SCHEMA_VERSION),
    "site_context": (schema.statements(shape.SITE_CONTEXT), schema.SCHEMA_VERSION),
    "vs30_estimates": (
        schema._statements_of(vs30_shape.tables_of(vs30_shape.VS30_ESTIMATES), ()),
        vs30_shape.VERSION,
    ),
}
for name, (statements, version) in made.items():
    (out / f"{name}.sql").write_text(head.format(name=name + ".db", v=version) + "\n\n".join(statements) + "\n")
PY
```

`current_schema.sql` is the schema of the old single-file database; it goes
when the old tests do.
