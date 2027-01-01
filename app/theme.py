"""Тёмная тема приложения с лаймовыми акцентами."""

STYLESHEET = """
QMainWindow, QDialog { background: #101210; color: #eef2e9; }
QDialog#notificationPopup { background: transparent; }
QWidget { color: #eef2e9; font-family: 'Segoe UI'; font-size: 13px; }
QLabel#brand { color: #d3ff43; font-size: 22px; font-weight: 800; letter-spacing: 2px; }
QLabel#heading { color: #f3f5ef; font-size: 21px; font-weight: 700; }
QLabel#muted { color: #929b8f; font-size: 12px; }
QLabel#eyebrow { color: #a7b09f; font-size: 11px; font-weight: 700; }
QLabel#status { color: #b7c1af; background: #191d19; border-radius: 7px; padding: 9px 12px; }
QGroupBox { background: #191d19; border: 1px solid #30372d; border-radius: 12px; margin-top: 12px; padding: 14px; font-weight: 700; color: #aab4a3; }
QGroupBox::title { subcontrol-origin: margin; left: 14px; padding: 0 6px; }
QLineEdit, QTextEdit, QListWidget, QTreeWidget, QTableWidget { background: #1b1e1b; border: 1px solid #30362e; border-radius: 9px; padding: 8px; selection-background-color: #3e4e22; selection-color: #f4ffd8; }
QSpinBox { background: #1b1e1b; border: 1px solid #30362e; border-radius: 7px; padding: 6px; min-width: 40px; min-height: 26px; }
QLineEdit:focus, QTextEdit:focus, QListWidget:focus, QTreeWidget:focus { border: 1px solid #a7d832; }
QListWidget::item, QTreeWidget::item { padding: 10px 8px; border-radius: 6px; }
QListWidget::item:selected, QTreeWidget::item:selected { background: #3d4c26; color: #e6ffad; }
QListWidget::item:hover, QTreeWidget::item:hover { background: #292f27; }
QPushButton { background: #292f29; border: 1px solid #394239; border-radius: 8px; min-width: 80px; min-height: 22px; padding: 8px 16px; font-weight: 600; }
QPushButton:hover { background: #394339; }
QPushButton:disabled { color: #717a6f; background: #222622; border-color: #2c302b; }
QPushButton#primary { background: #c5f43b; color: #151a0c; border: 1px solid #c5f43b; font-weight: 700; }
QPushButton#primary:hover { background: #d9ff76; }
QPushButton#primary:disabled { background: #424a31; color: #879178; }
QPushButton#subtle { background: transparent; border: none; color: #a7b09f; padding: 4px; }
QPushButton#notificationButton { min-width: 0; min-height: 0; padding: 0; }
QPushButton#stepButton { min-width: 38px; max-width: 38px; min-height: 38px; max-height: 38px; padding: 0; font-size: 20px; }
QCheckBox { color: #b7c0b1; font-weight: 400; spacing: 8px; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid #66725f; border-radius: 4px; background: #242a24; }
QCheckBox::indicator:checked { background: #bff035; border-color: #bff035; }
QTabWidget::pane { border: 1px solid #30362e; border-radius: 9px; background: #191d19; }
QTabBar::tab { background: transparent; color: #9da69a; padding: 10px 14px; }
QTabBar::tab:selected { color: #d2ff54; border-bottom: 2px solid #c5f43b; }
QSplitter::handle { background: #101210; width: 8px; }
QProgressBar { background: #202820; border: 1px solid #3c4934; border-radius: 6px; height: 18px; text-align: center; color: #f3f5ef; }
QProgressBar::chunk { background: #8dbb30; border-radius: 5px; }
QHeaderView::section { background: #242a24; color: #b7c1af; border: none; padding: 8px; }
QScrollBar:vertical { background: #1b1e1b; width: 9px; margin: 0; }
QScrollBar::handle:vertical { background: #4a5446; border-radius: 4px; min-height: 28px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
"""
