"""Offline COLMAP wrapper and dimensional gate for CAD reference meshes."""
import argparse
import json
import math
import shutil
import struct
import subprocess
import sys
from pathlib import Path

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
COVERAGE_MIN = 0.70


def plan_scan(images, workspace, executable, quality):
    executable = shutil.which(executable)
    if not executable:
        raise ValueError("COLMAP not found. Install it or pass --colmap PATH.")
    if Path(executable).suffix.lower() in {".bat", ".cmd"}:
        raise ValueError("Select COLMAP's actual colmap.exe, not its batch launcher.")
    if not images.is_dir():
        raise ValueError("Image directory does not exist.")
    if workspace.is_relative_to(images) or images.is_relative_to(workspace):
        raise ValueError("Image and work folders must be separate, not nested.")
    photos = [p for p in images.rglob("*")
              if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES]
    if len(photos) < 3:
        raise ValueError("Need at least 3 supported images; use many overlapping viewpoints.")
    extras = [p for p in images.rglob("*") if p.is_file() and p not in photos]
    if extras or any(p.is_symlink() for p in photos):
        raise ValueError("Use a photo-only directory of local JPEG, PNG or TIFF files.")
    args = [executable, "automatic_reconstructor", "--workspace_path", str(workspace),
            "--image_path", str(images), "--quality", quality, "--mesher", "POISSON"]
    return args, len(photos)


def scan(ns):
    images, root = ns.images.resolve(), ns.workspace.resolve()
    args, count = plan_scan(images, root, ns.colmap, ns.quality)
    root.mkdir(parents=True, exist_ok=False)
    with (root / "colmap.log").open("wb") as log:
        print("COLMAP running; see", root / "colmap.log", flush=True)
        subprocess.run(args, stdout=log, stderr=subprocess.STDOUT, check=True)
    meshes = sorted((root / "dense").glob("*/meshed-poisson.ply"))
    if len(meshes) != 1:
        raise ValueError(f"Expected one dense model, got {len(meshes)}. Check colmap.log; "
                         "dense reconstruction needs a compatible GPU build. "
                         "Separate models usually indicate inadequate overlap.")
    mesh = meshes[0]
    if mesh.stat().st_size == 0:
        raise ValueError("COLMAP returned an empty mesh.")
    cameras = mesh.parent / "sparse" / "images.bin"
    if not cameras.is_file():
        raise ValueError("Cannot verify registered-photo coverage: images.bin missing.")
    with cameras.open("rb") as file:
        raw_count = file.read(8)
    if len(raw_count) != 8:
        raise ValueError("Invalid COLMAP images.bin.")
    registered, = struct.unpack("<Q", raw_count)
    if not 0 < registered <= count:
        raise ValueError("Invalid registered-photo count.")
    report = {"input_photos": count, "registered_photos": registered,
              "registration_fraction": registered / count,
              "mesh": str(mesh.relative_to(root)), "units": "uncalibrated"}
    write_json(root / "scan.json", report)
    print(json.dumps(report))
    if registered / count < COVERAGE_MIN:
        print("Warning: less than 70% registered; inspect coverage before CAD use.", file=sys.stderr)


def write_json(path, data):
    with path.open("x", encoding="utf8") as file:
        json.dump(data, file, indent=2, ensure_ascii=False, allow_nan=False)
        file.write("\n")


def segment(values):
    try:
        values = [float(v) for v in values]
    except (TypeError, ValueError) as exc:
        raise ValueError("Each segment needs 7 real numbers.") from exc
    if len(values) != 7 or not all(map(math.isfinite, values)):
        raise ValueError("Each segment needs 7 finite numbers.")
    length = math.dist(values[:3], values[3:6])
    target = values[6]
    if not math.isfinite(length) or length <= 0 or target <= 0:
        raise ValueError("Segment length and measured millimeters must be positive.")
    return length, target


def export(ns):
    import numpy as np
    import trimesh

    src, dst = ns.mesh.resolve(), ns.output.resolve()
    report_path = dst.with_suffix(".quality.json")
    if dst.suffix.lower() != ".stl" or src.suffix.lower() not in {".ply", ".stl"}:
        raise ValueError("Use a PLY or STL mesh as input and a new STL as output.")
    if any(p.exists() for p in (dst, report_path)):
        raise ValueError("Refusing to overwrite the existing STL or quality report.")
    if (ns.check is None) != (ns.tolerance_mm is None):
        raise ValueError("Provide both --check and --tolerance-mm, or neither.")
    length, target = segment(ns.reference)
    factor = target / length
    if not math.isfinite(factor) or factor <= 0:
        raise ValueError("Invalid scale factor.")
    mesh = trimesh.load_mesh(src, process=False)
    if not len(mesh.faces) or not np.isfinite(mesh.vertices).all():
        raise ValueError("Input does not have a finite triangle mesh.")
    mesh.apply_scale(factor)
    if not np.isfinite(mesh.vertices).all() or np.abs(mesh.vertices).max() >= 1e38:
        raise ValueError("Scaled geometry cannot be safely represented in binary STL.")
    # Topology is reported on STL round-trip geometry, where coincident vertices are welded.
    payload = mesh.export(file_type="stl")
    import io
    saved = trimesh.load_mesh(io.BytesIO(payload), file_type="stl", process=True)
    report = {"scale_mm_per_unit": factor, "bounds_mm": saved.bounds.tolist(),
              "extents_mm": saved.extents.tolist(), "triangles": len(saved.faces),
              "watertight": bool(saved.is_watertight), "validation": "not_checked"}
    if ns.check is not None:
        # Do not count the calibration segment itself as a check (including reverse order).
        a, b = ns.reference, ns.check
        if np.allclose(a[:6], b[:6]) or (np.allclose(a[:3], b[3:6])
                                             and np.allclose(a[3:6], b[:3])):
            raise ValueError("Check must use a different segment from the reference.")
        check_length, measured = segment(b)
        limit = ns.tolerance_mm
        if not math.isfinite(limit) or limit <= 0:
            raise ValueError("Tolerance must be positive and finite.")
        predicted = check_length * factor
        if not math.isfinite(predicted):
            raise ValueError("Scaled check length is not finite.")
        delta = abs(predicted - measured)
        report.update(validation="pass" if delta <= limit else "fail",
                      check_predicted_mm=predicted, check_measured_mm=measured,
                      check_absolute_error_mm=delta, tolerance_mm=limit)
    if not report["watertight"]:
        print("Warning: not watertight; use as a reference surface, not a solid.", file=sys.stderr)
    write_json(report_path, report)
    if report["validation"] == "fail":
        raise ValueError("Independent dimension outside tolerance. No STL exported.")
    with dst.open("xb") as file:
        file.write(payload)
    print(json.dumps(report))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True)
    s = sub.add_parser("scan", help="reconstruct the mesh locally using COLMAP")
    s.add_argument("images", type=Path)
    s.add_argument("workspace", type=Path)
    s.add_argument("--colmap", default="colmap")
    s.add_argument("--quality", choices=("LOW", "MEDIUM", "HIGH"), default="MEDIUM")
    s.set_defaults(run=scan)
    e = sub.add_parser("scale", help="calibrate an existing mesh and export a reference STL")
    e.add_argument("mesh", type=Path)
    e.add_argument("output", type=Path)
    e.add_argument("--reference", type=float, nargs=7, required=True,
                   metavar=("AX", "AY", "AZ", "BX", "BY", "BZ", "MM"))
    e.add_argument("--check", type=float, nargs=7, metavar=("AX", "AY", "AZ", "BX", "BY", "BZ", "MM"))
    e.add_argument("--tolerance-mm", type=float)
    e.set_defaults(run=export)
    ns = parser.parse_args()
    try:
        ns.run(ns)
    except (ValueError, OSError, subprocess.CalledProcessError, ImportError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

