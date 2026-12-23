# Parameter Execute DAT callbacks for the /project1/tf24 Track page
# (File = scripts/track_parexec.py, Sync to File = On, OPs = /project1/tf24,
#  Parameters = Audiofile Csvfile Applytimeline Viewmode Interiorpose Interiorfov Interiordrift).
#
# - Audiofile changed  -> if the matching <name>_td_60fps.csv exists, Csvfile follows automatically
# - Csvfile changed    -> reload the CSV and set the timeline end to its row count
# - Applytimeline      -> re-apply the timeline range (e.g. after re-running the pipeline)
# - Viewmode / Interior* -> move the interior camera now (cook_driver only does it while the timeline plays)


def _sync(root):
    return root.op("timeline_sync").module


def onValueChange(par, prev):
    root = par.owner
    if par.name == "Viewmode" or par.name.startswith("Interior"):
        root.op("view_cam").module.update(root)
        return
    sync = _sync(root)
    if par.name == "Audiofile":
        csv = sync.paired_csv(par.eval(), project.folder)
        if csv is not None and csv != root.par.Csvfile.eval():
            root.par.Csvfile = csv  # fires onValueChange("Csvfile") -> apply_timeline
            return
        sync.apply_timeline(root)
    elif par.name == "Csvfile":
        n = sync.apply_timeline(root)
        print(f"[tf24] track: {root.par.Audiofile.eval()} + {par.eval()} -> frames 1..{n}")
    return


def onPulse(par):
    if par.name == "Applytimeline":
        _sync(par.owner).apply_timeline(par.owner)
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
