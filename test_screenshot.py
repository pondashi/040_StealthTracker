import sys
import time
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer
from PIL import ImageGrab

from modules.ui_main import StealthWidget
from modules.data_fetcher import StockData

def take_screenshot():
    print("[TEST] Taking screenshot...")
    # Capture (100, 100) to (400, 200)
    img = ImageGrab.grab(bbox=(100, 100, 400, 200))
    colors = img.getcolors(maxcolors=100000)
    print(f"[TEST] Number of unique colors: {len(colors)}")
    # If the widget is drawn, it should have the sparkline, text, etc.
    # We can also save it to check manually
    img.save("screenshot_test.png")
    print("[TEST] Screenshot saved to screenshot_test.png")
    QApplication.quit()

def main():
    app = QApplication(sys.argv)
    widget = StealthWidget()
    
    initial_stocks = [
        StockData("1234", "TEST1", 1000.0, 1000.0, 100, 0, 0, [], 1100, 900),
        StockData("5678", "TEST2", 2000.0, 2000.0, 100, 0, 0, [], 2100, 1900),
        StockData("9012", "TEST3", 3000.0, 3000.0, 100, 0, 0, [], 3100, 2900),
    ]
    widget.update_stocks(initial_stocks)
    widget.move(100, 100)
    
    # Force visible
    widget._fade_to_visible()
    # widget.setWindowOpacity(1.0)
    widget.show()
    
    print(f"[TEST] Widget isVisible: {widget.isVisible()}")
    print(f"[TEST] Widget geometry: {widget.geometry()}")
    
    # Schedule screenshot after 1 second
    QTimer.singleShot(1000, take_screenshot)
    
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
