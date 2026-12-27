"""Tool option descriptors and their persistence in Maya optionVars."""

import maya.cmds as cmds

FLOAT = "float"
INT = "int"
BOOL = "bool"
ENUM = "enum"
LABEL = "label"


class Option(object):
    """One user-facing setting of a tool.

    The toolbox builds a widget from this description, remembers the value in
    an optionVar and passes it to :meth:`ModelingTool.execute` as a keyword
    argument named ``name``.

    Args:
        name: keyword argument name, e.g. ``"iterations"``.
        label: text shown in the UI.
        default: default value.
        kind: one of ``FLOAT``, ``INT``, ``BOOL``, ``ENUM``, ``LABEL``.
        minimum / maximum: numeric range (float and int kinds).
        items: list of display strings (enum kind).  The value passed to
            ``execute`` is the integer index.
        tooltip: hover help.
        decimals: spinbox precision (float kind).
        enabled_by: ``(other_option_name, expected_value)``.  The widget is
            greyed out unless the other option currently holds that value.
            ``expected_value`` may also be a list/tuple of accepted values.
    """

    __slots__ = ("name", "label", "default", "kind", "minimum", "maximum",
                 "items", "tooltip", "decimals", "enabled_by")

    def __init__(self, name, label, default, kind=FLOAT, minimum=None, maximum=None,
                 items=None, tooltip="", decimals=3, enabled_by=None):
        self.name = name
        self.label = label
        self.default = default
        self.kind = kind
        self.minimum = minimum
        self.maximum = maximum
        self.items = list(items) if items else []
        self.tooltip = tooltip
        self.decimals = decimals
        self.enabled_by = enabled_by

    def clamp(self, value):
        """Coerce ``value`` into this option's type and range."""
        try:
            if self.kind == FLOAT:
                value = float(value)
            elif self.kind in (INT, ENUM):
                value = int(value)
            elif self.kind == BOOL:
                value = bool(value)
        except (TypeError, ValueError):
            return self.default
        if self.kind in (FLOAT, INT):
            if self.minimum is not None:
                value = max(self.minimum, value)
            if self.maximum is not None:
                value = min(self.maximum, value)
        elif self.kind == ENUM and self.items:
            value = max(0, min(len(self.items) - 1, value))
        return value


def _key(tool_name, option_name):
    return "mmt_{0}_{1}".format(tool_name, option_name)


def load(tool_name, opts):
    """Return ``{option_name: stored_or_default_value}``."""
    values = {}
    for opt in opts:
        if opt.kind == LABEL:
            continue
        key = _key(tool_name, opt.name)
        if cmds.optionVar(exists=key):
            values[opt.name] = opt.clamp(cmds.optionVar(query=key))
        else:
            values[opt.name] = opt.default
    return values


def save(tool_name, opts, values):
    """Persist ``values`` so they survive a Maya restart."""
    by_name = dict((o.name, o) for o in opts)
    for name, value in values.items():
        opt = by_name.get(name)
        if opt is None or opt.kind == LABEL:
            continue
        key = _key(tool_name, name)
        value = opt.clamp(value)
        if opt.kind == FLOAT:
            cmds.optionVar(floatValue=(key, float(value)))
        else:
            cmds.optionVar(intValue=(key, int(value)))


def reset(tool_name, opts):
    """Forget stored values; returns the defaults."""
    for opt in opts:
        key = _key(tool_name, opt.name)
        if cmds.optionVar(exists=key):
            cmds.optionVar(remove=key)
    return dict((o.name, o.default) for o in opts if o.kind != LABEL)
