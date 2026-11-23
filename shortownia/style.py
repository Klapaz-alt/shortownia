STYLE = """
QWidget { background: #141a20; color: #e8edf1; font-family: 'Segoe UI'; font-size: 13px; }
QMainWindow, QWidget#shell { background: #141a20; }
QFrame#top, QFrame#footer { background: #1a222a; }
QFrame#top { border-bottom: 1px solid #2c3843; }
QFrame#footer { border-top: 1px solid #2c3843; }
QFrame#panel { background: #1a222a; border: 1px solid #2c3843; border-radius: 12px; }
QWidget#panelBody, QLabel, QCheckBox { background: transparent; }
QLabel#brand { color: #d4f48a; font-size: 25px; font-weight: 750; }
QLabel#heading { color: #f4f7f8; font-size: 17px; font-weight: 650; }
QLabel#section { color: #b4c3cc; font-size: 12px; font-weight: 650; }
QLabel#quiet { color: #a9bac5; }
QLabel#blankTitle { color: #e8edf1; font-size: 23px; font-weight: 650; }
QLabel:disabled { color: #778692; }
QPushButton, QComboBox, QLineEdit {
    padding: 7px 10px; min-height: 20px; border: 1px solid #3b4a57;
    border-radius: 7px; background: #202b34;
}
QPushButton:hover, QComboBox:hover { background: #2b3945; border-color: #637989; }
QPushButton:focus, QComboBox:focus, QLineEdit:focus { border: 1px solid #d4f48a; }
QPushButton:disabled, QComboBox:disabled, QLineEdit:disabled {
    color: #74838d; border-color: #2b3741; background: #222a31;
}
QPushButton#primary { background: #d4f48a; border: 1px solid #d4f48a; color: #18210e; font-weight: 750; }
QPushButton#primary:hover { background: #e6fbae; }
QPushButton#primary:disabled { background: #2e3a29; color: #a5af9e; border-color: #3d4d33; }
QPushButton#tab:checked { background: #374632; color: #ebfacd; border-color: #71865b; }
QListWidget, QTableWidget { background: #141a20; border: 1px solid #2c3843; border-radius: 7px; outline: none; }
QListWidget::item { padding: 9px 8px; border-bottom: 1px solid #26323c; }
QListWidget::item:selected { background: #334431; color: #f1fbe2; }
QListWidget::item:hover:!selected { background: #232f39; }
QHeaderView::section { background: #232e38; color: #b4c3cc; border: none; padding: 5px; }
QTableWidget::item:selected { background: #334431; color: #f1fbe2; }
QScrollArea { background: transparent; border: none; }
QScrollBar:vertical { background: #1c252d; width: 10px; margin: 0; }
QScrollBar::handle:vertical { background: #526471; min-height: 24px; border-radius: 4px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
QSlider::groove:horizontal { height: 4px; border-radius: 2px; background: #3b4a57; }
QSlider::sub-page:horizontal { background: #b9d676; border-radius: 2px; }
QSlider::handle:horizontal { background: #d4f48a; width: 13px; margin: -5px 0; border-radius: 6px; }
QProgressBar { background: #26333f; border: none; border-radius: 4px; max-height: 7px; }
QProgressBar::chunk { background: #d4f48a; border-radius: 4px; }
QFrame#viewer, QWidget#blank { background: #0c1116; border-radius: 8px; }
QVideoWidget { background: #0c1116; }
"""
