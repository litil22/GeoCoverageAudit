# GeoCoverageAudit

An offline, dependency-free Python CLI and library for checking the geographic coverage and basic coordinate quality of a GeoJSON file against a reference catalogue you provide. This is useful before importing a country or subdivision layer into a dashboard, GIS workflow, or public-data catalogue. It never changes source files, guesses missing boundaries or queries the internet.

## Install locally

Python 3.10+:
```bash
python -m pip install .
geo-coverage-audit --help
```
No PyPI release is implied; install from this repository. The executable is `geo-coverage-audit`; `python -m geo_coverage_audit` is equivalent.

## Quick start

```bash
geo-coverage-audit examples/clean.geojson --countries examples/countries.csv
geo-coverage-audit examples/faulty.geojson --countries examples/countries.csv --format json > report.json
geo-coverage-audit examples/subdivisions.geojson --countries examples/countries.csv --subdivisions examples/subdivisions.csv --country-property parent
```

The example codes AA/BB/CC are deliberately fictional catalogue entries. No external boundary data is included.

| Exit code | Meaning |
|---:|---|
| 0 | No audit errors (warnings permitted unless strict mode) |
| 1 | Audit findings need review; report still emitted |
| 2 | Input or command error; no valid audit report |

Reference CSV must have exactly `code,name` as header. Country codes have two uppercase ASCII letters, subdivision codes follow uppercase country-prefix + hyphen + 1–3 alphanumeric characters. Membership is exact against the caller’s catalogue; syntax alone does not assert an ISO assignment. Alternatively supply an iso-codes-style JSON file with a `3166-1` array of objects containing `alpha_2`, `name`, or `3166-2` array with `code`, `name`. No bundled official catalogue: use an authorized local reference and document its vintage/licence separately.

Specify a different exact property with `--code-property` (default iso_a2 country mode, iso_3166_2 subdivision mode). `--id-property` makes that property required; without it optional GeoJSON Feature.id is checked and missing IDs produce warnings. Add `--strict-warnings` to treat warnings as audit failure. `--country-property` checks an explicit parent code against subdivision prefix; use only in subdivision mode.

## Library

```python
from geo_coverage_audit import audit, read_json, load_reference
result = audit(read_json("examples/clean.geojson"), load_reference("examples/countries.csv"))
assert result["error_count"] == 0
```

The report contains exact matched/missing/unexpected codes, repeated feature indices, repeated IDs preserving numeric vs string identity, geometry-type counts, finite numeric position count, bounded issue details, and exact total error/warning counts. JSON is versioned (`schema_version=1`) and deterministic for the same inputs and feature order. It contains no wall-clock timestamps or inferred measurements.

## Validation scope

Supports Point, MultiPoint, LineString, MultiLineString, Polygon, MultiPolygon and GeometryCollection. Checks finite numeric position array, longitude ±180 and latitude ±90, line lengths, ring length/closure/distinct positions, nesting limit, missing/unknown geometry, legacy explicit CRS member and malformed features. Null geometry and optional missing Feature.id are warnings. Empty coordinate groups are errors. Duplicate features carrying the same code are flagged for review, not automatically dissolved. Catalogue membership is exact, never case-normalized or inferred from names. Supplied subdivision parent must exist in the supplied country catalogue.

**Not a full geospatial validator:** no self-intersection, winding, hole placement, topology, CRS reprojection, geodesic area, geographic completeness or map accuracy verification. A code match does not establish a current administrative definition or sovereignty. Range checking assumes unprojected WGS84 per RFC 7946, and numeric positions are counted even if out of range; inspect issue totals. Split multipart records are flagged, not assumed incorrect; verify source conventions. Nothing is inferred about market demand, quantities or populations.

## Develop and test

```bash
python -m pip install -e .
python -m unittest discover -s tests -v
python -m pip wheel . --no-deps -w dist
```

The CLI reads at most 64 MiB per file and retains at most 1,000 issue details while maintaining exact totals. JSON parsing rejects duplicate keys and non-JSON infinities/NaN. Treat untrusted inputs as data, not executable instructions. See SECURITY.md for reporting.
