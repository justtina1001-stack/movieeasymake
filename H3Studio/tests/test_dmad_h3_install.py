import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import setup_dmad_h3 as installer


ADAPTER = b"verified-dmad"


class DMADH3InstallTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.engine = Path(directory.name) / "ComfyUI"
        self.engine.mkdir()
        (self.engine / "main.py").touch()
        (self.engine / "comfyui_version.py").write_text('__version__ = "0.45.0"', "utf-8")
        shared_name = "vae/minimax_h3_video_vae_fp16.safetensors"
        self.shared_file = self.engine / "models" / shared_name
        self.shared_file.parent.mkdir(parents=True)
        content = b"video-vae"
        self.shared_file.write_bytes(content)
        self.enterContext(patch.multiple(installer, DMAD_H3_LORA_SIZE=len(ADAPTER),
                                         SHA256=hashlib.sha256(ADAPTER).hexdigest(),
                                         SHARED_COMPONENTS=((shared_name, len(content), hashlib.sha256(content).hexdigest()),)))
        self.staging = self.engine / "models/.dmad-h3-download"
        self.target = self.engine / "models/loras" / installer.DMAD_H3_LORA_FILENAME
        self.staged_file = self.staging / installer.SOURCE

    def test_install_reuses_offline_source_and_keeps_other_loras(self):
        old_lora = self.target.with_name("previous-lora.safetensors")
        old_lora.parent.mkdir(parents=True)
        old_lora.write_bytes(b"old")
        source = self.engine.parent / "offline.safetensors"
        source.write_bytes(ADAPTER)
        downloader = Mock(side_effect=AssertionError("Unexpected download"))
        result = installer.install_model(self.engine, self.staging, source_file=source, downloader=downloader)
        self.assertTrue(result["installed"])
        self.assertEqual(self.target.read_bytes(), ADAPTER)
        self.assertEqual(old_lora.read_bytes(), b"old")
        self.assertEqual(source.read_bytes(), ADAPTER)
        self.assertFalse(installer.install_model(self.engine, self.staging, downloader=downloader)["installed"])

    def test_mismatched_download_never_becomes_discoverable(self):
        self.staged_file.parent.mkdir(parents=True)
        self.staged_file.write_bytes(b"*" * len(ADAPTER))
        with self.assertRaisesRegex(RuntimeError, "SHA256 verification failed"):
            installer.install_model(self.engine, self.staging)
        self.assertFalse(self.target.exists())
        self.assertTrue(self.staged_file.exists())

    def test_existing_conflicting_model_is_preserved(self):
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b"existing")
        with self.assertRaisesRegex(RuntimeError, "Size verification failed"):
            installer.install_model(self.engine, self.staging)
        self.assertEqual(self.target.read_bytes(), b"existing")

    def test_missing_shared_model_fails_before_download(self):
        self.shared_file.unlink()
        downloader = Mock(side_effect=AssertionError("Unexpected download"))
        with self.assertRaisesRegex(RuntimeError, "missing vae/"):
            installer.install_model(self.engine, self.staging, downloader=downloader)
        self.assertFalse(self.staging.exists())
