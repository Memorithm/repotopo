"""Packaging source contracts only; the engine is not available in standard CI."""
import os
from pathlib import Path
import unittest
from unittest import mock

from repotopo import cli


ROOT = Path(__file__).resolve().parents[1]
WINDOWS = ROOT / "packaging" / "windows"
STUDIO = ROOT / "studio" / "RepoTopoStudio" / "Source" / "RepoTopoStudio"


class UnrealBuilder(unittest.TestCase):
    def test_build_qualifies_real_runtime_before_installer_output(self):
        src = (WINDOWS / "build-unreal.ps1").read_text(encoding="utf-8")
        for marker in ("Build.version", "InstalledBuild.txt", "ExpectedSourceSha", "PreflightOnly",
                       "BuildCookRun", "REPOTOPO_STUDIO_EDITOR_ASSETS_READY", "Test-Amd64PE",
                       "REPOTOPO_STUDIO_SMOKE_OK", "Invoke-StudioSmoke", "repotopo-unreal.cmd",
                       "Runtime-Manifest", "studio-status", "verify-unreal-package.py"):
            self.assertIn(marker, src)
        self.assertLess(src.index("if ($PreflightOnly) { return }"), src.index("archive --format=zip"))
        self.assertLess(src.index("$packagedSmoke = Invoke-StudioSmoke"), src.index("& $inno"))
        self.assertLess(src.index("$installedSmoke = Invoke-StudioSmoke"), src.index("REPOTOPO_UNREAL_INSTALLER_READY"))
        self.assertLess(src.index("'Independent package verification'"), src.index("REPOTOPO_UNREAL_INSTALLER_READY"))
        self.assertIn("Uninstall isolated test copy", src)
        self.assertIn("Refusing to reuse a smoke log", src)
        self.assertNotIn("gh release create", src)
        self.assertNotIn("Invoke-WebRequest", src)
        self.assertNotIn("UnrealEditor.exe -install", src)

    def test_optional_edition_does_not_replace_classic(self):
        unreal = (WINDOWS / "repotopo-unreal.iss").read_text(encoding="utf-8")
        classic = (WINDOWS / "repotopo.iss").read_text(encoding="utf-8")
        self.assertIn("OutputBaseFilename=RepoTopo-Unreal", unreal)
        self.assertIn("OutputBaseFilename=RepoTopo-Setup", classic)
        self.assertIn(r"Programs\RepoTopo-Unreal", unreal)
        self.assertNotIn("[Registry]", unreal)
        self.assertNotIn("ValueName: \"Path\"", unreal)
        self.assertIn("skipifsilent", unreal)
        self.assertIn("RepoTopo-Unreal-window.cmd", unreal)
        self.assertNotEqual(next(x for x in unreal.splitlines() if x.startswith("AppId=")),
                            next(x for x in classic.splitlines() if x.startswith("AppId=")))

    def test_native_smoke_is_cooked_palette_gate_and_status_is_optional(self):
        cpp = (STUDIO / "RepoTopoStudio.cpp").read_text(encoding="utf-8")
        self.assertIn('FParse::Param(FCommandLine::Get(), TEXT("RepoTopoSmokeTest"))', cpp)
        self.assertIn("bReady && bPaletteReady && Nodes.Num() > 0 && Edges.Num() > 0", cpp)
        self.assertIn("REPOTOPO_STUDIO_SMOKE_FAILED", cpp)
        self.assertIn("FPlatformMisc::RequestExitWithStatus", cpp)
        with mock.patch.dict(os.environ, {"REPOTOPO_STUDIO_BINARY": ""}), mock.patch("builtins.print") as output:
            self.assertEqual(cli.main(["studio-status"]), 1)
            output.assert_called_once_with('{"available": false}')
