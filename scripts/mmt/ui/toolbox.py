"""The dockable MMT toolbox panel."""

import os
import subprocess
import sys

import maya.cmds as cmds
import maya.api.OpenMaya as om
from maya.app.general.mayaMixin import MayaQWidgetDockableMixin

from mmt.core.qt import QtCore, QtWidgets
from mmt.core import registry
from mmt.ui.widgets import CollapsibleSection, ToolButton, OptionPanel

_INSTANCE = None


def _plural(count, singular, plural=None):
    return "%d %s" % (count, singular if count == 1 else (plural or singular + "s"))


class ToolboxWidget(MayaQWidgetDockableMixin, QtWidgets.QWidget):
    """Category-grouped buttons for every registered tool.

    Clicking a button runs the tool with its stored settings.  The small box
    on the right of a button opens the generated settings panel, which can
    drive an interactive preview for tools that support it.
    """

    OBJECT_NAME = "MmtToolbox"
    WORKSPACE_CONTROL = OBJECT_NAME + "WorkspaceControl"

    def __init__(self, parent=None):
        super(ToolboxWidget, self).__init__(parent)
        self.setObjectName(self.OBJECT_NAME)
        self.setWindowTitle("Modeling Tools")
        self.setMinimumWidth(220)

        self._instances = {}      # tool name -> tool instance
        self._sections = []       # (CollapsibleSection, [ToolButton])
        self._panels = {}         # tool name -> OptionPanel
        self._open = set()        # tool names with an expanded panel
        self._preview = None      # {"tool": instance, "state": ...}
        self._script_job = None

        self._build_ui()
        self.refresh()
        self._install_script_job()

    # -- construction ------------------------------------------------------

    def _build_ui(self):
        self.setStyleSheet("QWidget { background: #444444; }")

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(3, 3, 3, 3)
        root.setSpacing(3)

        top = QtWidgets.QHBoxLayout()
        top.setSpacing(3)

        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText("Filter tools...")
        self.search.setClearButtonEnabled(True)
        self.search.setStyleSheet(
            "QLineEdit { background: #2b2b2b; border: 1px solid #2a2a2a;"
            " border-radius: 2px; color: #dcdcdc; padding: 3px 5px; }")
        self.search.textChanged.connect(lambda _t: self._relayout())
        top.addWidget(self.search, 1)

        self.menu_button = QtWidgets.QToolButton()
        self.menu_button.setText(u"⋮")
        self.menu_button.setFixedWidth(20)
        self.menu_button.setPopupMode(QtWidgets.QToolButton.InstantPopup)
        self.menu_button.setStyleSheet(
            "QToolButton { background: #5d5d5d; border: 1px solid #3a3a3a;"
            " border-radius: 2px; color: #e0e0e0; }"
            "QToolButton::menu-indicator { image: none; }"
            "QToolButton:hover { background: #6e6e6e; }")
        menu = QtWidgets.QMenu(self.menu_button)
        menu.addAction("Reload tools", self._on_reload)
        menu.addAction("Open my tools folder", self._on_open_user_folder)
        menu.addSeparator()
        menu.addAction("Reset all settings", self._on_reset_all)
        self.menu_button.setMenu(menu)
        top.addWidget(self.menu_button)

        root.addLayout(top)

        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.container = QtWidgets.QWidget()
        self.container_layout = QtWidgets.QVBoxLayout(self.container)
        self.container_layout.setContentsMargins(0, 0, 0, 0)
        self.container_layout.setSpacing(2)
        self.container_layout.addStretch(1)
        self.scroll.setWidget(self.container)
        root.addWidget(self.scroll, 1)

        self.status = QtWidgets.QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color: #9a9a9a; padding: 1px 3px;")
        root.addWidget(self.status)

    def refresh(self):
        """Rebuild the button list from the registry."""
        self._end_preview()
        for section, _buttons in self._sections:
            section.setParent(None)
            section.deleteLater()
        self._sections = []
        self._panels = {}
        self._open = set()
        self._instances = {}

        registry.discover()
        for category, tool_classes in registry.by_category():
            section = CollapsibleSection(category, self.container)
            buttons = []
            for tool_class in tool_classes:
                button = ToolButton(tool_class, section.body)
                button.executed.connect(
                    lambda tc=tool_class: self._run_tool(tc))
                button.options_toggled.connect(
                    lambda state, tc=tool_class: self._toggle_panel(tc, state))
                buttons.append(button)
            self._sections.append((section, buttons))
            self.container_layout.insertWidget(self.container_layout.count() - 1, section)

        errors = registry.load_errors()
        if errors:
            self._set_status("%d tool file(s) failed to load -- see the script "
                             "editor." % len(errors), warning=True)
        else:
            tools = sum(len(b) for _s, b in self._sections)
            self._set_status("%s in %s." % (_plural(tools, "tool"),
                                            _plural(len(self._sections), "category", "categories")))
        self._relayout()

    def _relayout(self):
        """Re-pack the grids, honouring the filter and open option panels."""
        text = self.search.text().strip()
        for section, buttons in self._sections:
            section.clear_grid()
            visible = 0
            row = column = 0
            for button in buttons:
                if not button.matches(text):
                    button.hide()
                    continue
                button.show()
                visible += 1
                section.grid.addWidget(button, row, column)
                column += 1
                if column >= 2:
                    column = 0
                    row += 1
                name = button.tool_class.name
                if name in self._open:
                    if column != 0:
                        column = 0
                        row += 1
                    panel = self._panels.get(name)
                    if panel is not None:
                        panel.show()
                        section.grid.addWidget(panel, row, 0, 1, 2)
                        row += 1
            section.setVisible(visible > 0)

    # -- tool instances ----------------------------------------------------

    def _instance(self, tool_class):
        inst = self._instances.get(tool_class.name)
        if inst is None:
            inst = tool_class()
            self._instances[tool_class.name] = inst
        return inst

    # -- option panels -----------------------------------------------------

    def _toggle_panel(self, tool_class, state):
        name = tool_class.name
        if state:
            if name not in self._panels:
                panel = OptionPanel(tool_class, self.container)
                panel.changed.connect(lambda values, tc=tool_class: self._on_values(tc, values))
                panel.applied.connect(lambda values, tc=tool_class: self._on_apply(tc, values))
                panel.live_toggled.connect(lambda live, tc=tool_class: self._on_live(tc, live))
                self._panels[name] = panel
            self._open.add(name)
        else:
            self._open.discard(name)
            panel = self._panels.get(name)
            if panel is not None:
                if panel.live:
                    panel.set_live(False)
                panel.hide()
                panel.setParent(self.container)
        self._relayout()

    # -- preview lifecycle -------------------------------------------------

    def _start_preview(self, tool):
        self._end_preview()
        try:
            state = tool.capture()
        except Exception as exc:
            self._set_status("Preview unavailable: %s" % exc, warning=True)
            return False
        if not state:
            self._set_status("Nothing selected -- select components first.", warning=True)
            return False
        self._preview = {"tool": tool, "state": state}
        return True

    def _end_preview(self, discard=True):
        if not self._preview:
            return
        preview, self._preview = self._preview, None
        if discard:
            try:
                preview["tool"].restore(preview["state"])
            except Exception as exc:
                om.MGlobal.displayWarning("[mmt] could not restore preview: %s" % exc)

    def _on_live(self, tool_class, live):
        tool = self._instance(tool_class)
        if live:
            if self._start_preview(tool):
                panel = self._panels.get(tool_class.name)
                if panel is not None:
                    self._on_values(tool_class, panel.values())
            else:
                panel = self._panels.get(tool_class.name)
                if panel is not None:
                    panel.set_live(False)
        else:
            self._end_preview()

    def _on_values(self, tool_class, values):
        if not self._preview:
            return
        if self._preview["tool"].name != tool_class.name:
            return
        try:
            self._preview["tool"].preview(self._preview["state"], **values)
        except Exception as exc:
            self._set_status("Preview failed: %s" % exc, warning=True)
            raise

    def _on_apply(self, tool_class, values):
        tool = self._instance(tool_class)
        panel = self._panels.get(tool_class.name)
        was_live = bool(panel and panel.live)
        if self._preview and self._preview["tool"].name == tool_class.name:
            self._end_preview(discard=True)
        try:
            result = tool.run(**values)
        except Exception as exc:
            self._set_status("%s failed: %s" % (tool_class.label, exc), warning=True)
            raise
        self._set_status("%s applied." % tool_class.label if result
                         else "%s: nothing changed." % tool_class.label)
        if was_live:
            self._start_preview(tool)

    def _run_tool(self, tool_class):
        tool = self._instance(tool_class)
        panel = self._panels.get(tool_class.name)
        was_live = bool(panel and panel.live)
        self._end_preview(discard=True)
        try:
            result = tool.run()
        except Exception as exc:
            self._set_status("%s failed: %s" % (tool_class.label, exc), warning=True)
            raise
        self._set_status("%s applied." % tool_class.label if result
                         else "%s: nothing changed." % tool_class.label)
        if was_live:
            self._start_preview(tool)

    # -- selection tracking ------------------------------------------------

    def _install_script_job(self):
        self._remove_script_job()
        try:
            self._script_job = cmds.scriptJob(
                event=["SelectionChanged", self._on_selection_changed], killWithScene=False)
        except Exception:
            self._script_job = None

    def _remove_script_job(self):
        if self._script_job and cmds.scriptJob(exists=self._script_job):
            try:
                cmds.scriptJob(kill=self._script_job, force=True)
            except Exception:
                pass
        self._script_job = None

    def _on_selection_changed(self):
        """Re-base a running preview on the new selection."""
        if not self._preview:
            return
        tool = self._preview["tool"]
        self._end_preview(discard=True)
        panel = self._panels.get(tool.name)
        if panel is not None and panel.live:
            if self._start_preview(tool):
                self._on_values(type(tool), panel.values())

    # -- menu actions ------------------------------------------------------

    def _on_reload(self):
        registry.discover(force=True)
        self.refresh()
        self._set_status("Tools reloaded.")

    def _on_open_user_folder(self):
        path = registry.user_tool_dir()
        try:
            if sys.platform.startswith("win"):
                os.startfile(path)  # noqa: S606
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
        except Exception as exc:
            self._set_status("Could not open %s (%s)" % (path, exc), warning=True)
            return
        self._set_status(path)

    def _on_reset_all(self):
        for section, buttons in self._sections:
            for button in buttons:
                button.tool_class.reset_values()
        for name, panel in self._panels.items():
            panel.set_values(registry.get(name).stored_values())
        self._set_status("All tool settings reset to defaults.")

    # -- misc --------------------------------------------------------------

    def _set_status(self, message, warning=False):
        self.status.setText(message)
        self.status.setStyleSheet("color: %s; padding: 1px 3px;"
                                  % ("#d8a657" if warning else "#9a9a9a"))

    def dockCloseEventTriggered(self):
        self._end_preview(discard=True)
        self._remove_script_job()

    def closeEvent(self, event):
        self._end_preview(discard=True)
        self._remove_script_job()
        super(ToolboxWidget, self).closeEvent(event)


# -- module level entry points ---------------------------------------------

def show_toolbox():
    """Create (or raise) the dockable toolbox."""
    global _INSTANCE
    close_toolbox()
    _INSTANCE = ToolboxWidget()
    _INSTANCE.show(dockable=True, retain=False, area="right",
                   floating=False, width=280)
    return _INSTANCE


def close_toolbox():
    """Delete the toolbox and its workspace control if they exist."""
    global _INSTANCE
    if _INSTANCE is not None:
        try:
            _INSTANCE.dockCloseEventTriggered()
            _INSTANCE.setParent(None)
            _INSTANCE.deleteLater()
        except Exception:
            pass
        _INSTANCE = None
    control = ToolboxWidget.WORKSPACE_CONTROL
    if cmds.workspaceControl(control, exists=True):
        cmds.deleteUI(control, control=True)


def toolbox():
    """The live toolbox instance, or None."""
    return _INSTANCE
