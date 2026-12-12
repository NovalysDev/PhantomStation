"""RTS publishes its latched destination after its delay slot. No game runs."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
LAB = Path(os.environ.get("PHANTOM_DC_LAB", HERE))
CLANG = Path(os.environ.get("PHANTOM_DC_CLANG", LAB.parents[1] / "toolchain/bin/clang.exe"))


@unittest.skipUnless(CLANG.is_file(), "Native clang required")
class RtsPc(unittest.TestCase):
    def test_return_pc_slot_pr_boundaries_public_entries_and_post_return_irq(self):
        work = LAB.parents[1] / "work/dreamcast-rts-pc-tests"
        work.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="rts-pc-", dir=work) as temporary:
            folder = Path(temporary)
            env = dict(os.environ, PHANTOM_DC_LAB=str(LAB), PHANTOM_DC_CLANG=str(CLANG),
                       PHANTOM_DC_RTS_BUILD=str(folder), PHANTOM_DC_RTS_EXPECT_FIXED="1",
                       PYTHONDONTWRITEBYTECODE="1")
            ran = subprocess.run([sys.executable, str(HERE / "fixtures/rts_pc/probe.py")],
                                 env=env, capture_output=True, text=True, timeout=180)
            self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
            report = json.loads((folder / "result.json").read_text(encoding="utf-8"))
            self.assertTrue(report["passed"])
            self.assertTrue(report["architectural_pc_contract_passed"])
            self.assertFalse(report["game_started"])
            self.assertEqual(report["native_cases"], 292)
            self.assertEqual({row["writer"] for row in report["rows"]}, {"legacy", "stable"})
            self.assertTrue(all(row["replayed_epilogues"] == row["invalid_stores"] == 0
                                and row["caller_resumes"] == 1 for row in report["rows"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
