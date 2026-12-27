"""Qt binding shim.

Maya 2022-2024 ship PySide2 (Qt5), Maya 2025+ ships PySide6 (Qt6).
Import Qt through this module so the toolkit runs on both.
"""

QT_BINDING = None

try:
    from PySide6 import QtCore, QtGui, QtWidgets  # noqa: F401
    from shiboken6 import wrapInstance, getCppPointer  # noqa: F401
    QT_BINDING = "PySide6"
except ImportError:  # pragma: no cover - depends on Maya version
    from PySide2 import QtCore, QtGui, QtWidgets  # noqa: F401
    from shiboken2 import wrapInstance, getCppPointer  # noqa: F401
    QT_BINDING = "PySide2"

# QAction moved from QtWidgets (Qt5) to QtGui (Qt6).
QAction = getattr(QtGui, "QAction", None) or QtWidgets.QAction

import maya.OpenMayaUI as omui


def maya_main_window():
    """Return Maya's main window as a QWidget (or None outside the GUI)."""
    ptr = omui.MQtUtil.mainWindow()
    if ptr is None:
        return None
    return wrapInstance(int(ptr), QtWidgets.QWidget)


def icon(name):
    """Build a QIcon from a Maya resource name or an absolute file path.

    ``name`` may be ``"polySmooth.png"``, ``":/polySmooth.png"`` or a path on
    disk.  Returns a null QIcon when nothing matches, which callers can test
    with ``isNull()``.
    """
    if not name:
        return QtGui.QIcon()
    candidates = [name]
    if not name.startswith(":") and "/" not in name and "\\" not in name:
        base = name if name.endswith(".png") else name + ".png"
        candidates = [":/" + base, ":/" + name, name]
    for cand in candidates:
        ico = QtGui.QIcon(cand)
        if not ico.isNull() and ico.availableSizes():
            return ico
    return QtGui.QIcon()


def letter_icon(text, size=24, bg="#5d5d5d", fg="#e8e8e8"):
    """Fallback icon: the first letters of ``text`` drawn on a rounded chip."""
    pix = QtGui.QPixmap(size, size)
    pix.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(pix)
    painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
    painter.setPen(QtCore.Qt.NoPen)
    painter.setBrush(QtGui.QColor(bg))
    painter.drawRoundedRect(1, 1, size - 2, size - 2, 4, 4)
    font = painter.font()
    font.setPixelSize(int(size * 0.55))
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QtGui.QColor(fg))
    painter.drawText(pix.rect(), QtCore.Qt.AlignCenter, (text or "?")[:2].upper())
    painter.end()
    return QtGui.QIcon(pix)
