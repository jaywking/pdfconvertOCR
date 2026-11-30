import importlib.util
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


MODULE_PATH = Path(__file__).resolve().parents[1] / "pdf_automation_v6.2.py"
SETUP_PATH = Path(__file__).resolve().parents[1] / "setup_installed_app.ps1"
BOOTSTRAP_PATH = SETUP_PATH.with_name("bootstrap.ps1")
INSTALLER_PATH = Path(__file__).resolve().parents[1] / "installer" / "PDFConvertOCR.iss"
METADATA_PATH = Path(__file__).resolve().parents[1] / "app_metadata.json"
POLICY_PATH = Path(__file__).resolve().parents[1] / "trusted-artifacts.json"
LOCK_PATH = Path(__file__).resolve().parents[1] / "requirements-lock.txt"
SPEC = importlib.util.spec_from_file_location("pdf_automation_v6_1_quality", MODULE_PATH)
app = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = app
SPEC.loader.exec_module(app)


TOOLS = app.RuntimeTools("gs", "ocrmypdf", "tesseract", "pngquant")


class OcrQualityTests(unittest.TestCase):
    def options(self, preset: str, languages=("eng",)):
        return app.ConversionOptions(app.QUALITY_PRESETS[preset], languages)

    def test_parses_installed_languages_and_excludes_orientation_data(self):
        output = 'List of available languages in "C:\\tessdata" (3):\neng\nfra\nosd\n'
        self.assertEqual(app.parse_tesseract_languages(output), ("eng", "fra"))

    def test_rejects_unavailable_language(self):
        with self.assertRaisesRegex(ValueError, "fra"):
            app.normalize_languages("eng+fra", ("eng",))

    def test_builds_expected_preset_commands_without_cleaning_flags(self):
        expectations = {
            "standard": ["--jpeg-quality", "40", "--output-type", "pdf", "--deskew"],
            "straighten-rotate": ["--jpeg-quality", "40", "--output-type", "pdf", "--deskew", "--rotate-pages"],
            "archival-pdfa": ["--jpeg-quality", "40", "--output-type", "pdfa", "--deskew"],
            "small-file": ["--jpeg-quality", "25", "--output-type", "pdf", "--deskew"],
        }
        forbidden = {"--clean", "--clean-final", "--remove-background", "--tesseract-downsample-large-images"}
        for preset, expected_flags in expectations.items():
            with self.subTest(preset=preset):
                command = app.build_ocr_command("input.pdf", "output.pdf", TOOLS, self.options(preset, ("eng", "fra")))
                self.assertEqual(command[:3], ["ocrmypdf", "-l", "eng+fra"])
                for flag in expected_flags:
                    self.assertIn(flag, command)
                self.assertTrue(forbidden.isdisjoint(command))

    def test_archival_preset_omits_page_numbers(self):
        self.assertFalse(self.options("archival-pdfa").preset.add_page_numbers)
        for preset in ("standard", "straighten-rotate", "small-file"):
            self.assertTrue(self.options(preset).preset.add_page_numbers)

    def test_cli_resolution_is_noninteractive_when_requested(self):
        with patch.object(app, "discover_tesseract_languages", return_value=("eng", "fra")), patch.object(app, "prompt_conversion_options") as prompt:
            options = app.resolve_conversion_options(TOOLS, "small-file", "eng+fra", show_prompt=False)
        self.assertEqual(options.preset.key, "small-file")
        self.assertEqual(options.languages, ("eng", "fra"))
        prompt.assert_not_called()

    def test_cancelled_prompt_returns_none_before_processing(self):
        with patch.object(app, "discover_tesseract_languages", return_value=("eng",)), patch.object(app, "prompt_conversion_options", return_value=None):
            options = app.resolve_conversion_options(TOOLS, None, None, show_prompt=True)
        self.assertIsNone(options)

    def test_packaged_runtime_includes_and_verifies_tkinter(self):
        setup_script = SETUP_PATH.read_text(encoding="utf-8")
        self.assertIn('"tcltk.msi"', setup_script)
        self.assertIn('& $PythonExe -I -c "import platform;', setup_script)
        self.assertIn('& $PythonExe -I -m pip install', setup_script)
        self.assertIn('& $PythonExe -I -c "import tkinter, pymupdf, ocrmypdf;', setup_script)
        self.assertIn("Assert-FileSha256 -Path $PythonInstaller", setup_script)
        self.assertIn("Remove-Item -LiteralPath $PythonDir -Recurse -Force", setup_script)
        self.assertIn('Start-Process -FilePath $WindowsInstaller', setup_script)
        self.assertIn('& $PythonExe -I -m ensurepip --upgrade', setup_script)

    def test_source_bootstrap_verifies_imports_in_isolated_mode(self):
        bootstrap_script = BOOTSTRAP_PATH.read_text(encoding="utf-8")
        self.assertIn('& $PythonExe -I -c "import pymupdf, ocrmypdf;', bootstrap_script)

    def test_installer_propagates_runtime_setup_failures(self):
        installer_script = INSTALLER_PATH.read_text(encoding="utf-8")
        self.assertIn("ResultCode <> 0", installer_script)
        self.assertIn("RuntimeSetupExitCode := ResultCode", installer_script)
        self.assertIn("function GetCustomSetupExitCode: Integer", installer_script)
        self.assertIn("RaiseException", installer_script)

    def test_installer_removes_all_old_vendor_trees_before_upgrade(self):
        installer_script = INSTALLER_PATH.read_text(encoding="utf-8")
        for component in ("python", "wheelhouse", "ghostscript", "tesseract", "pngquant"):
            self.assertIn(
                f'Type: filesandordirs; Name: "{{app}}\\vendor\\{component}"',
                installer_script,
            )

    def test_release_dependency_policy_is_pinned(self):
        metadata = json.loads(METADATA_PATH.read_text(encoding="utf-8"))
        policy = json.loads(POLICY_PATH.read_text(encoding="utf-8"))
        lock = LOCK_PATH.read_text(encoding="utf-8")

        self.assertEqual(metadata["appVersion"], "6.2.3")
        self.assertEqual(metadata["displayVersion"], "6.2.3")
        self.assertEqual(metadata["menuLabel"], "Convert to OCR (v6.2)")
        self.assertEqual(metadata["contextVerb"], "ConvertToOCRv6.2")
        self.assertEqual(policy["runtimes"]["ghostscript"]["version"], "10.08.0")
        self.assertEqual(policy["wheelhouse"]["fileCount"], 32)
        for package in (
            "ocrmypdf==17.13.0",
            "pikepdf==10.16.0",
            "fpdf2==2.8.9",
            "PyMuPDF==1.28.2",
        ):
            self.assertIn(package, lock)
        self.assertNotIn("pi-heif", lock)


if __name__ == "__main__":
    unittest.main()
