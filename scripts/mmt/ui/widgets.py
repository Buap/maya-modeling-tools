"""Reusable widgets: collapsible sections, tool buttons, generated option panels."""

from mmt.core.qt import QtCore, QtGui, QtWidgets, icon as _icon, letter_icon
from mmt.core import options as opt

ACCENT = "#5285a6"
BG_PANEL = "#3e3e3e"
BG_BUTTON = "#5d5d5d"
BG_HEADER = "#484848"


class CollapsibleSection(QtWidgets.QWidget):
    """A category header with a triangle and a grid of tool buttons below."""

    def __init__(self, title, parent=None):
        super(CollapsibleSection, self).__init__(parent)
        self.title = title
        self._expanded = True

        self.header = QtWidgets.QToolButton(self)
        self.header.setText("  " + title)
        self.header.setCheckable(True)
        self.header.setChecked(True)
        self.header.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        self.header.setArrowType(QtCore.Qt.DownArrow)
        self.header.setSizePolicy(QtWidgets.QSizePolicy.Expanding,
                                  QtWidgets.QSizePolicy.Fixed)
        self.header.setStyleSheet(
            "QToolButton { background: %s; border: none; padding: 4px;"
            " color: #d0d0d0; font-weight: bold; text-align: left; }"
            "QToolButton:hover { background: #545454; }" % BG_HEADER)
        self.header.toggled.connect(self._on_toggled)

        self.body = QtWidgets.QWidget(self)
        self.grid = QtWidgets.QGridLayout(self.body)
        self.grid.setContentsMargins(2, 3, 2, 3)
        self.grid.setSpacing(3)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.header)
        layout.addWidget(self.body)

    def _on_toggled(self, checked):
        self._expanded = checked
        self.header.setArrowType(QtCore.Qt.DownArrow if checked else QtCore.Qt.RightArrow)
        self.body.setVisible(checked)

    def clear_grid(self):
        while self.grid.count():
            self.grid.takeAt(0)


class ToolButton(QtWidgets.QWidget):
    """Icon + label button with a small option-box toggle on its right."""

    executed = QtCore.Signal()
    options_toggled = QtCore.Signal(bool)

    def __init__(self, tool_class, parent=None):
        super(ToolButton, self).__init__(parent)
        self.tool_class = tool_class

        ico = _icon(tool_class.icon)
        if ico.isNull():
            ico = letter_icon(tool_class.label)

        self.button = QtWidgets.QToolButton(self)
        self.button.setText(tool_class.label)
        self.button.setIcon(ico)
        self.button.setIconSize(QtCore.QSize(22, 22))
        self.button.setToolButtonStyle(QtCore.Qt.ToolButtonTextBesideIcon)
        self.button.setSizePolicy(QtWidgets.QSizePolicy.Expanding,
                                  QtWidgets.QSizePolicy.Fixed)
        self.button.setMinimumHeight(30)
        self.button.setToolTip(tool_class.tooltip or tool_class.label)
        self.button.clicked.connect(self.executed.emit)

        self.option_box = QtWidgets.QToolButton(self)
        self.option_box.setCheckable(bool(tool_class.options))
        self.option_box.setEnabled(bool(tool_class.options))
        self.option_box.setText(u"□")
        self.option_box.setFixedWidth(16)
        self.option_box.setMinimumHeight(30)
        self.option_box.setToolTip("Tool settings")
        self.option_box.toggled.connect(self.options_toggled.emit)

        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(1)
        layout.addWidget(self.button)
        layout.addWidget(self.option_box)

        self.setStyleSheet(
            "QToolButton { background: %s; border: 1px solid #3a3a3a;"
            " border-radius: 2px; color: #e0e0e0; padding: 2px 4px; text-align: left; }"
            "QToolButton:hover { background: #6e6e6e; }"
            "QToolButton:pressed { background: %s; }"
            "QToolButton:checked { background: %s; }"
            "QToolButton:disabled { color: #808080; }" % (BG_BUTTON, ACCENT, ACCENT))

    def matches(self, text):
        if not text:
            return True
        text = text.lower()
        haystack = " ".join([self.tool_class.label, self.tool_class.name,
                             self.tool_class.category, self.tool_class.tooltip]).lower()
        return text in haystack


class OptionPanel(QtWidgets.QFrame):
    """Settings panel generated from a tool's ``options`` declaration."""

    changed = QtCore.Signal(dict)
    applied = QtCore.Signal(dict)
    live_toggled = QtCore.Signal(bool)

    def __init__(self, tool_class, parent=None):
        super(OptionPanel, self).__init__(parent)
        self.tool_class = tool_class
        self._widgets = {}
        self._muted = False

        self.setFrameShape(QtWidgets.QFrame.StyledPanel)
        self.setStyleSheet(
            "QFrame { background: %s; border: 1px solid #333; border-radius: 2px; }"
            "QLabel { color: #c8c8c8; border: none; }"
            "QCheckBox { color: #c8c8c8; border: none; }" % BG_PANEL)

        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(6, 5, 6, 5)
        outer.setSpacing(4)

        if tool_class.tooltip:
            hint = QtWidgets.QLabel(tool_class.tooltip)
            hint.setWordWrap(True)
            hint.setStyleSheet("color: #9a9a9a; border: none;")
            outer.addWidget(hint)

        form = QtWidgets.QGridLayout()
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(6)
        form.setVerticalSpacing(3)
        form.setColumnStretch(1, 1)
        outer.addLayout(form)

        values = tool_class.stored_values()
        for row, option in enumerate(tool_class.options):
            self._add_row(form, row, option, values.get(option.name, option.default))

        footer = QtWidgets.QHBoxLayout()
        footer.setContentsMargins(0, 2, 0, 0)
        footer.setSpacing(4)

        self.live_check = QtWidgets.QCheckBox("Live")
        self.live_check.setToolTip(
            "Update the mesh while you drag the sliders.\n"
            "The result is only committed to the undo queue when you press Apply.")
        self.live_check.setEnabled(bool(tool_class.supports_preview))
        self.live_check.toggled.connect(self.live_toggled.emit)
        footer.addWidget(self.live_check)
        footer.addStretch(1)

        reset_button = QtWidgets.QPushButton("Reset")
        reset_button.setToolTip("Restore the factory defaults")
        reset_button.clicked.connect(self._on_reset)
        footer.addWidget(reset_button)

        apply_button = QtWidgets.QPushButton("Apply")
        apply_button.setDefault(True)
        apply_button.clicked.connect(lambda: self.applied.emit(self.values()))
        footer.addWidget(apply_button)

        for button in (reset_button, apply_button):
            button.setStyleSheet(
                "QPushButton { background: #5d5d5d; border: 1px solid #3a3a3a;"
                " border-radius: 2px; color: #e0e0e0; padding: 3px 10px; }"
                "QPushButton:hover { background: #6e6e6e; }"
                "QPushButton:pressed { background: %s; }" % ACCENT)

        outer.addLayout(footer)
        self._update_enabled_states()

    # -- row construction --------------------------------------------------

    def _add_row(self, form, row, option, value):
        if option.kind == opt.BOOL:
            check = QtWidgets.QCheckBox(option.label)
            check.setChecked(bool(value))
            check.setToolTip(option.tooltip)
            check.toggled.connect(self._on_change)
            form.addWidget(check, row, 0, 1, 3)
            self._widgets[option.name] = (option, check, None)
            return

        label = QtWidgets.QLabel(option.label)
        label.setToolTip(option.tooltip)
        form.addWidget(label, row, 0)

        if option.kind == opt.ENUM:
            combo = QtWidgets.QComboBox()
            combo.addItems(option.items)
            combo.setCurrentIndex(int(value))
            combo.setToolTip(option.tooltip)
            combo.currentIndexChanged.connect(self._on_change)
            form.addWidget(combo, row, 1, 1, 2)
            self._widgets[option.name] = (option, combo, None)
            return

        slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        slider.setToolTip(option.tooltip)
        if option.kind == opt.INT:
            spin = QtWidgets.QSpinBox()
            spin.setRange(int(option.minimum), int(option.maximum))
            spin.setValue(int(value))
            slider.setRange(int(option.minimum), int(option.maximum))
            slider.setValue(int(value))
        else:
            spin = QtWidgets.QDoubleSpinBox()
            spin.setDecimals(option.decimals)
            spin.setRange(float(option.minimum), float(option.maximum))
            spin.setSingleStep((option.maximum - option.minimum) / 100.0)
            spin.setValue(float(value))
            slider.setRange(0, 1000)
            slider.setValue(self._to_slider(option, float(value)))
        spin.setToolTip(option.tooltip)
        spin.setFixedWidth(64)
        spin.setButtonSymbols(QtWidgets.QAbstractSpinBox.NoButtons)

        slider.valueChanged.connect(lambda v, o=option: self._slider_moved(o, v))
        spin.valueChanged.connect(lambda v, o=option: self._spin_changed(o, v))

        form.addWidget(slider, row, 1)
        form.addWidget(spin, row, 2)
        self._widgets[option.name] = (option, spin, slider)

    @staticmethod
    def _to_slider(option, value):
        span = float(option.maximum) - float(option.minimum)
        if span <= 0:
            return 0
        return int(round((value - option.minimum) / span * 1000.0))

    @staticmethod
    def _from_slider(option, value):
        span = float(option.maximum) - float(option.minimum)
        return float(option.minimum) + span * (value / 1000.0)

    # -- value plumbing ----------------------------------------------------

    def _slider_moved(self, option, raw):
        if self._muted:
            return
        _, spin, slider = self._widgets[option.name]
        value = raw if option.kind == opt.INT else self._from_slider(option, raw)
        self._muted = True
        spin.setValue(value)
        self._muted = False
        self._on_change()

    def _spin_changed(self, option, value):
        if self._muted:
            return
        _, spin, slider = self._widgets[option.name]
        self._muted = True
        slider.setValue(int(value) if option.kind == opt.INT
                        else self._to_slider(option, float(value)))
        self._muted = False
        self._on_change()

    def _on_change(self, *_args):
        if self._muted:
            return
        self._update_enabled_states()
        values = self.values()
        self.tool_class.store_values(values)
        self.changed.emit(values)

    def _on_reset(self):
        defaults = self.tool_class.reset_values()
        self.set_values(defaults)
        self._on_change()

    def _update_enabled_states(self):
        current = self.values()
        for name, (option, widget, slider) in self._widgets.items():
            if not option.enabled_by:
                continue
            other, expected = option.enabled_by
            actual = current.get(other)
            accepted = expected if isinstance(expected, (list, tuple, set)) else (expected,)
            enabled = actual in accepted
            widget.setEnabled(enabled)
            if slider is not None:
                slider.setEnabled(enabled)

    def values(self):
        out = {}
        for name, (option, widget, _slider) in self._widgets.items():
            if option.kind == opt.BOOL:
                out[name] = widget.isChecked()
            elif option.kind == opt.ENUM:
                out[name] = widget.currentIndex()
            elif option.kind == opt.INT:
                out[name] = int(widget.value())
            else:
                out[name] = float(widget.value())
        return out

    def set_values(self, values):
        self._muted = True
        try:
            for name, value in values.items():
                entry = self._widgets.get(name)
                if entry is None:
                    continue
                option, widget, slider = entry
                if option.kind == opt.BOOL:
                    widget.setChecked(bool(value))
                elif option.kind == opt.ENUM:
                    widget.setCurrentIndex(int(value))
                else:
                    widget.setValue(int(value) if option.kind == opt.INT else float(value))
                    if slider is not None:
                        slider.setValue(int(value) if option.kind == opt.INT
                                        else self._to_slider(option, float(value)))
        finally:
            self._muted = False
        self._update_enabled_states()

    @property
    def live(self):
        return self.live_check.isChecked()

    def set_live(self, state):
        self.live_check.setChecked(bool(state))
