import json
import tempfile
import unittest
from pathlib import Path
from geo_coverage_audit import audit, load_reference, read_json, render_text, InputError
from geo_coverage_audit.cli import main
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO

COUNTRIES = {"AA": "Fictional area A", "BB": "Fictional area B"}
SUB = {"AA-1": "Fictional region 1", "AA-2": "Fictional region 2"}

def feature(code, identifier, geo=None, prop="iso_a2", **extra):
    return {"type":"Feature","id":identifier,"properties":{prop:code,**extra},
            "geometry":geo if geo is not None else {"type":"Point","coordinates":[10,20]}}
def fc(*features):
    return {"type":"FeatureCollection","features":list(features)}
def kinds(report):
    return {x["kind"] for x in report["issues"]}

class AuditTests(unittest.TestCase):
    def test_clean_exact(self):
        r=audit(fc(feature("AA","a"),feature("BB","b")),COUNTRIES)
        self.assertEqual(r["error_count"],0);self.assertEqual(r["warning_count"],0)
        self.assertEqual(r["matched_codes"],["AA","BB"]);self.assertEqual(r["valid_numeric_positions"],2)
    def test_missing_unexpected_duplicate(self):
        r=audit(fc(feature("AA","same"),feature("AA","same"),feature("CC","different")),COUNTRIES)
        self.assertEqual(r["missing_codes"],["BB"]);self.assertEqual(r["unexpected_codes"],["CC"])
        self.assertEqual(r["duplicate_codes"],[{"code":"AA","feature_indices":[0,1]}])
        self.assertEqual(r["duplicate_ids"][0]["feature_indices"],[0,1])
        self.assertEqual(r["error_count"],4)
    def test_no_case_normalization_or_heuristic_name(self):
        r=audit(fc(feature("aa","a"),feature(" BB ","b")),COUNTRIES)
        self.assertEqual(r["matched_codes"],[]);self.assertIn("missing_or_invalid_code",kinds(r))
    def test_subdivision(self):
        a=feature("AA-1",1,prop="sub",parent="AA")
        b=feature("AA-2",2,prop="sub",parent="BB")
        r=audit(fc(a,b),COUNTRIES,subdivisions=SUB,code_property="sub",country_property="parent")
        self.assertEqual(r["mode"],"subdivision");self.assertEqual(r["error_count"],1)
        self.assertIn("parent_code_mismatch",kinds(r))
    def test_unknown_subdivision_parent(self):
        with self.assertRaises(InputError):audit(fc(),COUNTRIES,subdivisions={"CC-1":"not in catalogue"})
        r=audit(fc(feature("CC-1",1,prop="iso_3166_2")),COUNTRIES,subdivisions=SUB)
        self.assertIn("unknown_parent_country",kinds(r))
    def test_geometry_types(self):
        ring=[[0,0],[1,0],[1,1],[0,0]]
        shapes=[{"type":"Point","coordinates":[180,-90,10]},{"type":"MultiPoint","coordinates":[[0,0],[1,1]]},
                {"type":"LineString","coordinates":[[0,0],[1,1]]},{"type":"MultiLineString","coordinates":[[[0,0],[1,1]]]},
                {"type":"Polygon","coordinates":[ring]},{"type":"MultiPolygon","coordinates":[[ring]]},
                {"type":"GeometryCollection","geometries":[{"type":"Point","coordinates":[0,0]}]}]
        for i,g in enumerate(shapes):
            with self.subTest(g=g):self.assertEqual(audit(fc(feature("AA",i,g)),{"AA":"A"})["error_count"],0)
    def test_invalid_coordinates(self):
        shapes=[[181,0],[0,91],[True,20],[1],["1",2],[float("inf"),0],[float("nan"),0]]
        for coords in shapes:
            with self.subTest(coords=coords):self.assertGreater(audit(fc(feature("AA",1,{"type":"Point","coordinates":coords})),{"AA":"A"})["error_count"],0)
    def test_malformed_lines_and_rings(self):
        g={"type":"Polygon","coordinates":[[[0,0],[1,0],[1,1],[0,1]],[[0,0],[0,0],[0,0],[0,0]]]}
        r=audit(fc(feature("AA",1,g)),{"AA":"A"})
        self.assertIn("ring_not_closed",kinds(r));self.assertIn("ring_degenerate",kinds(r))
        r=audit(fc(feature("AA",1,{"type":"LineString","coordinates":[[0,0]]})),{"AA":"A"})
        self.assertIn("invalid_line",kinds(r))
    def test_invalid_structure(self):
        with self.assertRaises(InputError):audit({"type":"Point"},COUNTRIES)
        r=audit(fc(None,{"type":"Feature","properties":{}},{"type":"Feature","geometry":None,"properties":None}),COUNTRIES)
        self.assertTrue({"invalid_feature","missing_geometry","null_geometry","invalid_properties"}<=kinds(r))
    def test_null_feature_id_is_warning_but_custom_id_required(self):
        f=feature("AA",None);f["geometry"]=None
        r=audit(fc(f),{"AA":"A"});self.assertEqual(r["error_count"],0);self.assertEqual(r["warning_count"],2)
        self.assertEqual(audit(fc(f),{"AA":"A"},id_property="rid")["error_count"],1)
    def test_explicit_id_no_type_coercion(self):
        r=audit(fc(feature("AA",1),feature("BB","1")),COUNTRIES);self.assertEqual(r["duplicate_ids"],[])
        r=audit(fc(feature("AA",1),feature("BB",1.0)),COUNTRIES);self.assertEqual(len(r["duplicate_ids"]),1)
    def test_geometry_children_and_depth(self):
        g={"type":"GeometryCollection","geometries":[None]}
        self.assertIn("invalid_geometry",kinds(audit(fc(feature("AA",1,g)),{"AA":"A"})))
        for _ in range(34):g={"type":"GeometryCollection","geometries":[g]}
        self.assertIn("geometry_depth",kinds(audit(fc(feature("AA",1,g)),{"AA":"A"})))
    def test_legacy_crs(self):
        g=fc(feature("AA",1));g["crs"]={"type":"name"};self.assertIn("legacy_crs",kinds(audit(g,{"AA":"A"})))
    def test_truncation_counts_exact(self):
        r=audit(fc(*[feature("AA",i,{"type":"Point","coordinates":[200,0]}) for i in range(1001)]),{"AA":"A"})
        self.assertEqual(r["error_count"],1002);self.assertEqual(len(r["issues"]),1000);self.assertTrue(r["issues_truncated"])
    def test_deterministic_reference_order(self):
        g=fc(feature("AA",1))
        self.assertEqual(audit(g,COUNTRIES),audit(g,dict(reversed(list(COUNTRIES.items())))))
        self.assertIn("not topology",render_text(audit(g,COUNTRIES)))
    def test_nonfinite_and_duplicate_json_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"x.json"
            for s in ['{"id":1,"id":2}','{"x":NaN}', '{"x":Infinity}']:
                p.write_text(s)
                with self.assertRaises(InputError):read_json(p)
    def test_csv_and_iso_reference_load(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"x.csv";p.write_text("code,name\nAA,Fiction A\nBB,Fiction B\n")
            self.assertEqual(list(load_reference(p)),["AA","BB"])
            p.write_text("code,name\nAA,A\nAA,B\n")
            with self.assertRaises(InputError):load_reference(p)
            p.write_text("code,name\nAA,A,unexpected\n")
            with self.assertRaises(InputError):load_reference(p)
            p=Path(d)/"x.json";p.write_text(json.dumps({"3166-1":[{"alpha_2":"AA","name":"A"}]}))
            self.assertEqual(load_reference(p),{"AA":"A"})
            p.write_text(json.dumps({"3166-2":[{"code":"AA-1","name":"A-1"}]}))
            self.assertEqual(load_reference(p,subdivision=True),{"AA-1":"A-1"})
    def test_cli_exit_contract(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"g.json";c=Path(d)/"c.csv";c.write_text("code,name\nAA,Fiction A\n")
            p.write_text(json.dumps(fc(feature("AA",1))))
            args=[str(p),"--countries",str(c),"--format","json"]
            out=StringIO()
            with redirect_stdout(out):self.assertEqual(main(args),0)
            self.assertEqual(json.loads(out.getvalue())["matched_codes"],["AA"])
            p.write_text(json.dumps(fc(feature("AA",None))))
            with redirect_stdout(StringIO()):self.assertEqual(main(args+["--strict-warnings"]),1)
            p.write_text("{}")
            with redirect_stderr(StringIO()):self.assertEqual(main(args),2)
if __name__ == "__main__":unittest.main()
