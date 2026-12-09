# Parameter Execute DAT callbacks for the `scene` Base COMP
# (File = scripts/scene_parexec.py, Sync to File = On).
#
# - Resetsim pulse -> restart the particle simulation
# (track switching lives on /project1/tf24 itself: see track_parexec.py)


def _root(par):
    return par.owner.parent()


def onValueChange(par, prev):
    return


def onPulse(par):
    root = _root(par)
    if par.name == "Resetsim":
        for name in ("fb_pos", "fb_vel", "fb_hit"):
            fb = root.op(name)
            if fb is not None and hasattr(fb.par, "resetpulse"):
                fb.par.resetpulse.pulse()
    return


def onValuesChanged(changes):
    return


def onExpressionChange(par, val, prev):
    return


def onExportChange(par, val, prev):
    return


def onEnableChange(par, val, prev):
    return


def onModeChange(par, val, prev):
    return
