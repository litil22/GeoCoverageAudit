"""Command-line entry point."""
import argparse
import json
import sys
from .audit import audit, load_reference, read_json, render_text, InputError


def main(argv=None):
    p = argparse.ArgumentParser(prog="geo-coverage-audit", description="Offline GeoJSON reference-coverage and coordinate audit")
    p.add_argument("geojson", help="GeoJSON FeatureCollection file")
    p.add_argument("--countries", required=True, help="Country reference CSV code,name or ISO-style JSON")
    p.add_argument("--subdivisions", help="Optional subdivision reference CSV code,name or ISO-style JSON; enables subdivision mode")
    p.add_argument("--code-property", help="Exact GeoJSON property containing code (defaults iso_a2 or iso_3166_2)")
    p.add_argument("--id-property", help="Exact property for required unique IDs (default optional Feature.id)")
    p.add_argument("--country-property", help="Optional exact parent-code property in subdivision mode")
    p.add_argument("--format", choices=("text", "json"), default="text")
    p.add_argument("--strict-warnings", action="store_true", help="Warnings also yield audit failure exit code")
    args = p.parse_args(argv)
    try:
        countries = load_reference(args.countries)
        subdivisions = load_reference(args.subdivisions, subdivision=True) if args.subdivisions else None
        report = audit(read_json(args.geojson), countries, subdivisions=subdivisions,
                       code_property=args.code_property, id_property=args.id_property, country_property=args.country_property)
    except InputError as exc:
        print(f"Input error: {json.dumps(str(exc), ensure_ascii=True)}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=True, sort_keys=True, indent=2) if args.format == "json" else render_text(report), end="\n" if args.format == "json" else "")
    return int(bool(report["error_count"] or args.strict_warnings and report["warning_count"]))


if __name__ == "__main__":
    raise SystemExit(main())
