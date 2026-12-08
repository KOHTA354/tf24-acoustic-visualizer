# Parameter Execute DAT callbacks for the `scene` Base COMP
# (File = scripts/scene_parexec.py, Sync to File = On).
#
# - Trackname changed  -> reload CSV / WAV and re-apply the timeline range
# - Applytimeline pulse -> re-apply the timeline range
# - Resetsim pulse      -> restart the particle simulation


def _root(par):
    return par.owner.parent()


def _apply(root):
    for name in ("csv_table",):
        dat = root.op(name)
        if dat is not None and hasattr(dat.par, "loadonstartpulse"):
            dat.par.loadonstartpulse.pulse()
    sync = root.op("timeline_sync")
    if sync is not None:
        sync.module.apply_timeline(root)


def onValueChange(par, prev):
    if par.name == "Trackname":
        _apply(_root(par))
    return


def onPulse(par):
    root = _root(par)
    if par.name == "Applytimeline":
        _apply(root)
    elif par.name == "Resetsim":
        for name in ("fb_pos", "fb_vel"):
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
