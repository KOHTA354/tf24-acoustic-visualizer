"""A stand-in for the `hou` module: records nodes, wires and parameters so the builder's logic can run without Houdini.

known=True: every parameter exists. known=False: only the spare parameters the builder adds itself exist, which walks
through every "not found, tell the user" branch.
"""

from __future__ import annotations

import types


class _Lang:
    Python, Hscript = "py", "hs"


class Template:
    def __init__(self, name="", label="", size=1, default_value=(), **_):
        self.n, self.l, self.default = name, label, default_value
        self.items = []

    def label(self):
        return self.l

    def addParmTemplate(self, t):
        self.items.append(t)

    append = addParmTemplate


class Parm:
    def __init__(self, node, name, value=None):
        self.node, self.name, self.value, self.ex, self.keys = node, name, value, None, []

    def lock(self, on):
        pass

    def tuple(self):
        return self.node.whole_tuple(self.name)

    def set(self, v):
        self.value = v

    def setExpression(self, e, lang=None):
        self.ex = e

    def expression(self):
        return self.ex

    def keyframes(self):
        return [1] if self.ex else self.keys

    def setKeyframe(self, k):
        self.keys.append((k.frame, k.value))

    def setKeyframes(self, keys):
        for k in keys:
            self.setKeyframe(k)

    def deleteAllKeyframes(self):
        self.ex = None

    def menuLabels(self):
        return ["Points", "Primitives", "Detail (only once)", "All Points", "CPU", "Explicit", "Frame Range"]

    def menuItems(self):
        return ["point", "primitive", "detail", "allpoint", "cpu", "explicit", "normal"]

    def pressButton(self):
        self.node.hou.log.append(("press", self.node.path(), self.name))


class ParmTuple(list):
    def set(self, values):
        for p, v in zip(self, values, strict=False):
            p.value = v
        self[0].value = tuple(values)

    def parmTemplate(self):
        return Template(self[0].name, self[0].name)


class Type:
    def __init__(self, name):
        self._n = name

    def name(self):
        return self._n

    def nameComponents(self):
        return ("", "", self._n.split("::")[0], "")


class Conn:
    def __init__(self, node, index):
        self._n, self._i = node, index

    def outputNode(self):
        return self._n

    def inputIndex(self):
        return self._i


class Node:
    def __init__(self, hou, parent, kind, name):
        self.hou, self._parent, self.kind, self._name = hou, parent, kind, name
        self.kids, self.inputs, self.parms = [], {}, {}
        if kind == "dopnet":
            self.createNode("output", "output")
        if kind == "solver":
            s = self.createNode("subnet", "d").createNode("subnet", "s")
            for n in ("Prev_Frame", "Input_1", "Input_2"):
                s.createNode("dopimport", n)

    def createNode(self, kind, name=None):
        if kind in self.hou.missing:
            raise self.hou.OperationFailed(kind)
        n = Node(self.hou, self, kind, name or kind)
        self.kids.append(n)
        return n

    def path(self):
        return (self._parent.path().rstrip("/") if self._parent else "") + "/" + self._name if self._parent else "/"

    def name(self):
        return self._name

    def type(self):
        return Type(self.kind)

    def parent(self):
        return self._parent

    def children(self):
        return tuple(self.kids)

    def allSubChildren(self):
        return tuple(x for k in self.kids for x in (k, *k.allSubChildren()))

    def destroy(self):
        self._parent.kids.remove(self)

    def setInput(self, i, n, out=0):
        self.inputs[i] = n

    def setNamedInput(self, name, n, out):
        self.inputs[name] = n

    def outputConnections(self):
        root = self
        while root._parent:
            root = root._parent
        return tuple(Conn(n, i) for n in root.allSubChildren() for i, s in n.inputs.items() if s is self)

    def parm(self, name):
        if name in self.parms:
            return self.parms[name]
        always = {"snippet", "tx", "ty", "tz", "rx", "ry", "rz", "execute"}
        if name in always and not (name == "snippet" and "wrangle" not in self.kind):
            return self.parms.setdefault(name, Parm(self, name))
        return self.parms.setdefault(name, Parm(self, name)) if self.hou.known and name != "snippet" else None

    def parmTuple(self, name):
        if name == "eye":
            return ParmTuple([self.parms.setdefault(f"eye{a}", Parm(self, f"eye{a}")) for a in "xyz"])
        p = None if name in ("f1", "f2", "f3") else self.parm(name)
        return ParmTuple([p]) if p else None

    def whole_tuple(self, name):  # like hou: parm("f2").tuple() is all of f1, f2, f3
        base = name.rstrip("123")
        return ParmTuple([self.parm(base + c) for c in "123"] if base == "f" else [self.parms[name]])

    def displayNode(self):
        return self.kids[0] if self.kids else None

    def parmTuples(self):
        return [ParmTuple([p]) for p in self.parms.values()]

    def parmTemplateGroup(self):
        return Template()

    def setParmTemplateGroup(self, g):
        for folder in g.items:
            for t in folder.items:
                self.parms[t.n] = Parm(self, t.n, t.default)

    def geometry(self):
        return types.SimpleNamespace(points=lambda: [])

    def errors(self):
        return ()

    warnings = errors

    def _nothing(self, *a, **k):
        return None

    cook = layoutChildren = setDisplayFlag = setRenderFlag = setMaterialFlag = _nothing

    def render(self, frame_range=None):
        self.hou.log.append(("render", frame_range))


class Keyframe:
    def setFrame(self, f):
        self.frame = f

    def setValue(self, v):
        self.value = v

    def setExpression(self, e, lang=None):
        self.e = e


class FakeHou(types.ModuleType):
    def __init__(self, known=True, missing=()):
        super().__init__("hou")
        self.known, self.missing, self.log = known, set(missing), []
        self.OperationFailed = type("OperationFailed", (Exception,), {})
        self.exprLanguage, self.Keyframe = _Lang, Keyframe
        self.FolderParmTemplate = self.StringParmTemplate = Template
        self.FloatParmTemplate = self.IntParmTemplate = Template
        self.root = Node(self, None, "root", "")
        self.root.createNode("obj", "obj")
        self.root.createNode("stage", "stage")
        self.playbar = types.SimpleNamespace(setFrameRange=lambda *a: None, setPlaybackRange=lambda *a: None)
        self.hipFile = types.SimpleNamespace(save=lambda p=None: self.log.append(("save", p)))

    def node(self, path):
        n = self.root
        for part in path.strip("/").split("/"):
            n = next((k for k in n.kids if k.name() == part), None)
            if n is None:
                return None
        return n

    def setFps(self, f):
        self.fps = f

    def setFrame(self, f):
        self.frame = f

    def licenseCategory(self):
        return "licenseCategoryType.Apprentice"

    def applicationVersionString(self):
        return "fake"
