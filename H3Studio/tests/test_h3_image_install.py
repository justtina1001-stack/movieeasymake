"""Installer preserves shared encoders, existing files and resumable downloads."""
import hashlib
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import setup_h3_image as installer


class H3ImageInstallTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.engine = self.root / "engine"
        self.engine.mkdir()
        (self.engine / "main.py").write_text("# unchanged engine\n", encoding="utf-8")
        (self.engine / "comfyui_version.py").write_text('__version__ = "0.45.0"\n', encoding="utf-8")
        self.staging = self.root / "staging"
        self.payloads = {"image.safetensors": b"image weights", "nvfp4.safetensors": b"shared encoder",
                         "int8.safetensors": b"alternate shared encoder", "vae.safetensors": b"image decoder"}
        def row(directory, filename):
            body = self.payloads[filename]
            return directory, filename, len(body), hashlib.sha256(body).hexdigest()
        self.unet = row("diffusion_models", "image.safetensors")
        self.nvfp4 = row("text_encoders", "nvfp4.safetensors")
        self.int8 = row("text_encoders", "int8.safetensors")
        self.vae = row("vae", "vae.safetensors")
        self.models = self.unet, self.nvfp4, self.vae
        self.candidates = self.nvfp4, self.int8

    def put(self, base, model, body=None):
        path = base / model[0] / model[1]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(self.payloads[model[1]] if body is None else body)
        return path

    def fetch(self, staging, model):
        return self.put(staging, model)

    def install(self, downloader=None, **kwargs):
        return installer.install_models(self.engine, self.staging, model_files=self.models,
                                        encoder_candidates=self.candidates,
                                        downloader=downloader or Mock(side_effect=self.fetch), **kwargs)

    def target(self, model):
        return self.engine / "models" / model[0] / model[1]

    def test_old_engine_is_rejected_before_model_or_network_changes(self):
        (self.engine / "comfyui_version.py").write_text('__version__ = "0.44.9"\n', encoding="utf-8")
        download = Mock()
        with self.assertRaisesRegex(RuntimeError, "0.45.0"):
            self.install(download)
        download.assert_not_called()
        self.assertFalse((self.engine / "models").exists())

    def test_engine_version_is_read_as_data_not_executed(self):
        marker = self.root / "unexpected-side-effect"
        (self.engine / "comfyui_version.py").write_text(
            f'__version__ = "0.45.0"\nraise RuntimeError("not executable")\n', encoding="utf-8")
        self.install()
        self.assertFalse(marker.exists())
        self.assertIn('raise RuntimeError', (self.engine / "comfyui_version.py").read_text())

    def test_complete_install_is_verified_without_network_space_demand_or_mutation(self):
        times = {}
        for model in self.models:
            path = self.put(self.engine / "models", model)
            times[path] = path.stat().st_mtime_ns
        download = Mock()
        with patch.object(installer.shutil, "disk_usage", side_effect=AssertionError("unneeded disk demand")):
            result = self.install(download)
        download.assert_not_called()
        self.assertTrue(all(row["verified_existing"] and not row["installed"] for row in result["files"]))
        self.assertEqual(times, {path: path.stat().st_mtime_ns for path in times})
        self.assertFalse(result["core_updated"])
        self.assertFalse(result["packages_updated"])

    def test_existing_int8_encoder_replaces_missing_preferred_download(self):
        existing = self.put(self.engine / "models", self.int8)
        download = Mock(side_effect=self.fetch)
        result = self.install(download)
        self.assertEqual(result["encoder"], self.int8[1])
        self.assertEqual([call.args[1] for call in download.call_args_list], [self.unet, self.vae])
        self.assertFalse(self.target(self.nvfp4).exists())
        self.assertEqual(existing.read_bytes(), self.payloads[self.int8[1]])

    def test_new_install_downloads_only_preferred_encoder_and_keeps_engine_bytes(self):
        before = {name: (self.engine / name).read_bytes() for name in ["main.py", "comfyui_version.py"]}
        download = Mock(side_effect=self.fetch)
        result = self.install(download)
        self.assertEqual([call.args[1] for call in download.call_args_list], list(self.models))
        self.assertEqual(result["encoder"], self.nvfp4[1])
        self.assertFalse(self.target(self.int8).exists())
        self.assertEqual(before, {name: (self.engine / name).read_bytes() for name in before})

    def test_mismatched_preferred_encoder_does_not_silently_fall_back(self):
        bad = self.put(self.engine / "models", self.nvfp4, b"x" * self.nvfp4[2])
        self.put(self.engine / "models", self.int8)
        download = Mock()
        with self.assertRaisesRegex(RuntimeError, "SHA256"):
            self.install(download)
        download.assert_not_called()
        self.assertEqual(bad.read_bytes(), b"x" * self.nvfp4[2])
        self.assertFalse(self.target(self.unet).exists())

    def test_valid_staging_resumes_without_redownloading(self):
        staged = [self.put(self.staging, model) for model in self.models]
        download = Mock()
        result = self.install(download)
        download.assert_not_called()
        self.assertTrue(all(row["installed"] for row in result["files"]))
        self.assertTrue(all(not path.exists() for path in staged))

    def test_invalid_completed_download_is_retained_without_publication(self):
        def bad_download(staging, model):
            return self.put(staging, model, b"x" * model[2])
        with self.assertRaisesRegex(RuntimeError, "SHA256"):
            self.install(Mock(side_effect=bad_download))
        self.assertFalse(self.target(self.unet).exists())
        self.assertTrue((self.staging / self.unet[0] / self.unet[1]).exists())

    def test_network_interruption_preserves_incomplete_bytes(self):
        partial = self.staging / ".cache/incomplete"
        def interrupted(staging, model):
            partial.parent.mkdir(parents=True)
            partial.write_bytes(b"partial")
            raise RuntimeError("temporary interruption")
        with self.assertRaises(RuntimeError):
            self.install(Mock(side_effect=interrupted))
        self.assertEqual(partial.read_bytes(), b"partial")
        self.assertFalse(self.target(self.unet).exists())

    def test_download_outside_staging_is_rejected_and_preserved(self):
        outside = self.put(self.root / "outside", self.unet)
        with self.assertRaisesRegex(RuntimeError, "outside"):
            self.install(Mock(return_value=outside))
        self.assertTrue(outside.exists())
        self.assertFalse(self.target(self.unet).exists())

    def test_incomplete_offline_bundle_fails_before_any_staged_publication(self):
        staged = self.put(self.staging, self.unet)
        source = self.root / "offline"
        self.put(source, self.nvfp4)
        download = Mock()
        with self.assertRaises(RuntimeError):
            self.install(download, source_dir=source)
        download.assert_not_called()
        self.assertTrue(staged.exists())
        self.assertFalse(self.target(self.unet).exists())

    def test_valid_offline_bundle_keeps_sources_and_avoids_network(self):
        source = self.root / "offline"
        paths = [self.put(source, model) for model in self.models]
        download = Mock()
        self.install(download, source_dir=source)
        download.assert_not_called()
        self.assertTrue(all(path.exists() for path in paths))
        self.assertTrue(all(self.target(model).exists() for model in self.models))

    def test_insufficient_disk_space_is_checked_before_network(self):
        download = Mock()
        with patch.object(installer.shutil, "disk_usage", return_value=SimpleNamespace(free=1)):
            with self.assertRaisesRegex(RuntimeError, "Not enough free disk"):
                self.install(download)
        download.assert_not_called()

    def test_staging_parent_cannot_redirect_publication_to_another_directory(self):
        staged = self.staging / self.unet[0] / self.unet[1]
        outside = self.root / "outside/image.safetensors"
        original = Path.resolve
        with patch.object(Path, "resolve", lambda path, *args, **kw: outside if path == staged else original(path, *args, **kw)):
            with self.assertRaisesRegex(RuntimeError, "escaped"):
                self.install()
        self.assertFalse(self.target(self.unet).exists())

    def test_official_download_pins_anonymous_request_and_redacts_hub_error_payload(self):
        staged = self.put(self.staging, self.unet)
        with patch("huggingface_hub.hf_hub_download", return_value=str(staged)) as hub:
            installer.download_official(self.staging, self.unet)
        self.assertEqual(hub.call_args.args, (installer.REPO, "diffusion_models/image.safetensors"))
        self.assertEqual(hub.call_args.kwargs["revision"], installer.REVISION)
        self.assertIs(hub.call_args.kwargs["token"], False)
        with patch("huggingface_hub.hf_hub_download", side_effect=RuntimeError("https://example/?token=SECRET")):
            with self.assertRaises(RuntimeError) as raised:
                installer.download_official(self.staging, self.unet)
        self.assertNotIn("SECRET", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
