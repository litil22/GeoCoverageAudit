"""Strict, deterministic structure/coordinate checks and exact declared-code matching."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
import csv
import io
import json
import math
from pathlib import Path
import re

MAX_BYTES = 64 * 1024 * 1024
MAX_ISSUES = 1000
COUNTRY_RE = re.compile(r"^[A-Z]{2}$")
SUBDIV_RE = re.compile(r"^[A-Z]{2}-[A-Z0-9]{1,3}$")


class InputError(ValueError):
    """Input cannot be audited safely or unambiguously."""


def _bytes(path: str | Path) -> bytes:
    try:
        with Path(path).open("rb") as stream:
            data = stream.read(MAX_BYTES + 1)
    except OSError as exc:
        raise InputError(f"Cannot read input: {exc}") from exc
    if len(data) > MAX_BYTES:
        raise InputError("Input exceeds the 64 MiB limit")
    return data


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InputError(f"Duplicate JSON member: {key!r}")
        result[key] = value
    return result


def _invalid_constant(value):
    raise InputError(f"Non-JSON numeric constant: {value}")


def read_json(path: str | Path):
    """Load limited UTF-8 JSON, rejecting duplicate members and non-JSON constants."""
    try:
        return json.loads(_bytes(path).decode("utf-8-sig"), object_pairs_hook=_unique_keys,
                          parse_constant=_invalid_constant)
    except InputError:
        raise
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise InputError(f"Invalid JSON: {exc}") from exc


def _reference(rows, subdivision: bool) -> dict[str, str]:
    if not isinstance(rows, list):
        raise InputError("Reference rows must be a list")
    pattern = SUBDIV_RE if subdivision else COUNTRY_RE
    result = {}
    for i, row in enumerate(rows, 1):
        if not isinstance(row, Mapping):
            raise InputError(f"Reference row {i}: expected mapping")
        code = row.get("code" if subdivision else "alpha_2", row.get("code"))
        name = row.get("name")
        if not isinstance(code, str) or not pattern.fullmatch(code):
            raise InputError(f"Reference row {i}: malformed code")
        if not isinstance(name, str) or not name.strip():
            raise InputError(f"Reference row {i}: missing name")
        if code in result:
            raise InputError(f"Reference row {i}: duplicate code {code}")
        result[code] = name
    if not result:
        raise InputError("Reference contains no entries")
    return dict(sorted(result.items()))


def load_reference(path: str | Path, *, subdivision: bool = False) -> dict[str, str]:
    """Accept UTF-8 CSV code,name or iso-codes style 3166-1/3166-2 JSON."""
    if Path(path).suffix.lower() == ".csv":
        try:
            reader = csv.DictReader(io.StringIO(_bytes(path).decode("utf-8-sig"), newline=""), strict=True)
            if reader.fieldnames != ["code", "name"]:
                raise InputError("Reference CSV header must be exactly code,name")
            rows = list(reader)
            if any(None in row for row in rows):
                raise InputError("Reference CSV row has extra fields")
        except (UnicodeError, csv.Error) as exc:
            raise InputError(f"Invalid reference CSV: {exc}") from exc
    else:
        value = read_json(path)
        key = "3166-2" if subdivision else "3166-1"
        if not isinstance(value, dict) or key not in value:
            raise InputError(f"Reference JSON must contain {key!r} array")
        rows = value[key]
    return _reference(rows, subdivision)


def _check_catalog(catalog: Mapping[str, str], subdivision: bool):
    if not isinstance(catalog, Mapping):
        raise InputError("Catalogue must be a code-to-name mapping")
    key = "code" if subdivision else "alpha_2"
    return _reference([{key: code, "name": name} for code, name in catalog.items()], subdivision)


def _number(x):
    # JSON bool is not a number. Very large Python ints must not overflow float conversion.
    return type(x) is int or (type(x) is float and math.isfinite(x))


class _Checks:
    def __init__(self):
        self.issues: list[dict] = []
        self.errors = self.warnings = 0
        self.positions = 0

    def add(self, kind, path, message, *, warning=False):
        if warning:
            self.warnings += 1
        else:
            self.errors += 1
        if len(self.issues) < MAX_ISSUES:
            self.issues.append({"severity": "warning" if warning else "error",
                                "kind": kind, "path": path, "message": message})

    def position(self, value, path):
        if not isinstance(value, list) or len(value) < 2 or not all(_number(v) for v in value):
            self.add("invalid_position", path, "Expected at least two finite numeric coordinates")
            return
        self.positions += 1
        if len(value) > 3:
            self.add("extra_ordinates", path, "More than three coordinate ordinates", warning=True)
        if not -180 <= value[0] <= 180 or not -90 <= value[1] <= 90:
            self.add("coordinate_range", path, "Longitude/latitude outside WGS84 limits")

    def line(self, value, path, *, ring=False):
        minimum = 4 if ring else 2
        if not isinstance(value, list) or len(value) < minimum:
            self.add("invalid_ring" if ring else "invalid_line", path, f"Expected at least {minimum} positions")
        if not isinstance(value, list):
            return
        for i, position in enumerate(value):
            self.position(position, f"{path}[{i}]")
        if ring and len(value) >= 4:
            if value[0] != value[-1]:
                self.add("ring_not_closed", path, "First and last positions differ")
            distinct = {tuple(v[:2]) for v in value if isinstance(v, list) and len(v) >= 2
                        and all(_number(q) for q in v[:2])}
            if len(distinct) < 3:
                self.add("ring_degenerate", path, "Fewer than three distinct horizontal positions")

    def group(self, value, path, member):
        if not isinstance(value, list) or not value:
            self.add("invalid_coordinate_group", path, "Expected a nonempty coordinate array")
            return
        for i, item in enumerate(value):
            member(item, f"{path}[{i}]")

    def geometry(self, g, path, *, depth=0):
        if depth > 32:
            self.add("geometry_depth", path, "GeometryCollection nesting exceeds 32 levels")
            return
        if g is None:
            self.add("null_geometry", path, "Feature has no geometry", warning=True)
            return
        if not isinstance(g, Mapping):
            self.add("invalid_geometry", path, "Geometry must be object or null")
            return
        kind = g.get("type")
        coord = g.get("coordinates")
        cp = path + ".coordinates"
        if "crs" in g:
            self.add("legacy_crs", path + ".crs", "Explicit CRS member; coordinates must be WGS84 for this audit")
        if kind == "GeometryCollection":
            if "coordinates" in g:
                self.add("invalid_geometry", path, "GeometryCollection must use geometries")
            children = g.get("geometries")
            if not isinstance(children, list):
                self.add("invalid_geometry", path + ".geometries", "Expected geometry array")
            else:
                if not children:
                    self.add("empty_geometry_collection", path, "No child geometries", warning=True)
                for i, child in enumerate(children):
                    if child is None:
                        self.add("invalid_geometry", f"{path}.geometries[{i}]", "Collection member cannot be null")
                    else:
                        self.geometry(child, f"{path}.geometries[{i}]", depth=depth + 1)
            return
        if "geometries" in g:
            self.add("invalid_geometry", path, "Only GeometryCollection may contain geometries")
        ring = lambda v, p: self.line(v, p, ring=True)
        polygon = lambda v, p: self.group(v, p, ring)
        if kind == "Point":
            self.position(coord, cp)
        elif kind == "MultiPoint":
            self.group(coord, cp, self.position)
        elif kind == "LineString":
            self.line(coord, cp)
        elif kind == "MultiLineString":
            self.group(coord, cp, self.line)
        elif kind == "Polygon":
            polygon(coord, cp)
        elif kind == "MultiPolygon":
            self.group(coord, cp, polygon)
        else:
            self.add("unknown_geometry_type", path, "Unrecognized GeoJSON geometry type")


def audit(geojson, countries: Mapping[str, str], *, subdivisions: Mapping[str, str] | None = None,
          code_property: str | None = None, id_property: str | None = None,
          country_property: str | None = None) -> dict:
    """Audit exact properties, all GeoJSON geometries and caller-defined reference membership."""
    country_ref = _check_catalog(countries, False)
    submode = subdivisions is not None
    expected = _check_catalog(subdivisions, True) if submode else country_ref
    if submode and any(code[:2] not in country_ref for code in expected):
        raise InputError("Subdivision reference contains a country absent from country reference")
    if country_property is not None and not submode:
        raise InputError("country_property is valid only in subdivision mode")
    field = code_property or ("iso_3166_2" if submode else "iso_a2")
    if not isinstance(geojson, Mapping) or geojson.get("type") != "FeatureCollection" or not isinstance(geojson.get("features"), list):
        raise InputError("Expected GeoJSON FeatureCollection with features array")
    checks = _Checks()
    if "crs" in geojson:
        checks.add("legacy_crs", "$.crs", "Explicit CRS member; coordinates must be WGS84 for this audit")
    by_code, by_id = defaultdict(list), defaultdict(list)
    geometries = defaultdict(int)
    for i, feature in enumerate(geojson["features"]):
        path = f"$.features[{i}]"
        if not isinstance(feature, Mapping) or feature.get("type") != "Feature":
            checks.add("invalid_feature", path, "Expected GeoJSON Feature")
            continue
        properties = feature.get("properties")
        if not isinstance(properties, Mapping):
            checks.add("invalid_properties", path + ".properties", "Expected properties object")
            properties = {}
        code = properties.get(field)
        pattern = SUBDIV_RE if submode else COUNTRY_RE
        if not isinstance(code, str) or not pattern.fullmatch(code):
            checks.add("missing_or_invalid_code", path + ".properties", f"Expected exact {field!r} code")
        else:
            by_code[code].append(i)
            if code not in expected:
                checks.add("unexpected_code", path + ".properties", f"Code {code} absent from supplied reference")
            if submode and code[:2] not in country_ref:
                checks.add("unknown_parent_country", path + ".properties", f"Parent {code[:2]} absent from country reference")
            if country_property is not None and properties.get(country_property) != code[:2]:
                checks.add("parent_code_mismatch", path + ".properties", "Explicit parent country disagrees with subdivision code prefix")
        identifier = properties.get(id_property) if id_property is not None else feature.get("id")
        if identifier is None:
            checks.add("missing_id", path, "No selected feature ID", warning=id_property is None)
        elif not (isinstance(identifier, str) and identifier.strip() or _number(identifier)):
            checks.add("invalid_id", path, "Feature ID must be nonempty string or finite number")
        else:
            # Numeric IDs compare exactly as numbers; strings remain a separate type.
            key = ("string", identifier) if isinstance(identifier, str) else ("number", identifier)
            by_id[key].append(i)
        if "geometry" not in feature:
            checks.add("missing_geometry", path, "Feature geometry member absent")
        else:
            g = feature["geometry"]
            if g is None:
                geometries["null"] += 1
            elif isinstance(g, Mapping) and isinstance(g.get("type"), str):
                geometries[g["type"]] += 1
            else:
                geometries["invalid"] += 1
            checks.geometry(g, path + ".geometry")
    missing = sorted(set(expected) - set(by_code))
    unexpected = sorted(set(by_code) - set(expected))
    duplicates = [{"code": code, "feature_indices": ids} for code, ids in sorted(by_code.items()) if len(ids)>1]
    duplicate_ids = [{"type": kind, "value": value, "feature_indices": ids}
                     for (kind, value), ids in sorted(by_id.items(), key=lambda pair: (pair[0][0], repr(pair[0][1]))) if len(ids)>1]
    for code in missing:
        checks.add("missing_reference_code", "$.features", f"No feature carries reference code {code}")
    for item in duplicates:
        checks.add("duplicate_code", "$.features", f"Repeated declared code {item['code']}")
    for item in duplicate_ids:
        checks.add("duplicate_id", "$.features", f"Repeated feature ID ({item['type']})")
    return {"schema_version":1,"mode":"subdivision" if submode else "country","code_property":field,
            "feature_count":len(geojson["features"]),"reference_count":len(expected),
            "matched_codes":sorted(set(expected)&set(by_code)),"missing_codes":missing,"unexpected_codes":unexpected,
            "duplicate_codes":duplicates,"duplicate_ids":duplicate_ids,"geometry_types":dict(sorted(geometries.items())),
            "valid_numeric_positions":checks.positions,"error_count":checks.errors,"warning_count":checks.warnings,
            "issues_truncated":checks.errors+checks.warnings>len(checks.issues),"issues":checks.issues,
            "limitations":"Exact declared-code and structural coordinate audit only; not topology, current boundaries, area completeness, or sovereignty."}


def render_text(report: Mapping) -> str:
    """Readable deterministic output, escaping control characters from input-derived fields."""
    quoted = lambda s: json.dumps(s, ensure_ascii=True)
    rows = [f"GeoCoverageAudit · {report['mode']} coverage",
            f"Features: {report['feature_count']} | Reference: {report['reference_count']} | Matched codes: {len(report['matched_codes'])}",
            f"Errors: {report['error_count']} | Warnings: {report['warning_count']}",
            "Missing codes: " + (", ".join(report["missing_codes"]) or "none"),
            "Unexpected codes: " + (", ".join(report["unexpected_codes"]) or "none"),
            f"Repeated codes: {len(report['duplicate_codes'])} | Repeated IDs: {len(report['duplicate_ids'])}",
            "Geometry types: " + quoted(report["geometry_types"]),
            f"Finite numeric positions: {report['valid_numeric_positions']}", ""]
    for issue in report["issues"]:
        rows.append(f"{issue['severity'].upper()} {issue['kind']} {issue['path']}: {quoted(issue['message'])}")
    if report["issues_truncated"]:
        rows.append("Issue details truncated; error and warning totals remain exact.")
    return "\n".join(rows + ["", report["limitations"], ""])
