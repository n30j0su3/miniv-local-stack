#!/usr/bin/env python3
"""Tests for scripts/detect_hardware.py — recommend() is pure over the probe dict; probe parsing is tested with canned tool output."""
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("dh", HERE.parent / "detect_hardware.py")
dh = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dh)


def probe(gpus=None, icds=None, icd_vendors=None, nvcc=False, smi=False, os_name="Linux", ram=32.0, devices=None):
    return {
        "os": os_name, "arch": "x86_64", "cpu": {"model": "x", "cores": 8, "vendor": "amd"}, "ram_gb": ram,
        "gpus": gpus or [], "vulkan": {"icds": icds or [], "icd_vendors": icd_vendors or [], "vulkaninfo_ok": bool(devices), "devices": devices or []},
        "cuda": {"nvcc": nvcc, "nvidia_smi": smi},
    }


class RecommendTest(unittest.TestCase):
    def test_amd_rad_vulkan_is_official_measured(self):
        r = dh.recommend(probe([{"vendor": "amd", "name": "Radeon 8050S"}], ["radeon_icd.x86_64.json", "lvp_icd.x86_64.json"], ["amd", "software"]))
        self.assertEqual(r["backend"], "vulkan")
        self.assertEqual(r["confidence"], "high")
        self.assertIn("measured", r["measured"])
        self.assertEqual(r["build"], "-DGGML_VULKAN=ON")

    def test_nvidia_cuda_toolkit_prefers_cuda(self):
        r = dh.recommend(probe([{"vendor": "nvidia", "name": "RTX 5060 Ti"}], ["nvidia_icd.json"], ["nvidia"], nvcc=True, smi=True))
        self.assertEqual(r["backend"], "cuda")
        self.assertEqual(r["build"], "-DGGML_CUDA=ON")
        self.assertEqual(r["alternatives"][0]["backend"], "vulkan")
        self.assertIn("not measured", r["measured"])

    def test_nvidia_vulkan_icd_without_nvcc(self):
        r = dh.recommend(probe([{"vendor": "nvidia", "name": "RTX 5060 Ti"}], ["nvidia_icd.json"], ["nvidia"], nvcc=False, smi=True))
        self.assertEqual(r["backend"], "vulkan")
        self.assertEqual(r["confidence"], "medium")

    def test_nvidia_driver_only_falls_back_to_cpu(self):
        r = dh.recommend(probe([{"vendor": "nvidia", "name": "x"}], [], [], nvcc=False, smi=True))
        self.assertEqual(r["backend"], "cpu")
        self.assertTrue(any(w.startswith("NVIDIA GPU detected but") for w in r["warnings"]))
        self.assertEqual({a["backend"] for a in r["alternatives"]}, {"vulkan", "cuda"})

    def test_amd_without_icd_cpu_with_hint(self):
        r = dh.recommend(probe([{"vendor": "amd", "name": "Radeon"}], [], []))
        self.assertEqual(r["backend"], "cpu")
        self.assertIn("mesa-vulkan-drivers", r["alternatives"][0]["note"])
        self.assertTrue(r["warnings"])

    def test_intel_and_software_only_warning(self):
        r = dh.recommend(probe([{"vendor": "intel", "name": "UHD"}], ["lvp_icd.x86_64.json"], ["software"]))
        self.assertEqual(r["backend"], "cpu")  # lavapipe alone must not select the Vulkan build
        r2 = dh.recommend(probe([], ["lvp_icd.x86_64.json"], ["software"]))
        self.assertEqual(r2["backend"], "cpu")
        self.assertTrue(any("software Vulkan" in w for w in r2["warnings"]))
        r3 = dh.recommend(probe([{"vendor": "intel"}], ["intel_icd.x86_64.json", "lvp_icd.x86_64.json"], ["intel", "software"]))
        self.assertEqual(r3["backend"], "vulkan")

    def test_apple_metal_and_no_gpu_cpu(self):
        r = dh.recommend(probe([{"vendor": "apple", "name": "Apple M4"}], [], [], os_name="Darwin"))
        self.assertEqual(r["backend"], "metal")
        self.assertEqual(r["build"], "-DGGML_METAL=ON")
        r2 = dh.recommend(probe([], [], [], ram=8.0))
        self.assertEqual(r2["backend"], "cpu")
        self.assertEqual(r2["confidence"], "high")
        self.assertTrue(any("GB RAM" in w for w in r2["warnings"]))


class ProbeParsingTest(unittest.TestCase):
    def test_vendor_from_text(self):
        self.assertEqual(dh._vendor_from_text("nvidia corporation"), "nvidia")
        self.assertEqual(dh._vendor_from_text("amd radeon graphics"), "amd")
        self.assertEqual(dh._vendor_from_text("intel uhd"), "intel")
        self.assertIsNone(dh._vendor_from_text("something else"))

    def test_lspci_parsing_and_dedupe(self):
        lspci = "0000:01:00.0 VGA compatible controller [0300]: NVIDIA Corporation Device [10de:2b85] (rev a1)\n0000:00:1f.0 Non-VGA unclassified device [0000]: Intel Corporation\n"
        with mock.patch.object(dh, "_cmd", return_value=(0, lspci)), mock.patch.object(Path, "glob", return_value=[]):
            gpus = dh._gpus_linux()
        self.assertEqual(len(gpus), 1)
        self.assertEqual(gpus[0]["vendor"], "nvidia")
        self.assertEqual(gpus[0]["name"], "NVIDIA Corporation Device")
        self.assertEqual(gpus[0]["source"], "lspci")

    def test_sysfs_fallback_without_lspci(self):
        with mock.patch.object(dh, "_cmd", return_value=(255, "")):
            gpus = dh._gpus_linux()
        for g in gpus:
            self.assertIn(g["vendor"], ("amd", "nvidia", "intel", "apple"))
            self.assertEqual(g["source"], "sysfs")

    def test_cuda_flag_and_main_backend_flag(self):
        import contextlib
        import io
        with mock.patch.object(dh.shutil, "which", return_value=None):
            self.assertEqual(dh._cuda(), {"nvcc": False, "nvidia_smi": False})
        buf = io.StringIO()
        with mock.patch.object(dh, "detect", return_value={"recommend": {"backend": "cpu"}}), contextlib.redirect_stdout(buf):
            self.assertEqual(dh.main(["--backend"]), 0)
        self.assertEqual(buf.getvalue().strip(), "cpu")


if __name__ == "__main__":
    unittest.main(verbosity=2)
