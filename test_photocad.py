import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import trimesh

import photocad


class PipelineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.mesh = self.root / "original.ply"
        trimesh.creation.box(extents=[2, 3, 4]).export(self.mesh)
        self.sha = hashlib.sha256(self.mesh.read_bytes()).hexdigest()
        self.out = self.root / "fixture.stl"
        self.report = self.root / "fixture.quality.json"

    def tearDown(self):
        self.assertEqual(hashlib.sha256(self.mesh.read_bytes()).hexdigest(), self.sha)

    def cli(self, *options):
        return subprocess.run([sys.executable, str(Path(photocad.__file__)),
                               "scale", str(self.mesh), str(self.out), "--reference",
                               "0", "0", "0", "2", "0", "0", "20", *map(str, options)],
                              capture_output=True, text=True, check=False)

    def test_independent_dimension_and_roundtrip(self):
        r = self.cli("--check", 0, 0, 0, 0, 3, 0, 30, "--tolerance-mm", 0.1)
        self.assertEqual(r.returncode, 0, r.stderr)
        np.testing.assert_allclose(trimesh.load_mesh(self.out).extents, [20, 30, 40])
        report = json.loads(self.report.read_text())
        self.assertEqual(report["validation"], "pass")
        self.assertEqual(report["check_absolute_error_mm"], 0)
        self.assertTrue(report["watertight"])
        old = self.out.read_bytes()
        self.assertEqual(self.cli().returncode, 2)
        self.assertEqual(self.out.read_bytes(), old)

    def test_bad_accuracy_blocks_stl(self):
        r = self.cli("--check", 0, 0, 0, 0, 3, 0, 32, "--tolerance-mm", 0.5)
        self.assertEqual(r.returncode, 2)
        self.assertFalse(self.out.exists())
        report = json.loads(self.report.read_text())
        self.assertEqual(report["validation"], "fail")
        self.assertEqual(report["check_absolute_error_mm"], 2)

    def test_reference_reuse_is_not_validation(self):
        self.assertEqual(self.cli("--check", 2, 0, 0, 0, 0, 0, 20,
                                  "--tolerance-mm", 0.5).returncode, 2)
        self.assertFalse(self.out.exists())
        self.assertFalse(self.report.exists())

    def test_no_holdout_labeled(self):
        r = self.cli()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(self.report.read_text())["validation"], "not_checked")

    def test_fake_colmap_output_integration(self):
        from argparse import Namespace
        images, work = self.root / "photo folder", self.root / "work"
        images.mkdir()
        for i in range(5):
            (images / f"{i}.jpg").touch()

        def fake_run(args, **kwargs):
            self.assertIn(str(images), args)
            model = work / "dense" / "0"
            (model / "sparse").mkdir(parents=True)
            (model / "sparse" / "images.bin").write_bytes(struct.pack("<Q", 4))
            (model / "meshed-poisson.ply").write_bytes(self.mesh.read_bytes())

        with patch("photocad.shutil.which", return_value="colmap"), \
                patch("photocad.subprocess.run", side_effect=fake_run):
            photocad.scan(Namespace(images=images, workspace=work, colmap="colmap", quality="LOW"))
            with self.assertRaises(FileExistsError):
                photocad.scan(Namespace(images=images, workspace=work, colmap="colmap", quality="LOW"))
        self.assertEqual(json.loads((work / "scan.json").read_text())["registration_fraction"], .8)


if __name__ == "__main__":
    unittest.main()
