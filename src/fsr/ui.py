"""Shared Windows controls using the active Qt palette."""

from PySide6 import QtCore as C, QtGui as G, QtWidgets as W


def icon(widget, glyph, fallback):
    family = "Segoe Fluent Icons"
    if family not in G.QFontDatabase.families():
        return widget.style().standardIcon(getattr(W.QStyle, fallback))
    result = G.QIcon()
    for mode, role in [
        (G.QIcon.Normal, G.QPalette.ButtonText),
        (G.QIcon.Selected, G.QPalette.HighlightedText),
    ]:
        pix = G.QPixmap(48, 48)
        pix.fill(C.Qt.transparent)
        p = G.QPainter(pix)
        font = G.QFont(family)
        font.setPixelSize(42)
        p.setFont(font)
        p.setPen(widget.palette().color(role))
        if glyph == "\ue71a":
            p.fillRect(C.QRect(8, 8, 32, 32), p.pen().color())
        else:
            p.drawText(pix.rect(), C.Qt.AlignCenter, glyph)
        p.end()
        result.addPixmap(pix, mode)
    return result


def disclosure(text):
    button = W.QToolButton()
    button.setText(text)
    button.setToolButtonStyle(C.Qt.ToolButtonTextBesideIcon)
    button.setCheckable(True)
    button.setArrowType(C.Qt.RightArrow)
    button.setAutoRaise(True)
    button.toggled.connect(
        lambda checked: button.setArrowType(C.Qt.DownArrow if checked else C.Qt.RightArrow)
    )
    return button


def theme(widget):
    pt = max(9, widget.font().pointSize())
    return (
        f"""
    QLabel#title,QLabel#stage {{font-size:{round(pt * 1.45)}pt;font-weight:600}}
    QLabel#clock {{font-size:{round(pt * 2.35)}pt;font-weight:600}}
    """
        + """
    QLabel#caption {font-weight:600}
    QFrame#rail, QWidget#foot {background:palette(alternate-base)}
    QTabWidget::pane {border:0}
    QTabBar::tab {background:palette(window);padding:10px 15px;border-bottom:3px solid transparent}
    QTabBar::tab:selected {border-bottom-color:palette(highlight);font-weight:600}
    QTabBar::tab:hover {background:palette(alternate-base)}
    QTreeWidget::item {padding:6px 2px}
    QTreeWidget::item:selected {color:palette(highlighted-text);background:palette(highlight)}
    QPushButton {padding:5px 9px;min-height:20px}
    QPushButton#primary:enabled {background:palette(highlight);color:palette(highlighted-text);font-weight:600;border-radius:4px}
    QPushButton#save {border:1px solid palette(text);border-radius:5px;font-weight:600;min-height:30px}
    QPushButton#primary:hover,QPushButton#save:hover {border:2px solid palette(mid)}
    QPushButton#primary:pressed,QPushButton#save:pressed {background:palette(text);color:palette(base)}
    QPushButton:focus,QToolButton:focus,QLineEdit:focus,QComboBox:focus,QPlainTextEdit:focus,QTabBar:focus {border:2px solid palette(highlight)}
    QPushButton#primary:focus {border:2px solid palette(text)}
    """
    )
