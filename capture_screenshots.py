"""Utility to render and export high-resolution screenshots of all redesigned pages."""
import os
import sys

os.environ['QT_QPA_PLATFORM'] = 'offscreen'

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QPixmap, QPainter
from PySide6.QtCore import QSize

app = QApplication.instance() or QApplication(sys.argv)

from ui.main_window import MainWindow

output_dir = os.path.join(os.path.dirname(__file__), "docs", "screenshots")
os.makedirs(output_dir, exist_ok=True)

win = MainWindow()
win.resize(1280, 800)
win.show()

# Render each page
pages = [
    ("dashboard", "01_dashboard.png"),
    ("admin", "02_admin_console.png"),
    ("devices", "03_device_scanner.png"),
    ("connections", "04_connections_manager.png"),
    ("monitor", "05_traffic_monitor.png"),
    ("logs", "06_system_logs.png"),
    ("settings", "07_settings.png"),
]

for key, filename in pages:
    win._navigate(key)
    app.processEvents()

    pixmap = QPixmap(win.size())
    win.render(pixmap)
    target_path = os.path.join(output_dir, filename)
    pixmap.save(target_path, "PNG")
    print(f"Captured screenshot: {filename}")

win.close()
print("All screenshots generated successfully.")
