# Execute DAT callbacks (File = scripts/cook_driver.py, Sync to File = On).
#
# TouchDesigner only cooks operators that something is viewing. The particle simulation is a
# feedback loop, so it must advance exactly once per frame even when OUT is not on screen
# (network editor showing another COMP, Perform mode without a window, ...).
# Pulling OUT cooks render -> sel_pos/sel_col/sel_streak -> sim; sel_vel is pulled explicitly
# because only fb_vel (a feedback target, which does not pull) depends on it.
# It also feeds mouse drags in `manual_view` to the free camera (scripts/manual_nav.py) and
# places the interior camera (scripts/view_cam.py).

PULL = ("OUT", "sel_vel")


def onFrameStart(frame):
    root = me.parent()
    nav = root.op("manual_nav")
    if nav is not None:
        nav.module.update(root)
    view = root.op("view_cam")
    if view is not None:
        view.module.update(root)
    hud = root.op("hud")
    if hud is not None:
        hud.module.update(root)
    for name in PULL:
        o = root.op(name)
        if o is not None:
            o.cook()
    return
