"""Source contract only. This test is deliberately not an Unreal build."""
import ast
import json
from pathlib import Path
import unittest


class StudioNativeSource(unittest.TestCase):
    def test_native_descriptor_assets_and_manifest_contract(self):
        p = Path(__file__).resolve().parents[1] / "studio" / "RepoTopoStudio"
        project = json.loads((p / "RepoTopoStudio.uproject").read_text(encoding="utf-8"))
        self.assertEqual(project["EngineAssociation"], "5.9")
        asset_source = (p / "Scripts/generate_studio_assets.py").read_text(encoding="utf-8")
        ast.parse(asset_source)
        self.assertIn("unreal.PlayerStart", asset_source)
        self.assertIn("used_with_instanced_static_meshes", asset_source)
        cpp = (p / "Source/RepoTopoStudio/RepoTopoStudio.cpp").read_text(encoding="utf-8")
        for marker in ('RepoTopoManifestB64=', 'RepoTopoRevision=', 'repotopo.studio/v1',
                       'MaxPulses = 180', 'illustrative_static_references', 'UInstancedStaticMeshComponent',
                       'if (Edge.Kind != TEXT("proposal")) Drawable.Add(I)', 'RuntimeCount'):
            self.assertIn(marker, cpp)
        self.assertNotIn("FHttpModule", cpp)
        self.assertNotIn("CreateProc(", cpp)
