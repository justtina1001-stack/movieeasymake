import json
import shutil
import unittest
import uuid
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, call

from model_updates import ModelUpdateError, ModelUpdateManager, load_model_manifest
from model_update_worker import install_custom_node


TEST_TMP_ROOT = Path(__file__).resolve().parents[1] / "data" / "test-model-updates"


@contextmanager
def workspace():
    TEST_TMP_ROOT.mkdir(parents=True, exist_ok=True)
    path = TEST_TMP_ROOT / uuid.uuid4().hex
    path.mkdir()
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


class ModelUpdateTests(unittest.TestCase):
    def make_manager(self, root: Path, *, mode: str = "local", installed: bool = False):
        app_dir = root / "H3Studio"
        data_dir = app_dir / "data"
        comfy_dir = root / "ComfyUI"
        app_dir.mkdir()
        (comfy_dir / "models" / "diffusion_models").mkdir(parents=True)
        (comfy_dir / "main.py").write_text("", encoding="utf-8")
        manifest = {
            "schema_version": 1,
            "version": "test-2",
            "published_at": "2026-08-21",
            "channel": "stable",
            "title": "Test model",
            "summary": "Test update",
            "changes": ["Faster"],
            "files": [{
                "repo_id": "test/models",
                "revision": "abc123",
                "source": "diffusion_models/new.safetensors",
                "target": "diffusion_models/new.safetensors",
                "size": 4,
            }],
        }
        (app_dir / "model_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        if installed:
            (comfy_dir / "models" / "diffusion_models" / "new.safetensors").write_bytes(b"test")
        settings = SimpleNamespace(mode=mode, comfy_dir=str(comfy_dir))
        return ModelUpdateManager(app_dir, data_dir, lambda: settings), data_dir

    def test_complete_current_version_does_not_prompt(self):
        with workspace() as folder:
            manager, _ = self.make_manager(folder, installed=True)
            result = manager.inspect()
            self.assertFalse(result["update_available"])
            self.assertFalse(result["should_prompt"])
            self.assertEqual(result["ready_files"], 1)

    def test_missing_model_prompts_until_user_skips_or_defers(self):
        with workspace() as folder:
            manager, data_dir = self.make_manager(folder)
            self.assertTrue(manager.inspect()["should_prompt"])
            skipped = manager.skip_current()
            self.assertTrue(skipped["skipped"])
            self.assertFalse(skipped["should_prompt"])
            preferences = json.loads((data_dir / "model_update_preferences.json").read_text(encoding="utf-8"))
            self.assertEqual(preferences["skipped_version"], "test-2")
            restored = manager.restore_prompt()
            self.assertTrue(restored["should_prompt"])
            deferred = manager.remind_later(24)
            self.assertTrue(deferred["deferred"])
            self.assertFalse(deferred["should_prompt"])

    def test_remote_engine_is_informational_only(self):
        with workspace() as folder:
            manager, _ = self.make_manager(folder, mode="remote")
            result = manager.inspect()
            self.assertFalse(result["supported"])
            self.assertFalse(result["update_available"])
            self.assertIn("管理者", result["unavailable_reason"])

    def test_manifest_rejects_parent_directory_targets(self):
        with workspace() as folder:
            path = folder / "model_manifest.json"
            path.write_text(json.dumps({
                "schema_version": 1,
                "version": "bad",
                "files": [{
                    "repo_id": "test/models", "revision": "abc", "source": "model.bin",
                    "target": "../outside.bin", "size": 1,
                }],
            }), encoding="utf-8")
            with self.assertRaises(ModelUpdateError):
                load_model_manifest(path)

    def test_manifest_accepts_pinned_github_custom_node(self):
        with workspace() as folder:
            path = folder / "model_manifest.json"
            path.write_text(json.dumps({
                "schema_version": 1,
                "version": "nodes",
                "files": [{
                    "repo_id": "test/models", "revision": "abc", "source": "model.bin",
                    "target": "model.bin", "size": 1,
                }],
                "custom_nodes": [{
                    "repo_url": "https://github.com/example/h3-node.git",
                    "revision": "a" * 40,
                    "target": "h3-node",
                }],
            }), encoding="utf-8")
            manifest = load_model_manifest(path)
            self.assertEqual(manifest["custom_nodes"][0]["revision"], "a" * 40)

    def test_manifest_rejects_unpinned_custom_node(self):
        with workspace() as folder:
            path = folder / "model_manifest.json"
            path.write_text(json.dumps({
                "schema_version": 1,
                "version": "nodes",
                "files": [{
                    "repo_id": "test/models", "revision": "abc", "source": "model.bin",
                    "target": "model.bin", "size": 1,
                }],
                "custom_nodes": [{
                    "repo_url": "https://github.com/example/h3-node.git",
                    "revision": "main",
                    "target": "h3-node",
                }],
            }), encoding="utf-8")
            with self.assertRaises(ModelUpdateError):
                load_model_manifest(path)

    def acceleration_manifest(self, manager):
        node = next(item for item in load_model_manifest(Path(__file__).resolve().parents[1] / "model_manifest.json")["custom_nodes"]
                    if item["target"] == "H3-Optimizations")
        manifest = json.loads(manager.manifest_path.read_text(encoding="utf-8"))
        manifest["custom_nodes"] = [node]
        manager.manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        return node

    def test_existing_old_acceleration_node_is_due_for_update_without_downloading_weights(self):
        with workspace() as folder:
            manager, _ = self.make_manager(folder, installed=True)
            node = self.acceleration_manifest(manager)
            engine = folder / "ComfyUI"
            (engine / "comfyui_version.py").write_text('__version__ = "0.45.0"', encoding="utf-8")
            destination = engine / "custom_nodes" / node["target"]
            (destination / ".git").mkdir(parents=True)
            old = "52b5f1e2345c2d06b9c7457131dbada2872ae7d2"
            new = "c86419305a4563b54aa988722ef7c0dcb465a385"
            self.assertEqual(node["revision"], new)
            with patch("model_updates.subprocess.run", return_value=SimpleNamespace(returncode=0, stdout=old)):
                status = manager.inspect()
                self.assertTrue(status["should_prompt"])
                self.assertEqual(status["required_bytes"], 0)
                self.assertEqual(status["custom_nodes"][0]["actual_revision"], old)
            with patch("model_update_worker.run", side_effect=[node["repo_url"], "", old, "", ""]) as run:
                install_custom_node(engine, node)
            self.assertEqual(run.call_args_list[-2:], [
                call(["git", "fetch", "--depth", "1", "origin", new], cwd=destination),
                call(["git", "checkout", "--detach", new], cwd=destination),
            ])
            with patch("model_updates.subprocess.run", return_value=SimpleNamespace(returncode=0, stdout=new)):
                self.assertFalse(manager.inspect()["update_available"])

    def test_old_engine_reports_incompatible_node_before_checkout(self):
        with workspace() as folder:
            manager, _ = self.make_manager(folder, installed=True)
            node = self.acceleration_manifest(manager)
            engine = folder / "ComfyUI"
            (engine / "comfyui_version.py").write_text('__version__ = "0.39.0"', encoding="utf-8")
            status = manager.inspect()
            self.assertFalse(status["supported"])
            self.assertFalse(status["should_prompt"])
            self.assertIn("0.40.0", status["unavailable_reason"])
            with patch("model_update_worker.run") as run, self.assertRaises(ModelUpdateError):
                install_custom_node(engine, node)
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
