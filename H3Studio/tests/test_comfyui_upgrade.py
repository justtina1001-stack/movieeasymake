import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import call, patch

from update_comfyui import COMFY_REVISION, apply_upgrade, stage_source, verify_requirements, wheel_paths


class ComfyUIUpgradeTests(unittest.TestCase):
    def test_projected_requirements_reject_missing_or_old_unchanged_dependencies(self):
        verify_requirements("torch\nav>=17.1.0 # comment\ncomfy-kitchen==0.2.42\n", {
            "torch": "2.13.0+cu130", "av": "18.0.0", "comfy-kitchen": "0.2.42",
        })
        with self.assertRaisesRegex(RuntimeError, "av>=17.1.0"):
            verify_requirements("av>=17.1.0", {"av": "17.0.0"})
        with self.assertRaisesRegex(RuntimeError, "torch"):
            verify_requirements("torch", {})

    def test_wheel_inventory_uses_only_the_exact_staged_versions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            selected = root / "comfy_kitchen-0.2.42-cp312-abi3-win_amd64.whl"
            selected.touch()
            (root / "comfy_kitchen-0.2.41-cp312-abi3-win_amd64.whl").touch()
            (root / "torch-2.13.0-py3-none-any.whl").touch()
            self.assertEqual(wheel_paths(root, {"comfy-kitchen": "0.2.42"}), [selected])
            with self.assertRaisesRegex(RuntimeError, "0.2.40"):
                wheel_paths(root, {"comfy-kitchen": "0.2.40"})

    def test_offline_source_must_match_the_pinned_revision_before_fetch(self):
        source, engine = Path("source"), Path("engine")
        with patch("update_comfyui.git", return_value="different") as run_git:
            with self.assertRaisesRegex(RuntimeError, "pinned ComfyUI release"):
                stage_source(engine, source)
        run_git.assert_called_once_with(source, "rev-parse", "HEAD")

    def test_failed_install_verification_restores_only_changed_packages_and_source(self):
        with tempfile.TemporaryDirectory() as directory:
            receipt_path = Path(directory) / "upgrade.json"
            engine, python = Path("engine"), Path("python.exe")
            original = {"torch": "2.13.0+cu130", "comfy-kitchen": "0.2.41"}
            new_package = "comfyui-workflow-templates-media-assets-03"
            partially_installed = {**original, "comfy-kitchen": "0.2.42", new_package: "0.1.6"}
            plan = {"status": "prepared", "previous_revision": "old-revision",
                    "previous_packages": {"comfy-kitchen": "0.2.41", new_package: None},
                    "upgrade_wheels": ["new.whl", "new-extra.whl"], "rollback_wheels": ["old.whl"]}
            with (
                patch("update_comfyui.git", side_effect=["old-revision", ""]),
                patch("update_comfyui.package_versions", side_effect=[original, partially_installed, original]),
                patch("update_comfyui.require_engine_stopped"),
                patch("update_comfyui.checkout") as checkout,
                patch("update_comfyui.install_wheels") as install,
                patch("update_comfyui.verify_update", side_effect=RuntimeError("Package check failed")),
                patch("update_comfyui.run") as run,
            ):
                with self.assertRaisesRegex(RuntimeError, "Package check failed"):
                    apply_upgrade(engine, python, receipt_path, plan, "", original, engine_url="http://127.0.0.1:8188")
            self.assertEqual(checkout.call_args_list, [call(engine, COMFY_REVISION), call(engine, "old-revision")])
            self.assertEqual(install.call_args_list, [call(python, [Path("new.whl"), Path("new-extra.whl")]),
                                                      call(python, [Path("old.whl")])])
            self.assertEqual(run.call_args_list, [call(python, "-m", "pip", "uninstall", "-y", new_package),
                                                  call(python, "-m", "pip", "check")])
            self.assertEqual(json.loads(receipt_path.read_text(encoding="utf-8"))["status"], "rolled_back")

    def test_running_engine_is_rejected_before_mutating_source_or_packages(self):
        plan = {"previous_revision": "old"}
        engine, python = Path("engine"), Path("python.exe")
        with (
            patch("update_comfyui.git", side_effect=["old", ""]),
            patch("update_comfyui.package_versions", return_value={}),
            patch("update_comfyui.require_engine_stopped", side_effect=RuntimeError("Engine running")),
            patch("update_comfyui.checkout") as checkout,
            patch("update_comfyui.install_wheels") as install,
        ):
            with self.assertRaisesRegex(RuntimeError, "Engine running"):
                apply_upgrade(engine, python, Path("receipt.json"), plan, "", {}, engine_url="http://127.0.0.1:8188")
        checkout.assert_not_called()
        install.assert_not_called()


if __name__ == "__main__":
    unittest.main()
