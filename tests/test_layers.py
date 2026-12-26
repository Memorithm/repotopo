"""Static layer classification: never infer a flag's execution from its parent."""
import unittest
from repotopo import layers


class LayerClassification(unittest.TestCase):
    def test_public_api_optional_flag_test_and_unreached_are_distinct(self):
        names = {"a1": "produit", "a3": "api", "a4": "bin_hors_ci",
                 "a5": "test_ci", "a6": "orphelin"}
        raw = {"crates": {"demo": {"mods": {
            name: {"all_files": [f"src/{name}.rs"], "path": f"src/{name}.rs"} for name in names
        }}}, "docs": [{"path": "docs/a7.md"}], "workflows": []}
        data = {"targets": [{"id": "bin:demo:main", "kind": "bin", "name": "main",
                            "path": "src/main.rs", "files": ["src/main.rs"],
                            "flags": ["--a2", "--a2"], "status": "workflow"}],
                "nodes": [{"id": f"demo::{name}", "status": status} for name, status in names.items()]}
        r = layers.discover(raw, data, {"recent": {}, "last": {}})
        by = {v["id"]: v for v in r["layers"]}
        self.assertEqual({k:v["state"] for k,v in by.items()},
                         {"A1":"en_service", "A2":"lancable", "A3":"api",
                          "A4":"lancable", "A5":"tests", "A6":"non_atteint", "A7":"doc"})
        self.assertEqual(by["A2"]["flag_refs"], [{"target":"bin:demo:main", "flag":"--a2",
                                                  "target_status":"workflow"}])
        self.assertEqual(by["A3"]["activation_basis"],"public_api_external_use_unknown")
        self.assertIn("src/a1.rs",by["A1"]["files"])
        self.assertEqual(r["classification_schema"],"repotopo.layer-classification/v2")

    def test_actual_name_source_preserved_not_just_module_root(self):
        raw={"crates":{"demo":{"mods":{"helper":{"all_files":["src/helper/a8.tsx"],
                                                       "path":"src/helper/mod.rs"}}}},
             "docs":[{"path":"docs/a8.md"}],"workflows":[]}
        data={"nodes":[{"id":"demo::helper","status":"api"}],"targets":[]}
        r=layers.discover(raw,data,{"recent":{},"last":{}})
        self.assertEqual(r["layers"][0]["id"],"A8")
        self.assertEqual(r["layers"][0]["files"],["src/helper/a8.tsx"])
