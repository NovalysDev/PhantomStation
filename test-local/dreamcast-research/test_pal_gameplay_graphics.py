"""Opt-in regression for the white city in Crazy Taxi Europe gameplay.

Set PHANTOM_TEST_DC_CHD and PHANTOM_TEST_DC_VMU to the user's disc and a
previously initialized memory card. Both inputs are read only; the game gets a
temporary copy of the card. This test currently exposes an allocator failure.
"""
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from PIL import Image

LAB = Path(__file__).resolve().parent
DISC = os.environ.get("PHANTOM_TEST_DC_CHD")
CARD = os.environ.get("PHANTOM_TEST_DC_VMU")


@unittest.skipUnless(DISC and CARD, "Set PHANTOM_TEST_DC_CHD and PHANTOM_TEST_DC_VMU")
class GameplayGraphicsTest(unittest.TestCase):
    def test_city_is_not_replaced_by_a_white_surface(self):
        with tempfile.TemporaryDirectory(prefix="phantom-dc-gameplay-") as tmp:
            folder = Path(tmp)
            card, key = folder / "card.vmu", folder / "key.txt"
            shutil.copyfile(CARD, card)
            env = dict(os.environ, DCRECOMP_TEST_HIDDEN="1",
                       DCRECOMP_TEST_NO_CONTROLLERS="1", DCRECOMP_NO_PRESENT="1",
                       SDL_AUDIODRIVER="dummy", PHANTOM_DC_AUDIO="1", PHANTOM_DC_FIBERS="1",
                       DCRECOMP_TEST_SAVE_SCHEDULER="1", DCRECOMP_TEST_VMU=str(card),
                       DCRECOMP_TEST_INPUT_FILE=str(key), DCRECOMP_TEST_CAPTURE_PREFIX=str(folder / "frame"),
                       DCRECOMP_TEST_CAPTURE_EVERY="90", DCRECOMP_TEST_CLOSE_MS="75000")
            runtime = Path(os.environ.get("PHANTOM_TEST_DC_RUNTIME", LAB / "pal-build/pal_probe.exe"))
            boot = Path(os.environ.get("PHANTOM_TEST_DC_BOOT", LAB / "europe-boot.bin"))
            process = subprocess.Popen([str(runtime), str(boot), str(Path(DISC).resolve())],
                                       cwd=runtime.parent, env=env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            start, last_key, game_start, state = time.monotonic(), 0, None, "title"
            drive_seconds = max(12, int(os.environ.get("PHANTOM_TEST_DC_DRIVE_SECONDS", "12")))
            white_fraction, sample_frame = None, None
            try:
                while process.poll() is None and time.monotonic() - start < 72:
                    time.sleep(.4)
                    frames = sorted(folder.glob("frame-*.ppm"))
                    if not frames:
                        continue
                    try:
                        with Image.open(frames[-1]) as f:
                            image = f.convert("RGB")
                    except (OSError, ValueError):
                        continue
                    top = list(image.crop((0, 0, 640, 60)).resize((80, 8)).getdata())
                    menu_white = sum(r > 220 and g > 220 and b > 220 for r, g, b in top)
                    corner = list(image.crop((0, 0, 180, 110)).resize((90, 55)).getdata())
                    yellow = sum(r > 200 and g > 150 and b < 80 for r, g, b in corner)
                    now = time.monotonic()
                    if state == "title" and menu_white > 180:
                        state, last_key = "menu", 0
                    if state == "menu" and yellow > 80:
                        state, game_start = "game", now
                    if state == "game" and now - game_start >= 4:
                        pixels = list(image.crop((0, 110, 640, 420)).getdata())
                        fraction = sum(r > 245 and g > 245 and b > 245 for r, g, b in pixels) / len(pixels)
                        if white_fraction is None or fraction > white_fraction:
                            white_fraction, sample_frame = fraction, image
                        if now - game_start >= drive_seconds:
                            if os.environ.get("PHANTOM_TEST_DC_LAST_FRAME"):
                                image.save(os.environ["PHANTOM_TEST_DC_LAST_FRAME"])
                            break
                    if state != "game" and now - last_key > 4 and not key.exists():
                        pending = folder / "pending-key.txt"
                        pending.write_bytes(b"S" if state == "title" else b"A")
                        pending.replace(key)
                        last_key = now
            finally:
                if process.poll() is None:
                    process.terminate()
                process.wait(timeout=10)
            if sample_frame is not None and os.environ.get("PHANTOM_TEST_DC_CAPTURE"):
                sample_frame.save(os.environ["PHANTOM_TEST_DC_CAPTURE"])
            self.assertIsNotNone(white_fraction, "La partie n'a pas été atteinte pendant le test")
            self.assertLess(white_fraction, .4,
                            f"Le décor contient encore {white_fraction:.0%} de blanc")


if __name__ == "__main__":
    unittest.main()
