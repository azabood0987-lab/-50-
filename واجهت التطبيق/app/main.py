import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QIcon
from PySide6.QtCore import Qt
from splash import Splash
from main_window import MainWindow

def asset(name):
    # works both unpacked and frozen by PyInstaller (--add-data assets)
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    p = os.path.join(base, "assets", name)
    return p if os.path.exists(p) else os.path.join(base, name)

def main():
    app = QApplication(sys.argv)
    app.setApplicationName("AL-ARABIA Medical Diagnostics")
    icon = asset("app.ico")
    if os.path.exists(icon):
        app.setWindowIcon(QIcon(icon))
    logo = asset("logo_main.png")
    splash = Splash(asset("splash.jpg"))
    win = MainWindow(logo)
    app.setStyleSheet("QWidget{direction:rtl;}")  # main content is Arabic RTL text
    splash.show()
    def done():
        splash.close()
        win.setWindowIcon(QIcon(icon) if os.path.exists(icon) else QIcon(logo))
        win.show()
    splash.finished.connect(done)
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
