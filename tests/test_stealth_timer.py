import sys
import unittest
import time
from PySide6.QtWidgets import QApplication
from modules.ui_main import StealthWidget

class TestStealthTimer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Ensure a single QApplication instance
        cls.app = QApplication.instance() or QApplication(sys.argv)

    def test_fade_to_stealth_after_0_5s(self):
        widget = StealthWidget()
        widget.show()
        # Simulate mouse leave event
        widget.leaveEvent(object())
        start = time.time()
        # Process events until opacity drops below 0.3 or timeout
        while widget.windowOpacity() > 0.3 and (time.time() - start) < 2:
            self.app.processEvents()
        elapsed = time.time() - start
        # Expect fade within ~1s (timer set to 0.5s plus animation)
        self.assertLess(elapsed, 1.5, f"Stealth fade took too long: {elapsed:.2f}s")

if __name__ == "__main__":
    unittest.main()
