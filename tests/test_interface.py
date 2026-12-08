from demo_support import seed_demo,set_units
import math
import sys
import time
from pathlib import Path

import pytest
from PySide6.QtWidgets import QCheckBox, QDoubleSpinBox, QWidget
from PySide6.QtCore import QEvent, QSettings, Qt
from PySide6.QtGui import QKeyEvent, QMatrix4x4, QVector3D
from PySide6.QtWidgets import QApplication
from types import SimpleNamespace
from newton.model import KEY, joint_rows


def test_child_component_collision_rejects_plain_mesh_without_changing_model(panel):
    from newton.model import box,AddDemo
    group = box("Plain solid",(0,0,1),(1,1,1))
    vp = panel.app.viewport;vp.history.execute(AddDemo([group]));vp.scene.select([group]);panel.refresh()
    before = len(vp.history.undo_stack)
    panel.shape.setCurrentIndex(panel.shape.findData("compound"))
    assert group.ext[KEY]["shape"]=="box"
    assert panel.shape.currentData()=="box" and len(vp.history.undo_stack)==before
    panel.apply_profile(dict(name="Open assembly",body=dict(group.ext[KEY],shape="compound"),joint=None))
    assert group.ext[KEY]["shape"]=="box" and len(vp.history.undo_stack)==before


def test_mouse_wheel_scrolls_sidebar_instead_of_changing_dropdowns_and_numbers(panel):
    from PySide6.QtCore import QPoint,QPointF
    from PySide6.QtGui import QWheelEvent
    fields = (panel.shape,panel.drive,panel.mass,panel.coupling_editor.ratio)
    for field in fields:
        before = field.currentIndex() if hasattr(field,"currentIndex") else field.value()
        event = QWheelEvent(QPointF(5,5),QPointF(5,5),QPoint(),QPoint(0,-120),Qt.NoButton,Qt.NoModifier,
                            Qt.NoScrollPhase,False)
        QApplication.sendEvent(field,event)
        assert not event.isAccepted()
        assert before==(field.currentIndex() if hasattr(field,"currentIndex") else field.value())


def test_connect_tool_places_a_pin_and_sidebar_edits_it_live(panel,qtapp,monkeypatch):
    from newton.model import box,AddDemo
    from newton.connections import ConnectionTool
    a,b = box("Link",(.5,0,2),(1,.1,.1)),box("Anchor",(0,0,2),(.1,.1,.1),mode="static")
    set_units(panel,"mm")
    vp = panel.app.viewport;vp.history.execute(AddDemo([a,b]));vp.scene.select([a]);panel.refresh()
    assert all(panel.actions[k].isEnabled() for k in ("connect_ball","connect_hinge","connect_fixed"))
    before = len(vp.history.undo_stack);panel.actions["connect_hinge"].trigger()
    tool = vp.active_tool;assert type(tool).__name__=="ConnectionTool" and tool.kind=="hinge"
    monkeypatch.setattr(vp,"pick_group",lambda *args:b)
    ctx = SimpleNamespace(viewport=vp,screen=SimpleNamespace(x=lambda:100,y=lambda:100),world=QVector3D(0,0,2))
    tool.on_hover(ctx);assert tool.glow_group is None,"no target before the point is placed"
    tool.on_click(ctx);assert tool.claims_key(Qt.Key_Y,Qt.NoModifier)
    tool.on_key(vp,Qt.Key_Y,Qt.NoModifier);assert not a.ext[KEY].get("point_attachment")
    assert not tool.claims_key(Qt.Key_Y,Qt.NoModifier)
    tool.on_hover(ctx);assert tool.glow_group is b,"the final click's candidate is outlined"
    tool.on_click(ctx);qtapp.processEvents()
    assert a.ext[KEY]["point_attachment"]["target"]==b.uid
    assert a.ext[KEY]["point_attachment"]["axis"]==[0,1,0]
    assert len(vp.history.undo_stack)==before+1
    assert "reference" not in a.ext[KEY]
    panel.connection_editor.point[0].setValue(100)
    assert a.ext[KEY]["point_attachment"]["point"][0] == pytest.approx(.1)
    vp.history.undo();assert a.ext[KEY]["point_attachment"]["point"][0]==0


def test_connection_makes_the_body_movable_only_when_it_could_not_work_otherwise(panel):
    from newton.model import box,AddDemo
    from newton.connections import apply_connection
    vp = panel.app.viewport
    for source_mode,target_mode,expected in [("static","static","dynamic"),("ignore","static","dynamic"),
                                             ("static","dynamic","static"),("dynamic","static","dynamic")]:
        a,b = box("Link",(.5,0,2),(1,.1,.1),mode=source_mode),box("Anchor",(0,0,2),(.1,.1,.1),mode=target_mode)
        vp.history.execute(AddDemo([a,b]));vp.scene.select([a]);panel.refresh()
        before = len(vp.history.undo_stack)
        apply_connection(panel,a,dict(target=b.uid,point=[0,0,2],type="ball"),"Connection created.")
        assert a.ext[KEY]["mode"]==expected and a.ext[KEY]["point_attachment"]["type"]=="ball"
        message = panel.app.window.statusBar().currentMessage()
        assert message.startswith("Connection created.") and ("movable" in message)==(expected!=source_mode)
        assert len(vp.history.undo_stack)==before+1
        vp.history.undo()
        assert a.ext[KEY]["mode"]==source_mode and not a.ext[KEY].get("point_attachment")


def test_connection_to_an_excluded_body_is_refused(panel):
    from newton.model import box,AddDemo
    from newton.connections import connection_command
    a,b = box("Link",(.5,0,2),(1,.1,.1)),box("Anchor",(0,0,2),(.1,.1,.1),mode="ignore")
    panel.app.viewport.history.execute(AddDemo([a,b]))
    with pytest.raises(ValueError,match="participate"):
        connection_command(panel.app.scene,a,dict(target=b.uid,point=[0,0,2],type="ball"))


def test_connection_objects_mirror_connections_and_host_transforms_move_the_point(panel,qtapp):
    from core.history import MoveGroupCommand,RotateGroupCommand,DeleteGroupCommand
    from newton.model import box,AddDemo,AXES_LAYER,prepare
    from newton.connections import apply_connection
    from newton.axis_objects import CONNECTION,markers,owner_id,placement
    a,b = box("Link",(.5,0,2),(1,.1,.1)),box("Anchor",(0,0,2),(.1,.1,.1),mode="static")
    vp,scene = panel.app.viewport,panel.app.scene;history = vp.history
    history.execute(AddDemo([a,b]));panel.refresh()
    steps = len(history.undo_stack)
    apply_connection(panel,a,dict(target=b.uid,point=[0,0,2],type="ball"))
    assert len(history.undo_stack)==steps+1,"the connection and its object are one undo step"
    [marker] = markers(scene,CONNECTION)
    point = lambda:a.ext[KEY]["point_attachment"]["point"]
    assert owner_id(marker)==a.uid and marker.layer==AXES_LAYER and not marker.mesh.faces
    assert placement(marker)[0]==pytest.approx([0,0,2],abs=1e-5)
    assert all(s["uid"]!=marker.uid for s in prepare(scene)[1]),"connection objects never take part in the simulation"
    scene.select([marker])
    assert panel.selected()==[a],"a selected connection object stands for its body"
    history.execute(MoveGroupCommand(marker,QVector3D(.1,0,0)))
    assert len(history.undo_stack)==steps+2 and point()==pytest.approx([.1,0,2],abs=1e-5)
    history.undo()
    assert point()==pytest.approx([0,0,2]) and placement(marker)[0]==pytest.approx([0,0,2],abs=1e-5)
    # Moving the body carries the connection point and its object along.
    history.execute(MoveGroupCommand(a,QVector3D(0,1,0)))
    assert point()==pytest.approx([0,1,2],abs=1e-5) and placement(marker)[0]==pytest.approx([0,1,2],abs=1e-5)
    history.undo()
    # A pin connection carries its pin axis in the object frame.
    apply_connection(panel,a,dict(target=b.uid,point=[0,0,2],type="hinge",axis=[1,0,0]))
    [marker] = markers(scene,CONNECTION)
    assert placement(marker)[1]==pytest.approx([1,0,0],abs=1e-5)
    history.execute(RotateGroupCommand(marker,QVector3D(0,0,2),QVector3D(0,0,1),90))
    assert a.ext[KEY]["point_attachment"]["axis"]==pytest.approx([0,1,0],abs=1e-5)
    # Deleting the connection object deletes the connection, in one undo step.
    steps = len(history.undo_stack)
    history.execute(DeleteGroupCommand(marker))
    assert a.ext[KEY]["point_attachment"] is None and marker not in scene.groups and len(history.undo_stack)==steps+1
    history.undo()
    assert a.ext[KEY]["point_attachment"]["type"]=="hinge" and marker in scene.groups
    # Removing the connection removes its object.
    apply_connection(panel,a,None)
    assert not markers(scene,CONNECTION)


def test_context_menu_groups_reference_connection_and_selection_entries(panel,qtapp):
    from PySide6.QtWidgets import QMenu
    group = select_demo_axis(panel)
    menu = QMenu();panel.context_menu(menu,[group])
    assert [a.text() or "|" for a in menu.actions()]==["Assign reference body…","Detach reference body","|",
        "Connect bodies","|","Select axis object","Select connection object"]
    connect = menu.actions()[3].menu()
    assert [a.text() for a in connect.actions()]==["Ball joint","Pin joint","Fixed connection"]
    other = next(g for g in panel.app.scene.groups if g is not group)
    several = QMenu();panel.context_menu(several,[group,other])
    assert [a.text() for a in several.actions()]==["Detach reference body"]


def test_context_menu_selects_only_the_physics_object_the_body_owns(panel,qtapp):
    from PySide6.QtWidgets import QMenu
    from newton.model import box,AddDemo
    from newton.connections import apply_connection
    from newton.axis_objects import AXIS,CONNECTION,markers,owner_id
    group = select_demo_axis(panel)
    scene = panel.app.scene
    anchor = box("Anchor",(9,9,2),(.1,.1,.1),mode="static");panel.app.viewport.history.execute(AddDemo([anchor]))
    menus = []  # Keeps each menu, and with it its actions, alive.
    def entries(selection):
        menus.append(QMenu());panel.context_menu(menus[-1],selection)
        return {a.text():a for a in menus[-1].actions()}
    actions = entries([group])
    assert actions["Select axis object"].isEnabled() and not actions["Select connection object"].isEnabled()
    actions["Select axis object"].trigger();qtapp.processEvents()
    [axis] = [m for m in markers(scene,AXIS) if owner_id(m)==group.uid]
    assert scene.selection=={axis},"the body is replaced by its axis object"
    apply_connection(panel,group,dict(target=anchor.uid,point=[0,0,2],type="ball"))
    actions = entries([group])
    assert actions["Select connection object"].isEnabled()
    actions["Select connection object"].trigger();qtapp.processEvents()
    assert scene.selection=={markers(scene,CONNECTION)[0]}
    actions = entries([anchor])
    assert not actions["Select axis object"].isEnabled() and not actions["Select connection object"].isEnabled()


def test_collider_paint_skips_hidden_bodies_and_invisible_layers(panel):
    from newton.model import box,AddDemo
    from core.layers import Layer
    bodies = [box(n,(i*3,0,1),(1,1,1)) for i,n in enumerate("ABC")]
    panel.app.viewport.history.execute(AddDemo(bodies))
    scene,view = panel.app.scene,panel.collision_view
    scene.layers.append(Layer("Off"));scene.layers[-1].visible = False
    bodies[1].hidden = True
    bodies[2].layer = "Off"
    shape = {"points":[[0,0,0],[1,0,0],[0,1,0]],"edges":[[0,1]],"faces":[]}
    class Painter:
        def __init__(self): self.lines=0
        def drawLine(self,*a): self.lines += 1
        def __getattr__(self,key): return lambda *a:None
    panel.show_colliders.setChecked(True)
    view.colliders = {b.uid:shape for b in bodies}
    view.poses = {b.uid:([0,0,1],[0,0,0,1]) for b in bodies}
    try:
        painter = Painter();view.draw(panel.app.viewport,painter)
        assert painter.lines==1
        bodies[1].hidden = False;bodies[2].layer = None
        painter = Painter();view.draw(panel.app.viewport,painter)
        assert painter.lines==3
    finally:
        panel.show_colliders.setChecked(False)
        view.colliders = {}


def test_body_collision_shape_toggle_overrides_only_this_body(panel):
    from newton.model import box,AddDemo
    a,b = box("A",(0,0,1),(1,1,1)),box("B",(3,0,1),(1,1,1))
    panel.app.viewport.history.execute(AddDemo([a,b]))
    view = panel.collision_view
    panel.show_colliders.setChecked(False)
    try:
        panel.app.scene.select([a]);panel.refresh()
        assert not panel.show_collider.isChecked()
        panel.show_collider.setChecked(True)
        assert view.shown(a.uid) and not view.shown(b.uid) and view.active()
        assert not panel.show_colliders.isChecked(),"the global setting stays as it is"
        panel.show_colliders.setChecked(True)
        assert view.shown(b.uid) and panel.show_collider.isChecked()
        panel.show_collider.setChecked(False)
        assert not view.shown(a.uid) and view.shown(b.uid) and panel.show_colliders.isChecked()
        panel.app.scene.select([b]);panel.refresh()
        assert panel.show_collider.isChecked()
        panel.app.scene.select([a,b]);panel.refresh()
        assert not panel.show_collider.isEnabled()
    finally:
        panel.show_colliders.setChecked(False)
        view.overrides.clear()


def test_connection_object_wins_the_pick_over_the_body_around_it(panel,qtapp):
    from newton.model import box,AddDemo
    from newton.connections import apply_connection,HIT_PX
    from newton.axis_objects import CONNECTION,markers
    from PySide6.QtCore import QPointF
    a,b = box("Link",(.5,0,2),(1,.1,.1)),box("Anchor",(0,0,2),(.1,.1,.1),mode="static")
    vp = panel.app.viewport;vp.resize(1000,700);vp.camera.set_aspect(1000,700)
    vp.history.execute(AddDemo([a,b]));vp.camera.fit_to(*vp.scene.bounds());panel.refresh()
    apply_connection(panel,a,dict(target=b.uid,point=[0,0,2],type="ball"))
    [marker] = markers(vp.scene,CONNECTION);geometry = a.mesh
    xs,ys,_ = vp.world_to_pixels([[0,0,2]])
    near = QPointF(float(xs[0])+HIT_PX-2,float(ys[0]))
    panel.app.window._activate_tool("select");select = vp.active_tool
    ctx = SimpleNamespace(viewport=vp,screen=near,world=QVector3D(0,0,2),modifiers=Qt.NoModifier)
    select.on_hover(ctx)
    assert panel.hover_connection==marker.uid
    select.on_hover(SimpleNamespace(viewport=vp,screen=QPointF(near.x()+40,near.y()),world=QVector3D(),modifiers=Qt.NoModifier))
    assert panel.hover_connection is None
    select.on_click(ctx)
    assert vp.scene.selection=={marker},"clicking the point selects the connection object, not the body"
    panel.app.window._activate_tool("eraser");eraser = vp.active_tool
    eraser.on_click(ctx);eraser.on_release(vp)
    assert a in vp.scene.groups and a.mesh is geometry and marker not in vp.scene.groups
    assert a.ext[KEY]["point_attachment"] is None

def test_performance_is_visible_in_controls_and_pause_is_not_measured(panel,qtapp):
    seed_demo(panel,"Servo door");panel.start_or_pause();wait(qtapp,lambda:panel.session.ready)
    wait(qtapp,lambda:panel.session.performance.get("speed") is not None)
    assert "real time" in panel.controls.performance_label.text()
    assert "Newton:" in panel.controls.performance_label.toolTip()
    panel.session.toggle();assert panel.controls.performance_label.text()=="Paused"
    panel.session.reset();assert panel.controls.performance_label.isHidden()


def test_the_play_button_changes_only_when_play_and_pause_switch(panel,qtapp):
    # A floating toolbar lays out again on every changed action; its buttons flickered while simulating.
    play = panel.actions["play"];changes = []
    play.changed.connect(lambda:changes.append(1))
    seed_demo(panel,"Cubes");panel.start_or_pause();wait(qtapp,lambda:panel.session.ready)
    start = len(changes)
    for _ in range(20):panel.refresh()
    wait(qtapp,lambda:panel.session.performance.get("speed") is not None)
    assert panel.session.running and len(changes)==start
    panel.session.toggle();assert len(changes)==start+1
    panel.session.reset()


def test_flexible_sidebar_edits_and_external_session_reset(panel,qtapp):
    from newton.flexible import make
    from newton.model import AddDemo
    group = make("Test rope",[[i*.1,0,2] for i in range(12)])
    panel.app.viewport.history.execute(AddDemo([group]))
    panel.app.scene.select([group]);panel.refresh()
    assert panel.browser_kind(group)["type"].endswith("Rope")
    panel.flexible_editor.bend.setValue(3e4)
    assert group.ext[KEY]["flexible"]["bend"] == 3e4
    panel.app.viewport.history.undo()
    assert group.ext[KEY]["flexible"]["bend"] == 2e4
    assert not panel.actions["rotate"].isEnabled()
    source = panel.app.scene
    panel.controls.dock.hide()
    assert not hasattr(panel,"start_button")
    panel.start_or_pause();wait(qtapp,lambda:panel.session.ready)
    assert not panel.controls.dock.isHidden(),"the control panel opens even without actuators"
    assert len(panel.session.movers)==11
    wait(qtapp,lambda:panel.session.workspace.scene.version>5)
    panel.session.reset()
    assert panel.app.scene is source and group in source.groups


def test_grouped_open_line_becomes_rope_and_move_undo_keeps_path_aligned(panel):
    from core.mesh import Mesh
    from core.group import Group
    from core.history import MoveGroupCommand
    from newton.model import AddDemo,prepare
    mesh = Mesh();mesh.add_edge(QVector3D(0,0,2),QVector3D(2,0,2))
    group = Group(mesh,"Centre line")
    vp = panel.app.viewport;vp.history.execute(AddDemo([group]))
    vp.scene.select([group]);panel.refresh()
    editor = panel.flexible_editor
    editor.kind.setCurrentIndex(editor.kind.findData("rope"))
    assert len(group.ext[KEY]["flexible"]["points"])==21
    vp.history.execute(MoveGroupCommand(group,QVector3D(0,1,0)))
    _,specs,_ = prepare(vp.scene)
    assert specs[0]["flexible"]["points"][0] == pytest.approx([0,1,2])
    vp.history.undo()
    assert group.ext[KEY]["flexible"]["points"][0] == pytest.approx([0,0,2])
    endpoint = max(group.mesh.vertices,key=lambda v:v.position.x())
    group.mesh.move_vertex(endpoint,QVector3D(1,0,0))
    _,specs,_ = prepare(vp.scene)
    assert specs[0]["flexible"]["points"][-1] == pytest.approx([3,0,2])


def greyed(widget):
    from PySide6.QtGui import QPalette
    return widget.palette().color(QPalette.Text)==widget.palette().color(QPalette.Disabled,QPalette.Text)


def test_environment_overrides_edit_and_undo_without_changing_motion(panel):
    seed_demo(panel,"Servo door")
    group = next(g for g in panel.app.scene.groups if (g.ext or {}).get(KEY,{}).get("joint"))
    panel.app.scene.select([group]);panel.refresh()
    editor = panel.environment
    original = dict(group.ext[KEY]["joint"])
    assert not hasattr(editor,"enabled")
    editor.gravity[0].setValue(3)
    assert group.ext[KEY]["simulation_override"]["gravity"][0] == 3
    assert group.ext[KEY]["joint"] == original
    panel.app.viewport.history.undo()
    assert group.ext[KEY]["simulation_override"] is None
    panel.app.viewport.history.redo()
    assert group.ext[KEY]["simulation_override"]["gravity"][0] == 3


def test_environment_overrides_grey_defaults_and_store_only_differences(panel):
    seed_demo(panel,"Servo door")
    group = next(g for g in panel.app.scene.groups if (g.ext or {}).get(KEY,{}).get("joint"))
    panel.app.scene.select([group]);panel.refresh()
    editor = panel.environment;stored = lambda:group.ext[KEY]["simulation_override"]
    rows = {(r[0],r[1]):r for r in editor.rows}
    assert all(greyed(r[4]) and not r[3].isEnabled() for r in editor.rows)
    assert editor.linear.isEnabled() and editor.linear.focusPolicy()
    editor.linear.setValue(2)
    assert stored() == dict(linear_damping=2)
    assert not greyed(editor.linear) and greyed(editor.angular) and rows[("linear_damping",0)][3].isEnabled()
    editor.floor.setChecked(not panel.floor.isChecked())
    assert stored() == dict(linear_damping=2,floor=editor.floor.isChecked())
    assert not greyed(editor.floor.label)
    rows[("linear_damping",0)][3].click()
    assert stored() == dict(floor=editor.floor.isChecked()) and greyed(editor.linear)
    rows[("floor",0)][3].click()
    assert stored() is None and greyed(editor.floor.label)
    editor.gravity[2].setValue(0)
    assert stored() == dict(gravity=[0,0,0])
    editor.gravity[2].setValue(panel.gravity.value())
    assert stored() is None


def test_environment_overrides_follow_a_changed_global_default(panel):
    from newton.model import Configure
    seed_demo(panel,"Servo door")
    group = next(g for g in panel.app.scene.groups if (g.ext or {}).get(KEY,{}).get("joint"))
    panel.app.scene.select([group]);panel.refresh()
    editor = panel.environment
    assert greyed(editor.gravity[2])
    panel.gravity.setValue(-3)
    assert greyed(editor.gravity[2]) and editor.gravity[2].value() == -3
    panel.app.viewport.history.execute(Configure([group],dict(simulation_override=dict(gravity=[0,0,-3])),partial=True))
    panel.refresh()
    assert greyed(editor.gravity[2])
    panel.gravity.setValue(-5)
    assert not greyed(editor.gravity[2]) and editor.gravity[2].value() == -3
    assert group.ext[KEY]["simulation_override"] == dict(gravity=[0,0,-3])


def test_preferences_organize_and_stage_global_simulation(panel):
    from PySide6.QtCore import QSettings
    from newton.preferences import NewtonPreferences
    st = QSettings()
    keys = ["gravity_z","floor","linear_damping","angular_damping","python"]
    saved = {key:st.value("newton/"+key) for key in keys}
    try:
        page = NewtonPreferences(panel)
        assert page.tabs.count() == 5
        explained = [page.colliders,page.shortcuts_button,page.quality,page.solver,page.gravity.parentWidget(),
                     page.floor,page.linear,page.angular,page.python.parentWidget()]
        texts = [w.toolTip() for w in explained]
        assert all(texts) and len(set(texts)) == len(texts)
        assert panel.gravity.isHidden() and panel.floor.isHidden() and panel.python.isHidden()
        old = panel.gravity.value()
        page.gravity.setValue(-3);page.linear.setValue(1.5)
        assert panel.gravity.value() == old
        page.commit()
        assert panel.gravity.value() == -3
        assert float(st.value("newton/linear_damping")) == 1.5
        page.deleteLater()
    finally:
        for key,value in saved.items():
            name = "newton/"+key
            if value is None:st.remove(name)
            else:st.setValue(name,value)
        st.sync()


def test_contact_solver_defaults_in_the_preferences_and_is_chosen_per_model_in_the_sidebar(panel,monkeypatch):
    from PySide6.QtCore import QSettings
    from newton.model import contact_solver
    from newton.preferences import NewtonPreferences
    st = QSettings();saved = st.value("newton/contact_solver")
    seed_demo(panel,"Servo door")
    started = []
    monkeypatch.setattr(panel.session,"start",lambda *a,**k:started.append(k["solver"]))
    own = lambda:(panel.app.document_data() or {}).get("solver")
    combo = panel.model_solver
    def choose(key):
        combo.setCurrentIndex(combo.findData(key));combo.activated.emit(combo.currentIndex())
    try:
        assert not hasattr(NewtonPreferences(panel),"model_solver"),"the preferences hold only the default"
        panel.app.scene.select([]);panel.refresh()
        assert panel.model_section.isVisibleTo(panel),"model settings show without a selection"
        assert combo.currentData()=="" and contact_solver(panel.app.document_data())=="automatic"
        page = NewtonPreferences(panel)
        page.solver.setCurrentIndex(page.solver.findData("pgs"));page.commit();page.deleteLater()
        assert own() is None and contact_solver(panel.app.document_data())=="pgs","the default applies to every model"
        st.setValue("newton/contact_solver","automatic")
        choose("pgs")
        assert own()=="pgs" and contact_solver(panel.app.document_data())=="pgs","the model's own choice wins"
        panel.start_or_pause()
        assert started==["pgs"]
        panel.app.viewport.history.undo();panel.refresh()
        assert own() is None and combo.currentData()=="","one undo step, and the sidebar follows it"
        choose("pgs");choose("")
        assert own() is None
    finally:
        if saved is None:st.remove("newton/contact_solver")
        else:st.setValue("newton/contact_solver",saved)
        st.sync()


def wait(qtapp, condition, seconds=10):
    deadline = time.monotonic()+seconds
    while not condition() and time.monotonic() < deadline:
        qtapp.processEvents()
        time.sleep(.005)
    assert condition()


@pytest.fixture
def panel(qtapp, monkeypatch,request):
    from core import extensions
    from core.i18n import current_language,set_language
    old_language = current_language()
    if getattr(request,"param",None):
        set_language(request.param)
    root = Path(__file__).resolve().parents[1]
    monkeypatch.setattr(extensions, "plugin_dirs", lambda:[root])
    from views.main_window import MainWindow
    win = MainWindow()
    dock = next(d for d in win._extension_docks if d.objectName() == "extension_newton")
    p = dock.widget()
    p.python.setText(sys.executable)
    yield p
    if win.workspace():
        win.leave_workspace()
    p.controls.close()
    if p.dialog:
        p.dialog.close()
    if p.profile_manager:
        p.profile_manager.close()
    win._saved_version = win.viewport.scene.version
    win.close()
    # A closed window stays alive; its palette watcher would repaint every later panel's icons too.
    win.deleteLater()
    QApplication.sendPostedEvents(None,QEvent.DeferredDelete)
    set_language(old_language)


@pytest.mark.parametrize("kind,name,display_target,native_target,suffix",[
    ("Servo door","Open door",60,math.pi/3,"°"),
    ("Linear carriage","Carriage position",400,.4,"mm")])
def test_named_controls_drive_real_session_and_reset_without_saving_runtime_target(
        panel,qtapp,kind,name,display_target,native_target,suffix):
    set_units(panel,"mm")
    seed_demo(panel,kind)
    source = panel.app.scene
    row = next(j for j in joint_rows(source) if j["name"] == name)
    panel.start_or_pause()
    wait(qtapp,lambda:panel.session.ready)
    assert not panel.controls.dock.isHidden()
    value = panel.controls.findChild(QDoubleSpinBox)
    assert suffix in value.suffix()
    value.setValue(display_target)
    assert panel.session.targets[row["uid"]] == pytest.approx(native_target)
    wait(qtapp,lambda:float(panel.controls.time_label.text().split(":")[1].split()[0]) > 1.5,5)
    label = panel.controls.rows[row["uid"]][0].text()
    actual = float(label.split()[0])
    assert actual == pytest.approx(display_target,abs=2)
    panel.session.reset()
    assert panel.app.scene is source
    assert next(j for j in joint_rows(source) if j["name"] == name)["target"] == 0


def test_sidebar_joint_edit_preserves_arbitrary_axis_and_can_be_undone(panel):
    seed_demo(panel,"Servo door")
    group = next(g for g in panel.app.scene.groups if (g.ext or {}).get(KEY,{}).get("joint"))
    group.ext[KEY]["joint"]["axis"] = [-.6,0,.8]
    panel.app.scene.select([group])
    panel.refresh()
    panel.name_edit.setText("My door")
    panel.configure_joint()
    assert group.ext[KEY]["joint"]["axis"] == pytest.approx([-.6,0,.8])
    assert group.ext[KEY]["joint"]["name"] == "My door"
    panel.app.viewport.history.undo()
    assert group.ext[KEY]["joint"]["name"] == "Open door"


def test_ui_rejects_cyclic_parent_before_modifying_document(panel):
    seed_demo(panel,"Servo door")
    source = panel.app.scene
    door = next(g for g in source.groups if (g.ext or {}).get(KEY,{}).get("joint"))
    frame = next(g for g in source.groups if g.uid == door.ext[KEY]["joint"]["parent"])
    values = dict(door.ext[KEY]["joint"],parent=door.uid)
    before = len(panel.app.viewport.history.undo_stack)
    with pytest.raises(ValueError,match="cycle"):
        panel.commit_joint(source,frame,values)
    assert len(panel.app.viewport.history.undo_stack) == before


def test_viewport_claims_z_before_zoom_shortcut_and_places_joint(panel,qtapp):
    seed_demo(panel,"Servo door")
    source = panel.app.scene
    group = next(g for g in source.groups if (g.ext or {}).get(KEY,{}).get("joint"))
    cfg = dict(group.ext[KEY]["joint"])
    panel.begin_placement(source,group,cfg)
    tool = panel.placement
    vp = panel.app.viewport
    tool.on_click(SimpleNamespace(world=QVector3D(0,0,1.2),viewport=vp))
    event = QKeyEvent(QEvent.ShortcutOverride,Qt.Key_Z,Qt.NoModifier)
    event.setAccepted(False)
    QApplication.sendEvent(vp,event)
    assert event.isAccepted()
    QApplication.sendEvent(vp,QKeyEvent(QEvent.KeyPress,Qt.Key_Z,Qt.NoModifier))
    assert tool.on_key(vp,Qt.Key_Return,Qt.NoModifier),"Enter keeps the 0° direction"
    qtapp.processEvents()
    assert panel.placement is None
    assert group.ext[KEY]["joint"]["pivot"] == pytest.approx([0,0,1.2])
    assert group.ext[KEY]["joint"]["axis"] == [0,0,1]


def test_toolbar_places_axis_without_dialog_and_sidebar_sets_drive(panel,qtapp):
    from newton.model import box,AddDemo
    from newton.joints import PlacementTool
    group = box("Gripper",(2,0,2),(.5,.5,.5))
    panel.app.viewport.history.execute(AddDemo([group]))
    panel.app.scene.select([group])
    panel.refresh()
    assert panel.toolbar.objectName()=="newton_tools"
    assert len(panel.actions)==14
    assert all(not a.icon().isNull() for a in panel.actions.values())
    panel.actions["rotate"].trigger()
    assert panel.dialog is None
    assert panel.app.viewport.active_tool is panel.placement
    panel.placement.on_click(SimpleNamespace(world=QVector3D(2,0,2),viewport=panel.app.viewport))
    panel.placement.on_key(panel.app.viewport,Qt.Key_Z,Qt.NoModifier)
    panel.placement.on_key(panel.app.viewport,Qt.Key_Return,Qt.NoModifier)
    qtapp.processEvents();qtapp.processEvents()
    assert panel.app.window.statusBar().currentMessage()=="Axis placed.","the select tool hint must not hide the result"
    panel.name_edit.setText("Close gripper")
    panel.name_edit.editingFinished.emit()
    panel.drive.setCurrentIndex(panel.drive.findData("position"))
    panel.target.setValue(30)
    panel.max_speed.setValue(45)
    panel.acceleration.setValue(90)
    panel.configure_joint()
    j = group.ext[KEY]["joint"]
    assert j["name"]=="Close gripper"
    assert j["target"]==pytest.approx(math.pi/6)
    assert j["max_speed"]==pytest.approx(math.pi/4)
    assert j["acceleration"]==pytest.approx(math.pi/2)


def test_reference_is_picked_in_viewport_and_detached_without_removing_axis(panel,qtapp,monkeypatch):
    from newton.model import demo,AddDemo
    from newton.references import reference
    parent,child = demo("Servo door")
    panel.app.viewport.history.execute(AddDemo([parent,child]))
    panel.app.scene.select([child])
    panel.refresh()
    panel.detach_reference()
    assert reference(child) is None
    assert child.ext[KEY]["joint"]
    panel.pick_reference()
    tool = panel.app.viewport.active_tool
    monkeypatch.setattr(panel.app.viewport,"pick_group",lambda *a:parent)
    tool.on_click(SimpleNamespace(viewport=panel.app.viewport,
        screen=SimpleNamespace(x=lambda:100,y=lambda:100)))
    qtapp.processEvents()
    assert reference(child)==parent.uid
    assert any("Door frame" in name for name in panel.reference_table.names())


def test_simulation_select_tool_stays_drag_tool_and_driven_body_cannot_drag(panel,qtapp):
    from newton.interaction import DragTool
    seed_demo(panel,"Servo door")
    uid = panel.control_rows[0]["uid"]
    panel.start_or_pause()
    wait(qtapp,lambda:panel.session.ready)
    assert not panel.session.can_drag(uid)
    assert panel.app.viewport.active_tool is panel.session.drag_tool
    panel.app.window._activate_tool("select")
    assert panel.app.viewport.active_tool is panel.session.drag_tool
    panel.session.reset()
    assert type(panel.app.viewport.active_tool).__name__=="SelectTool"


def test_enabling_servo_on_legacy_passive_hinge_gets_useful_default_force(panel):
    seed_demo(panel,"Pendulum")
    panel.drive.setCurrentIndex(panel.drive.findData("position"))
    panel.target.setValue(30)
    panel.configure_joint()
    group = next(g for g in panel.app.scene.groups if (g.ext or {}).get(KEY,{}).get("joint"))
    assert group.ext[KEY]["joint"]["force"]==100


def remove_button(table,row=0):
    from PySide6.QtWidgets import QToolButton
    return table.findChildren(QToolButton)[row]


def test_reference_table_rows_outline_their_body_on_hover_and_select_it_on_click(panel,qtapp):
    from PySide6.QtCore import Qt,QEvent,QPointF
    from PySide6.QtGui import QEnterEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from newton.model import reference_id
    door = select_demo_axis(panel)
    # The host loads the extension under its own module name.
    Row = sys.modules[type(panel.reference_table).__module__].Row
    parent = next(g for g in panel.app.scene.groups if g.uid==reference_id(door))
    row = next(c for c in panel.reference_table.children() if isinstance(c,Row))
    QApplication.sendEvent(row,QEnterEvent(QPointF(1,1),QPointF(1,1),QPointF(1,1)))
    assert panel.glow_candidate is parent
    QApplication.sendEvent(row,QEvent(QEvent.Leave))
    assert panel.glow_candidate is None
    QApplication.sendEvent(row,QEnterEvent(QPointF(1,1),QPointF(1,1),QPointF(1,1)))
    QTest.mouseClick(row,Qt.LeftButton)
    assert parent in panel.app.scene.selection
    assert door not in panel.app.scene.selection and panel.glow_candidate is None
    # The remove button keeps the selection.
    panel.app.scene.select([door]);panel.app.viewport.notify_scene_changed();panel.refresh()
    QTest.mouseClick(remove_button(panel.reference_table),Qt.LeftButton)
    assert not reference_id(door) and door in panel.app.scene.selection and parent not in panel.app.scene.selection


def test_reference_tables_show_a_picture_and_change_or_remove_the_link(panel,qtapp,monkeypatch):
    from PySide6.QtWidgets import QLabel
    from newton.model import box,AddDemo,reference_id
    from newton.connections import apply_connection
    from newton.flexible import make
    door = select_demo_axis(panel)
    vp = panel.app.viewport
    anchor,other = box("Anchor",(9,9,2),(.1,.1,.1),mode="static"),box("Other",(8,9,2),(.1,.1,.1),mode="static")
    rope = make("Rope",[[i*.1,3,2] for i in range(12)])
    vp.history.execute(AddDemo([anchor,other,rope]))
    apply_connection(panel,door,dict(target=anchor.uid,point=[0,0,2],type="hinge",axis=[0,0,1]))
    panel.app.scene.select([door]);vp.notify_scene_changed();panel.refresh()
    editor = panel.connection_editor
    assert editor.target.names()==["Anchor"] and editor.add.text()=="Set connected body…"
    assert any(not label.pixmap().isNull() for label in editor.target.findChildren(QLabel))
    # Setting the linked body keeps the placed point, type and pin axis.
    editor.add.click()
    monkeypatch.setattr(vp,"pick_group",lambda *a:other)
    vp.active_tool.on_click(SimpleNamespace(viewport=vp,screen=SimpleNamespace(x=lambda:1,y=lambda:1)))
    qtapp.processEvents()
    link = door.ext[KEY]["point_attachment"]
    assert link["target"]==other.uid and link["point"]==[0,0,2] and link["type"]=="hinge"
    assert editor.target.names()==["Other"]
    remove_button(editor.target).click()
    assert not door.ext[KEY].get("point_attachment") and editor.add.text()=="Connect…"
    assert reference_id(door) and panel.reference_table.names()
    remove_button(panel.reference_table).click()
    assert not reference_id(door) and panel.reference_table.names()==[]
    panel.app.scene.select([rope]);vp.notify_scene_changed();panel.refresh()
    flexible = panel.flexible_editor
    flexible.end.fill()
    action = next(a for a in flexible.end.menu.actions() if a.text()=="Anchor")
    offered = [a.text() for a in flexible.end.menu.actions()]
    assert "Rope" not in offered and any(g.billboard for g in panel.app.scene.groups)
    assert not any(g.billboard and g.name in offered for g in panel.app.scene.groups)
    action.trigger()
    assert rope.ext[KEY]["flexible"]["end_reference"]==anchor.uid and flexible.end_table.names()==["Anchor"]
    remove_button(flexible.end_table).click()
    assert rope.ext[KEY]["flexible"]["end_reference"] is None and flexible.end_table.names()==[]


def select_demo_axis(panel,kind="Servo door"):
    seed_demo(panel,kind)
    group = next(g for g in panel.app.scene.groups if (g.ext or {}).get(KEY,{}).get("joint"))
    panel.app.scene.select([group])
    panel.app.viewport.notify_scene_changed()
    panel.refresh()
    return group


def test_sidebar_edits_apply_without_buttons_and_refresh_does_not_write(panel,qtapp):
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QPushButton
    from newton.worker import joint_settings
    group = select_demo_axis(panel)
    hist = panel.app.viewport.history
    before = len(hist.undo_stack)
    for _ in range(3):
        panel.refresh()
    assert len(hist.undo_stack)==before
    assert not any(w in b.text().lower() for b in panel.findChildren(QPushButton) for w in ("apply","übernehmen"))
    panel.max_speed.selectAll()
    QTest.keyClicks(panel.max_speed,"45")
    assert joint_settings(group.ext[KEY]["joint"])["max_speed"]==pytest.approx(math.pi)
    QTest.keyClick(panel.max_speed,Qt.Key_Return)
    assert group.ext[KEY]["joint"]["max_speed"]==pytest.approx(math.pi/4)
    assert len(hist.undo_stack)==before+1
    hist.undo()
    panel.app.viewport.notify_scene_changed()
    assert panel.max_speed.value()==pytest.approx(180)
    assert len(hist.undo_stack)==before
    panel.acceleration.setValue(60)
    assert group.ext[KEY]["joint"]["acceleration"]==pytest.approx(math.pi/3)
    panel.name_edit.setText("Door left")
    panel.name_edit.editingFinished.emit()
    assert group.ext[KEY]["joint"]["name"]=="Door left"


def test_changing_one_field_preserves_other_fields_full_precision(panel):
    group = select_demo_axis(panel)
    group.ext[KEY]["joint"]["acceleration"] = 1.234567891
    panel.refresh()
    panel.max_speed.setValue(40)
    assert group.ext[KEY]["joint"]["acceleration"]==1.234567891
    panel.mode.setCurrentIndex(panel.mode.findData("static"))
    assert group.ext[KEY]["mode"]=="static"
    panel.mass.setValue(2.5)
    assert group.ext[KEY]["mass"]==2.5


def test_invalid_live_limits_keep_valid_model_and_can_be_corrected(panel,qtapp):
    group = select_demo_axis(panel)
    hist = panel.app.viewport.history
    before = len(hist.undo_stack)
    panel.upper.setValue(0)
    assert group.ext[KEY]["joint"]["upper"]==pytest.approx(math.pi/2)
    assert len(hist.undo_stack)==before
    qtapp.processEvents()
    assert "Invalid" in panel.app.window.statusBar().currentMessage()
    panel.upper.setValue(45)
    assert group.ext[KEY]["joint"]["upper"]==pytest.approx(math.pi/4)


@pytest.mark.parametrize("kind",["Servo door","Linear carriage"])
def test_native_eraser_removes_axis_over_geometry_without_deleting_body(panel,monkeypatch,kind):
    from PySide6.QtCore import QPointF
    group = select_demo_axis(panel,kind)
    source = panel.app.scene
    vp = panel.app.viewport
    parent = group.ext[KEY]["joint"]["parent"]
    old_groups = list(source.groups)
    geometry = group.mesh
    original = dict(group.ext[KEY]["joint"])
    xs,ys,front = vp.world_to_pixels([original["pivot"]])
    assert front[0]
    monkeypatch.setattr(vp,"pick_group",lambda *a:group)
    panel.app.window._activate_tool("eraser")
    eraser = vp.active_tool
    ctx = SimpleNamespace(viewport=vp,screen=QPointF(float(xs[0]),float(ys[0])),
                          world=QVector3D(*original["pivot"]),modifiers=Qt.NoModifier)
    before = len(vp.history.undo_stack)
    eraser.on_hover(ctx)
    assert panel.hover_axis==group.uid
    eraser.on_click(ctx)
    eraser.on_release(vp)
    from newton.axis_objects import owner_id
    assert source.groups==[g for g in old_groups if owner_id(g)!=group.uid],"only the axis object goes with the axis"
    assert group.mesh is geometry
    assert group.ext[KEY]["joint"] is None
    assert group.ext[KEY]["reference"]==parent
    assert len(vp.history.undo_stack)==before+1
    vp.history.undo()
    assert group.ext[KEY]["joint"]==original
    assert source.groups==old_groups


def test_axis_eraser_stroke_never_erases_body_when_pointer_leaves_symbol(panel,monkeypatch):
    from PySide6.QtCore import QPointF
    group = select_demo_axis(panel)
    vp = panel.app.viewport
    xs,ys,_ = vp.world_to_pixels([group.ext[KEY]["joint"]["pivot"]])
    panel.app.window._activate_tool("eraser")
    eraser = vp.active_tool
    ctx = SimpleNamespace(viewport=vp,screen=QPointF(float(xs[0]),float(ys[0])),modifiers=Qt.NoModifier)
    eraser.on_click(ctx)
    assert eraser.axis_marked=={group.uid}
    def geometry_pick(*args):
        raise AssertionError("Axis-only stroke must not pick model geometry")
    monkeypatch.setattr(vp,"pick_group",geometry_pick)
    eraser.on_hover(SimpleNamespace(viewport=vp,screen=QPointF(20,20)))
    eraser.on_release(vp)
    assert group in vp.scene.groups
    assert group.ext[KEY]["joint"] is None


def test_erasing_multiple_axes_is_one_undo_stroke(panel):
    from newton.model import box,AddDemo
    from PySide6.QtCore import QPointF
    groups = [box(str(i),(i*3,0,2),(.3,.3,.3),joint=dict(
        pivot=[i*3,0,2],axis=[0,0,1],drive="free")) for i in range(2)]
    vp = panel.app.viewport
    vp.history.execute(AddDemo(groups))
    vp.notify_scene_changed()
    lo,hi = vp.scene.bounds()
    vp.camera.fit_to(lo,hi)
    panel.app.window._activate_tool("eraser")
    eraser = vp.active_tool
    xs,ys,front = vp.world_to_pixels([[i*3,0,2] for i in range(2)])
    assert all(front)
    contexts = [SimpleNamespace(viewport=vp,screen=QPointF(float(x),float(y)),
                                modifiers=Qt.NoModifier) for x,y in zip(xs,ys)]
    before = len(vp.history.undo_stack)
    eraser.on_click(contexts[0])
    eraser.on_hover(contexts[1])
    eraser.on_release(vp)
    assert all(g.ext[KEY]["joint"] is None for g in groups)
    assert all(g in vp.scene.groups for g in groups)
    assert len(vp.history.undo_stack)==before+1
    vp.history.undo()
    assert all(g.ext[KEY]["joint"] for g in groups)


def test_fixed_body_axis_remains_visible_and_erasable(panel):
    from PySide6.QtCore import QPointF
    group = select_demo_axis(panel)
    panel.mode.setCurrentIndex(panel.mode.findData("static"))
    assert not panel.control_rows
    assert any(j["uid"]==group.uid for j in panel.axis_rows)
    vp = panel.app.viewport
    xs,ys,_ = vp.world_to_pixels([group.ext[KEY]["joint"]["pivot"]])
    panel.app.window._activate_tool("eraser")
    eraser = vp.active_tool
    eraser.on_click(SimpleNamespace(viewport=vp,screen=QPointF(float(xs[0]),float(ys[0])),modifiers=Qt.NoModifier))
    eraser.on_release(vp)
    assert group in vp.scene.groups
    assert group.ext[KEY]["mode"]=="static" and group.ext[KEY]["joint"] is None


def test_control_window_start_pause_resume_reset_buttons_work_without_sidebar_selection(panel,qtapp):
    group = select_demo_axis(panel)
    original = panel.app.scene
    panel.app.scene.select([])
    panel.app.viewport.notify_scene_changed()
    assert all(w.isHidden() for w in panel.selection_widgets)
    panel.show_controls()
    panel.controls.start_button.click()
    wait(qtapp,lambda:panel.session.ready)
    panel.controls.start_button.click()
    assert not panel.session.running
    assert panel.controls.start_button.text()=="Resume"
    panel.controls.start_button.click()
    assert panel.session.running
    panel.controls.reset_button.click()
    assert panel.app.scene is original and not panel.session.workspace
    assert panel.controls.start_button.text()=="Start"
    assert not panel.controls.reset_button.isEnabled()


def test_browser_exposes_axes_and_control_names_while_newton_sidebar_is_empty(panel):
    from views.outliner import COL_TYPE
    group = select_demo_axis(panel)
    panel.app.scene.select([])
    panel.app.viewport.notify_scene_changed()
    assert all(w.isHidden() for w in panel.selection_widgets)
    assert not hasattr(panel,"joint_list") and not hasattr(panel,"demo_kind")
    outliner = panel.app.window.project_browser.outliner
    outliner.refresh()
    row = outliner._items[id(group)]
    assert "Rotary servo" in row.text(COL_TYPE)
    assert "Open door" in row.text(COL_TYPE)


def test_profile_overwrites_parameters_as_one_undo_but_preserves_spatial_identity(panel):
    from newton.profiles import builtins
    import copy
    group = select_demo_axis(panel)
    original = copy.deepcopy(group.ext)
    matrix,uid = list(group.xform.data()),group.uid
    before = len(panel.app.viewport.history.undo_stack)
    profile = next(p for p in builtins() if p["id"]=="builtin_slide_velocity")
    panel.apply_profile(profile)
    cfg = group.ext[KEY]
    assert cfg["joint"]["type"]=="slide" and cfg["joint"]["drive"]=="velocity"
    assert cfg["joint"]["pivot"]==original[KEY]["joint"]["pivot"]
    assert cfg["joint"]["parent"]==original[KEY]["joint"]["parent"]
    assert cfg["joint"]["name"]==original[KEY]["joint"]["name"]
    assert group.uid==uid and list(group.xform.data())==matrix
    assert len(panel.app.viewport.history.undo_stack)==before+1
    panel.app.viewport.history.undo()
    assert group.ext==original


def test_profile_without_existing_axis_starts_placement_and_cancel_is_a_noop(panel,qtapp):
    from newton.profiles import builtins
    from newton.model import box,AddDemo
    group = box("Body",(2,0,2),(.5,.5,.5))
    group.ext = None
    panel.app.viewport.history.execute(AddDemo([group]))
    panel.app.scene.select([group])
    panel.refresh()
    profile = next(p for p in builtins() if p["id"]=="builtin_hinge_position")
    before = len(panel.app.viewport.history.undo_stack)
    panel.apply_profile(profile)
    assert panel.placement and group.ext is None
    panel.placement.on_cancel(panel.app.viewport)
    qtapp.processEvents()
    assert group.ext is None and len(panel.app.viewport.history.undo_stack)==before
    panel.apply_profile(next(p for p in builtins() if p["id"]=="builtin_dynamic"))
    assert group.ext[KEY]["mode"]=="dynamic"


def test_profile_manager_can_save_rename_replace_delete_custom_profile(panel,monkeypatch):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QInputDialog
    from newton import profiles
    settings = QSettings()
    old = settings.value(profiles.STORE,None)
    settings.remove(profiles.STORE)
    try:
        group = select_demo_axis(panel)
        panel.show_profiles()
        manager = panel.profile_manager
        monkeypatch.setattr(QInputDialog,"getText",lambda *a,**kw:("Custom door",True))
        manager.save_selection()
        assert len(profiles.custom_profiles())==1
        manager.list.setCurrentRow(len(manager.values)-1)
        monkeypatch.setattr(QInputDialog,"getText",lambda *a,**kw:("Renamed door",True))
        manager.rename()
        assert profiles.custom_profiles()[0]["name"]=="Renamed door"
        manager.list.setCurrentRow(len(manager.values)-1)
        panel.mass.setValue(7)
        manager.replace()
        assert profiles.custom_profiles()[0]["body"]["mass"]==7
        manager.list.setCurrentRow(len(manager.values)-1)
        manager.delete()
        assert profiles.custom_profiles()==[]
    finally:
        if old is None:
            settings.remove(profiles.STORE)
        else:
            settings.setValue(profiles.STORE,old)


@pytest.mark.parametrize("panel,selection,profiles_title",[("de","Allgemein","Newton-Profile"),("fr","Generic","Newton profiles")],indirect=["panel"])
def test_extension_ui_uses_host_language_and_english_fallback(panel,selection,profiles_title):
    assert panel.editor.header.text()==selection
    panel.show_profiles()
    assert panel.profile_manager.windowTitle()==profiles_title


def test_toolbar_groups_and_icons_follow_palette_and_state(panel):
    from PySide6.QtGui import QPalette,QColor,QIcon
    from PySide6.QtWidgets import QApplication
    palette = QApplication.palette()
    from PySide6.QtWidgets import QWidgetAction
    def keys(bar):return [a.objectName().removeprefix("newton_") for a in bar.actions() if not isinstance(a,QWidgetAction)]
    assert keys(panel.toolbar)==["rotate","slide","connect_ball","connect_hinge","connect_fixed","link","unlink","free","fixed","panel","controls"]
    assert keys(panel.simulation_bar)==["play","reset","drag"]
    # Categories are set apart by space, not by separator lines.
    assert len([a for a in panel.toolbar.actions() if isinstance(a,QWidgetAction)])==5
    assert not [a for a in panel.toolbar.actions()+panel.simulation_bar.actions() if a.isSeparator()]
    assert "profiles" not in panel.actions and "settings" not in panel.actions
    assert len(panel.actions)==14
    try:
        assert all(not a.icon().isNull() for a in panel.actions.values())
        rotate = panel.actions["rotate"].icon()
        assert rotate.pixmap(24,QIcon.Disabled).toImage()!=rotate.pixmap(24,QIcon.Normal).toImage()
        dark = QPalette(palette)
        dark.setColor(QPalette.WindowText,QColor("white"))
        QApplication.setPalette(dark)
        panel.refresh_icons()
        white = panel.actions["rotate"].icon().cacheKey()
        light = QPalette(palette)
        light.setColor(QPalette.WindowText,QColor("black"))
        QApplication.setPalette(light)
        panel.refresh_icons()
        assert panel.actions["rotate"].icon().cacheKey()!=white
    finally:
        QApplication.setPalette(palette)


def test_toolbar_actions_survive_an_invalidated_wrapper(panel,qtapp):
    # PySide 6.11 drops live QAction wrappers when other code walks menus; the sidebar must keep working.
    import shiboken6
    group = select_demo_axis(panel)
    shiboken6.invalidate(panel.actions._actions["rotate"])
    panel.selection_signature = None
    panel.refresh_widgets()
    rotate = panel.actions["rotate"]
    assert shiboken6.isValid(rotate) and rotate.objectName()=="newton_rotate"
    assert rotate in panel.toolbar.actions() and rotate.isEnabled()
    assert panel.heading.text().endswith(group.name)


def test_native_preferences_stage_icons_and_profiles_until_ok(panel,monkeypatch):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QInputDialog
    from views.preferences_dialog import PreferencesDialog
    from newton import profiles
    st = QSettings()
    key = "newton/show_colliders_by_default"
    old_profiles,old_colliders = st.value(profiles.STORE),st.value(key)
    st.remove(profiles.STORE)
    st.setValue(key,False)
    group = select_demo_axis(panel)
    try:
        dialog = PreferencesDialog(panel.app.window)
        page = dialog.newton_page
        assert dialog._tabs.tabText(dialog._tabs.indexOf(page))=="Newton"
        assert page.profiles.apply_button.isHidden()
        page.colliders.setChecked(True)
        monkeypatch.setattr(QInputDialog,"getText",lambda *a,**kw:("Draft profile",True))
        page.profiles.save_selection()
        assert profiles.custom_profiles()==[]
        assert str(st.value(key)).lower()=="false"
        dialog.reject()
        dialog.deleteLater()
        assert profiles.custom_profiles()==[]
        assert str(st.value(key)).lower()=="false"

        dialog = PreferencesDialog(panel.app.window)
        page = dialog.newton_page
        assert len(page.profiles.values)==8
        page.colliders.setChecked(True)
        page.profiles.save_selection()
        page.profiles.list.setCurrentRow(8)
        monkeypatch.setattr(QInputDialog,"getText",lambda *a,**kw:("Saved profile",True))
        page.profiles.rename()
        page.profiles.replace()
        dialog.accept()
        assert str(st.value(key)).lower()=="true"
        assert profiles.custom_profiles()[0]["name"]=="Saved profile"
        assert profiles.custom_profiles()[0]["body"]["mass"]==group.ext[KEY]["mass"]
        assert panel.profile_combo.findText("Saved profile")>=0
        dialog.deleteLater()

        dialog = PreferencesDialog(panel.app.window)
        dialog.newton_page.profiles.list.setCurrentRow(8)
        dialog.newton_page.profiles.delete()
        assert len(profiles.custom_profiles())==1
        dialog.accept()
        assert profiles.custom_profiles()==[]
        dialog.deleteLater()
    finally:
        if old_colliders is None:st.remove(key)
        else:st.setValue(key,old_colliders)
        if old_profiles is None:
            st.remove(profiles.STORE)
        else:
            st.setValue(profiles.STORE,old_profiles)


def test_window_preferences_entry_uses_adapter_without_duplicate_pages(panel,monkeypatch):
    from views.preferences_dialog import PreferencesDialog
    from newton.preferences import install_preferences
    install_preferences(panel)
    opened = []
    def inspect(dialog):
        opened.append(dialog)
        assert sum(dialog._tabs.widget(i).objectName()=="newton_preferences"
                   for i in range(dialog._tabs.count()))==1
        assert dialog._tabs.currentWidget() is dialog._units_page
        dialog.reject()
        return 0
    monkeypatch.setattr(PreferencesDialog,"exec",inspect)
    panel.app.window.open_preferences(page="units")
    assert len(opened)==1


def seed_coupled_robot(panel):
    from scripts.models.robot_arm import build
    from newton.model import AddDemo
    groups = build(True).groups
    panel.app.viewport.history.execute(AddDemo(groups))
    panel.app.scene.select([groups[-2]])
    panel.app.viewport.notify_scene_changed()
    return groups


def test_shared_opening_control_maps_mm_to_both_jaws_and_resets(panel,qtapp):
    set_units(panel,"mm")
    groups = seed_coupled_robot(panel)
    left,right = groups[-2:]
    assert len(panel.controls.rows)==5
    assert left.uid in panel.controls.rows and right.uid not in panel.controls.rows
    panel.start_or_pause()
    wait(qtapp,lambda:panel.session.ready)
    values = panel.controls.findChildren(QDoubleSpinBox)
    opening = next(v for v in values if v.suffix().strip()=="mm")
    assert opening.minimum()==pytest.approx(5)
    assert opening.maximum()==pytest.approx(105)
    opening.setValue(25)
    assert panel.session.targets[left.uid]==pytest.approx(.04)
    assert right.uid not in panel.session.targets
    assert not panel.session.can_drag(right.uid)
    wait(qtapp,lambda:panel.session.joint_states.get(left.uid,{}).get("position",0)>.035)
    panel.session.toggle()
    assert panel.session.joint_states[left.uid]["position"]==pytest.approx(panel.session.joint_states[right.uid]["position"],abs=.0002)
    panel.session.reset()
    assert panel.session.joint_states=={}
    assert left.ext[KEY]["joint"]["target"]==0


def test_coupling_picker_direction_and_erase_master_are_undoable(panel):
    groups = seed_coupled_robot(panel)
    left,right = groups[-2:]
    panel.app.scene.select([right])
    panel.app.viewport.notify_scene_changed()
    editor = panel.coupling_editor
    assert editor.leader==left.uid and editor.table.names()==[left.name]
    assert editor.direction.currentData()==-1  # physical direction; axes point inward
    remove_button(editor.table).click()
    assert not right.ext[KEY]["joint"].get("coupling")
    panel.app.viewport.history.undo()
    panel.app.viewport.notify_scene_changed()
    assert right.ext[KEY]["joint"]["coupling"]["master"]==left.uid
    panel.app.scene.select([left])
    panel.app.viewport.notify_scene_changed()
    panel.remove_axes()
    assert left.ext[KEY]["joint"] is None
    assert not right.ext[KEY]["joint"].get("coupling")
    panel.app.viewport.history.undo()
    assert left.ext[KEY]["joint"]
    assert right.ext[KEY]["joint"]["coupling"]["master"]==left.uid


def test_axis_layer_hides_only_guides_and_disables_eraser_picking(panel):
    from newton.model import AXES_LAYER,ensure_axis_layer
    from newton.eraser import pick_axis
    group = select_demo_axis(panel)
    vp = panel.app.viewport
    layer = ensure_axis_layer(panel.app.scene)
    assert len([l for l in panel.app.scene.layers if l.name==AXES_LAYER])==1
    assert group.layer!=AXES_LAYER
    xs,ys,_ = vp.world_to_pixels([group.ext[KEY]["joint"]["pivot"]])
    assert pick_axis(panel,vp,float(xs[0]),float(ys[0]))==group.uid
    class Painter:
        def __init__(self): self.calls=[]
        def __getattr__(self,key): return lambda *a:self.calls.append((key,a))
    painter = Painter()
    panel.draw_joints(vp,painter)
    assert painter.calls
    layer.visible = False
    painter = Painter()
    panel.draw_joints(vp,painter)
    assert not painter.calls
    assert pick_axis(panel,vp,float(xs[0]),float(ys[0])) is None
    assert not group.hidden and group.ext[KEY]["joint"]


def test_axis_guides_show_limits_and_live_parent_frame(panel,qtapp):
    from newton.axis_guides import guide_geometry
    from newton.eraser import axis_frame
    groups = seed_coupled_robot(panel)
    panel.app.scene.select([groups[2]])
    panel.app.viewport.notify_scene_changed()
    j = next(j for j in panel.axis_rows if j["uid"]==groups[2].uid)
    lines,labels = guide_geometry(panel,panel.app.viewport,j,True)
    assert {kind for p,q,kind in lines}>={"range","minimum","maximum","actual","target","zero"}
    assert len(labels)==3
    panel.start_or_pause()
    wait(qtapp,lambda:panel.session.ready)
    uid = groups[1].uid
    moved = QMatrix4x4(panel.session.frame_of(uid))
    moved.translate(1,2,3)
    panel.session.movers[uid].xform = panel.session.workspace.scene.place(uid,moved)
    anchor,*_ = axis_frame(panel,panel.app.viewport,j)
    assert anchor.x()==pytest.approx(1,abs=.001)
    assert anchor.y()==pytest.approx(2,abs=.001)
    assert anchor.z()==pytest.approx(3.65,abs=.001)
    panel.session.joint_states[j["uid"]] = dict(position=math.pi/6,velocity=0)
    lines,labels = guide_geometry(panel,panel.app.viewport,j,True)
    assert any(text=="30.0°" and kind=="actual" for p,text,kind in labels)
    panel.session.reset()


def test_collision_inspection_uses_compiled_shapes_and_refreshes_after_edits(panel,qtapp):
    from scripts.models.collision_demo import build
    from newton.model import AddDemo
    groups = build().groups
    panel.app.viewport.history.execute(AddDemo(groups))
    panel.app.scene.select([groups[1]]);panel.app.viewport.notify_scene_changed()
    try:
        panel.show_colliders.setChecked(True)
        wait(qtapp,lambda:len(panel.collision_view.colliders)==6)
        assert panel.collision_view.colliders[groups[-1].uid]["kind"]=="Convex hull"
        assert panel.collision_view.colliders[groups[-1].uid]["edges"]
        from PySide6.QtGui import QImage,QPainter
        image = QImage(1000,800,QImage.Format_ARGB32);image.fill(Qt.white)
        painter = QPainter(image);panel.draw_joints(panel.app.viewport,painter);painter.end()
        old_key = panel.collision_view.key
        panel.shape.setCurrentIndex(panel.shape.findData("sphere"))
        wait(qtapp,lambda:panel.collision_view.colliders.get(groups[1].uid,{}).get("kind")=="Sphere")
        assert panel.collision_view.key!=old_key
        panel.start_or_pause();wait(qtapp,lambda:panel.session.ready)
        assert panel.session.colliders[groups[1].uid]["kind"]=="Sphere"
        assert panel.collision_view.process is None
        panel.session.reset()
    finally:panel.show_colliders.setChecked(False)


def test_collision_pairs_restore_and_undo_preserve_body_mode_and_native_file(panel,tmp_path):
    from scripts.models.collision_demo import build
    from newton.model import AddDemo,prepare
    from newton.collision_ui import pair_command,excludes
    from formats import igz
    from core.scene import Scene
    groups = build().groups
    panel.app.viewport.history.execute(AddDemo(groups))
    a,b = groups[3:5]
    panel.app.scene.select([a]);panel.app.viewport.notify_scene_changed()
    pairs = panel.collision_pairs
    assert pairs.table.names()==[b.name]
    remove_button(pairs.table).click()
    assert not excludes(a,b)
    panel.app.viewport.history.undo();panel.app.viewport.notify_scene_changed()
    assert excludes(a,b)
    # A previously unconfigured model group remains static after adding a pair.
    groups[2].ext = None
    panel.app.viewport.history.execute(pair_command(groups[1],groups[2],False))
    assert groups[2].ext[KEY]["mode"]=="static"
    path = tmp_path/"exemptions.igz";igz.save_scene(panel.app.scene,path)
    loaded = Scene();igz.load_into(loaded,path)
    assert excludes(next(g for g in loaded.groups if g.uid==groups[1].uid),next(g for g in loaded.groups if g.uid==groups[2].uid))
    assert len(prepare(loaded)[1])==6


def test_pressing_an_axis_or_connection_point_selects_its_object_without_dragging(panel,qtapp):
    import copy
    from PySide6.QtTest import QTest
    from PySide6.QtCore import QPoint
    from newton.eraser import axis_frame
    from newton.model import box,AddDemo
    from newton.connections import apply_connection
    from newton.axis_objects import AXIS,CONNECTION,marker_of
    group = select_demo_axis(panel)
    scene,vp = panel.app.scene,panel.app.viewport
    anchor = box("Anchor",(9,9,2),(.1,.1,.1),mode="static");vp.history.execute(AddDemo([anchor]))
    panel.app.window.show();vp.resize(800,600);qtapp.processEvents()
    vp.camera.fit_to(*vp.scene.bounds())
    panel.app.window._activate_tool("select")
    select = vp.active_tool
    j = next(j for j in panel.axis_rows if j["uid"]==group.uid)
    anchor_point,*_ = axis_frame(panel,vp,j)
    before = copy.deepcopy(group.ext)
    xs,ys,_ = vp.world_to_pixels([list(anchor_point.toTuple())])
    point = QPoint(round(xs[0]),round(ys[0]))
    QTest.mousePress(vp,Qt.LeftButton,Qt.NoModifier,point)
    QTest.mouseMove(vp,point+QPoint(35,20))
    QTest.mouseRelease(vp,Qt.LeftButton,Qt.NoModifier,point+QPoint(35,20));qtapp.processEvents()
    assert group.ext==before,"no Newton drag handle edits the axis; the host tools do"
    QTest.mouseClick(vp,Qt.LeftButton,Qt.NoModifier,point);qtapp.processEvents()
    assert vp.active_tool is select and scene.selection=={marker_of(scene,group,AXIS)}
    apply_connection(panel,group,dict(target=anchor.uid,point=list(anchor_point.toTuple()),type="ball"))
    xs,ys,_ = vp.world_to_pixels([list(anchor_point.toTuple())])
    QTest.mouseClick(vp,Qt.LeftButton,Qt.NoModifier,QPoint(round(xs[0]),round(ys[0])));qtapp.processEvents()
    assert vp.active_tool is select and scene.selection=={marker_of(scene,group,CONNECTION)}


def test_axis_labels_are_larger_separated_and_pickable(panel):
    from PySide6.QtGui import QImage,QPainter,QFontMetrics
    from newton.eraser import pick_axis
    group = select_demo_axis(panel)
    vp = panel.app.viewport
    image = QImage(1200,900,QImage.Format_ARGB32);image.fill(Qt.white)
    painter = QPainter(image)
    panel.draw_joints(vp,painter);painter.end()
    hits = panel.axis_label_hits
    assert len(hits)==1,"one plate per axis: name, minimum, maximum and actual position"
    assert all(r.height()>=4*QFontMetrics(vp.font()).height()+10 for r,uid in hits)
    assert all(not a.intersects(b) for i,(a,_) in enumerate(hits) for b,_ in hits[i+1:])
    assert all(not rect.intersects(axis) for rect,uid in hits for axis in panel.axis_obstacles)
    rect,uid = hits[0]
    assert pick_axis(panel,vp,rect.center().x(),rect.center().y())==uid==group.uid


def test_axis_labels_follow_the_toolbar_icon_size(panel):
    from PySide6.QtCore import QSettings
    from PySide6.QtGui import QImage,QPainter
    select_demo_axis(panel)
    vp = panel.app.viewport
    heights = {}
    try:
        for px in (20,24,40):
            QSettings().setValue("ui/toolbar_icon_px",px)
            image = QImage(1200,900,QImage.Format_ARGB32);image.fill(Qt.white)
            painter = QPainter(image);panel.draw_joints(vp,painter);painter.end()
            heights[px] = max(r.height() for r,uid in panel.axis_label_hits)
    finally:
        QSettings().remove("ui/toolbar_icon_px")
    assert heights[20]<=heights[24]<heights[40]


def test_axis_placement_uses_the_native_line_geometry_and_world_axis_snaps(panel):
    from tools.line import LineTool
    from newton.joints import PlacementTool
    from newton.model import box,AddDemo
    from core.group import world_mesh
    group = box("Snap reference",(2,0,1),(1,1,1))
    vp = panel.app.viewport
    vp.history.execute(AddDemo([group]))
    vp.resize(1000,700);vp.camera.set_aspect(1000,700)
    vp.camera.fit_to(*vp.scene.bounds())
    line = LineTool()
    placement = PlacementTool(lambda *a:None,lambda:None)
    points = [v.position for v in world_mesh(group).vertices]
    answers = []
    for point in points:
        xs,ys,front = vp.world_to_pixels([list(point.toTuple())])
        if not front[0]:continue
        x,y = float(xs[0])+1,float(ys[0])+1
        vp.set_active_tool(line);expected = vp._snap_at(x,y,Qt.NoModifier)
        # Fresh placement tool: the previous one was deactivated by the line.
        placement = PlacementTool(lambda *a:None,lambda:None)
        vp.set_active_tool(placement);actual = vp._snap_at(x,y,Qt.NoModifier)
        if expected and expected.kind in ("endpoint","midpoint","vertex"):
            assert actual.kind==expected.kind
            assert (actual.point-expected.point).length()<1e-5
            answers.append(actual)
    assert len(answers)>=2
    start = QVector3D(3,3,2)
    vp.camera.target = start
    vp.camera.distance = 8
    vp.camera.pitch = math.radians(30)
    vp.camera.yaw = math.radians(-45)
    for axis in (QVector3D(1,0,0),QVector3D(0,1,0),QVector3D(0,0,1)):
        point = start+axis
        xs,ys,front = vp.world_to_pixels([list(point.toTuple())])
        line = LineTool();vp.set_active_tool(line);line.start_point = start
        expected = vp._snap_at(float(xs[0])+1,float(ys[0])+1,Qt.NoModifier)
        placement = PlacementTool(lambda *a:None,lambda:None)
        vp.set_active_tool(placement);placement.anchor = start
        actual = vp._snap_at(float(xs[0])+1,float(ys[0])+1,Qt.NoModifier)
        assert expected is not None and expected.kind in ("axis","axis_inference")
        assert actual.kind==expected.kind and actual.axis==expected.axis
        assert (actual.point-expected.point).length()<1e-5


def test_sidebar_position_slider_uses_linear_limits_and_one_undo_per_drag(panel):
    set_units(panel,"mm")
    group = select_demo_axis(panel,"Linear carriage")
    control = panel.ranges["target"]
    assert (control.a,control.b)==pytest.approx((-700,700))
    assert (panel.target.minimum(),panel.target.maximum())==pytest.approx((-700,700))
    hist = panel.app.viewport.history
    before = len(hist.undo_stack)
    control.slider.sliderPressed.emit()
    control.slider.setValue(7500)
    assert group.ext[KEY]["joint"]["target"]==pytest.approx(.35)
    control.slider.setValue(8500)
    control.slider.sliderReleased.emit()
    assert group.ext[KEY]["joint"]["target"]==pytest.approx(.49)
    assert len(hist.undo_stack)==before+1
    hist.undo();panel.app.viewport.notify_scene_changed()
    assert group.ext[KEY]["joint"]["target"]==0
    hist.redo();panel.app.viewport.notify_scene_changed()
    assert group.ext[KEY]["joint"]["target"]==pytest.approx(.49)
    panel.upper.setValue(300)
    assert control.b==300 and panel.target.maximum()==300
    assert group.ext[KEY]["joint"]["target"]==pytest.approx(.3)
    panel.lower.setValue(-100)
    assert control.a==-100 and panel.target.minimum()==-100


def test_sidebar_limit_hardness_slider_is_one_undo_step_and_follows_the_limits_switch(panel):
    group = select_demo_axis(panel)
    assert panel.hardness.value()==100 and "limit_hardness" not in group.ext[KEY]["joint"]
    control = panel.ranges["limit_hardness"]
    hist = panel.app.viewport.history
    before = len(hist.undo_stack)
    control.slider.sliderPressed.emit()
    control.slider.setValue(5000)
    control.slider.setValue(2500)
    control.slider.sliderReleased.emit()
    assert group.ext[KEY]["joint"]["limit_hardness"]==pytest.approx(.25)
    assert len(hist.undo_stack)==before+1
    hist.undo();panel.app.viewport.notify_scene_changed()
    assert panel.hardness.value()==100
    panel.limited.setChecked(False)
    assert not control.slider.isEnabled() and not panel.hardness.isEnabled()


def test_sidebar_angle_slider_keeps_precise_multi_turn_input_and_passive_state(panel):
    group = select_demo_axis(panel)
    panel.upper.setValue(360)
    assert panel.ranges["upper"].b==360
    panel.target.setValue(270)
    assert panel.ranges["target"].slider.value()==7500
    assert group.ext[KEY]["joint"]["target"]==pytest.approx(1.5*math.pi)
    before = len(panel.app.viewport.history.undo_stack)
    panel.refresh()
    assert len(panel.app.viewport.history.undo_stack)==before
    panel.drive.setCurrentIndex(panel.drive.findData("free"))
    assert panel.ranges["target"].isHidden()
    panel.limited.setChecked(False)
    assert not panel.ranges["lower"].slider.isEnabled()
    assert not panel.ranges["upper"].slider.isEnabled()


def test_sidebar_keeps_selected_configuration_visible_but_disabled_in_simulation(panel,qtapp):
    group = select_demo_axis(panel)
    assert panel.heading.text().endswith(group.name)
    assert panel.editor.header.text()=="Generic"
    assert panel.editor.parentWidget().layout().itemAt(0).widget() is panel.editor
    panel.body_section.set_open(True)
    panel.start_or_pause();wait(qtapp,lambda:panel.session.ready)
    assert all(not w.isHidden() for w in panel.selection_widgets)
    assert all(not fold.body.isEnabled() and fold.header.isEnabled() for fold in panel.sections)
    assert panel.heading.text().endswith(group.name)
    panel.body_section.set_open(False);panel.body_section.set_open(True)
    panel.session.reset()
    assert panel.editor.body.isEnabled() and panel.joint_box.body.isEnabled()
    assert not panel.body_section.body.isHidden()


def test_sidebar_sections_fold_and_remember_their_state(panel):
    from views.fold_section import FoldSection
    folds = panel.findChildren(FoldSection)
    assert set(folds)==set(panel.sections)
    assert not any(isinstance(w,QCheckBox) and w.text()=="More settings" for w in panel.findChildren(QCheckBox))
    panel.body_section.set_open(True)
    assert not panel.body_section.body.isHidden()
    assert QSettings().value("newton/open_body")=="1"
    panel.body_section.set_open(False)
    assert panel.body_section.body.isHidden()
    assert QSettings().value("newton/open_body")=="0"


def test_deceleration_sync_custom_value_undo_and_native_save(panel,tmp_path):
    from formats import igz
    from core.scene import Scene
    group = select_demo_axis(panel)
    panel.acceleration.setValue(80)
    assert panel.deceleration.value()==80 and not panel.deceleration.isEnabled()
    assert group.ext[KEY]["joint"]["deceleration"]==pytest.approx(math.radians(80))
    panel.deceleration_sync.setChecked(False);panel.deceleration.setValue(20)
    panel.acceleration.setValue(120)
    assert panel.deceleration.value()==20
    panel.deceleration_sync.setChecked(True)
    assert panel.deceleration.value()==120
    panel.app.viewport.history.undo();panel.app.viewport.notify_scene_changed()
    assert not panel.deceleration_sync.isChecked() and panel.deceleration.value()==20
    path = tmp_path/"braking.igz";igz.save_scene(panel.app.scene,path)
    loaded = Scene();igz.load_into(loaded,path)
    j = next(g for g in loaded.groups if g.uid==group.uid).ext[KEY]["joint"]
    assert j["deceleration"]==pytest.approx(math.radians(20)) and not j["deceleration_sync"]


def test_collision_preferences_default_off_and_use_native_shortcuts(panel):
    from PySide6.QtCore import QSettings
    from PySide6.QtGui import QKeySequence
    from views.preferences_dialog import PreferencesDialog
    from views.shortcuts import save_shortcut,apply_user_shortcuts
    st = QSettings();key="newton/show_colliders_by_default"
    old=st.value(key,None);old_keys=panel.collision_action.shortcuts()
    try:
        st.remove(key)
        panel.show_colliders.setChecked(False)
        assert panel.show_colliders.isHidden()
        dialog = PreferencesDialog(panel.app.window)
        page = dialog.newton_page
        assert not page.colliders.isChecked()
        page.configure_shortcut()
        assert dialog._tabs.currentWidget() is dialog._shortcuts
        page.colliders.setChecked(True)
        dialog.reject();dialog.deleteLater()
        assert not panel.collision_view.enabled
        save_shortcut(panel.collision_action,[QKeySequence("Ctrl+Alt+F12")])
        apply_user_shortcuts(panel.app.window)
        assert panel.collision_action.shortcut().toString()=="Ctrl+Alt+F12"
        panel.collision_action.trigger()
        assert panel.collision_view.enabled
        assert st.value(key,None) is None  # temporary toggle is not a startup preference
        panel.show_colliders.setChecked(False)
    finally:
        save_shortcut(panel.collision_action,old_keys)
        apply_user_shortcuts(panel.app.window)
        if old is None:st.remove(key)
        else:st.setValue(key,old)


def test_eraser_cancel_and_shift_preserve_axis_and_normal_geometry_erase_still_works(panel,monkeypatch):
    from PySide6.QtCore import QPointF
    group = select_demo_axis(panel)
    vp = panel.app.viewport
    xs,ys,_ = vp.world_to_pixels([group.ext[KEY]["joint"]["pivot"]])
    panel.app.window._activate_tool("eraser")
    eraser = vp.active_tool
    ctx = SimpleNamespace(viewport=vp,screen=QPointF(float(xs[0]),float(ys[0])),modifiers=Qt.NoModifier)
    before = len(vp.history.undo_stack)
    eraser.on_click(ctx)
    eraser.on_cancel(vp)
    eraser.on_release(vp)
    assert group.ext[KEY]["joint"]
    assert len(vp.history.undo_stack)==before
    ctx.modifiers = Qt.ShiftModifier
    eraser.on_click(ctx)
    eraser.on_release(vp)
    assert group.ext[KEY]["joint"]
    assert group in vp.scene.groups and not group.hidden
    monkeypatch.setattr(vp,"pick_text_label",lambda *a,**kw:None)
    monkeypatch.setattr(vp,"pick_visible_edge",lambda *a:None)
    monkeypatch.setattr(vp,"pick_group",lambda *a:group)
    ctx.screen,ctx.modifiers = QPointF(20,20),Qt.NoModifier
    eraser.on_click(ctx)
    eraser.on_release(vp)
    assert group not in vp.scene.groups
    vp.history.undo()
    assert group in vp.scene.groups

def test_profile_values_inspect_builtin_and_edit_custom_without_precision_loss(panel,monkeypatch):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QInputDialog
    from newton import profiles
    st = QSettings();old = st.value(profiles.STORE);st.remove(profiles.STORE)
    try:
        group = select_demo_axis(panel)
        panel.show_profiles();editor = panel.profile_manager.editor
        assert editor.parameters.name.isReadOnly()
        assert editor.parameters.mass.isReadOnly()
        assert editor.parameters.motion['force'].value()==100
        monkeypatch.setattr(QInputDialog,'getText',lambda *a,**kw:('Editable',True))
        editor.duplicate();assert len(profiles.custom_profiles())==1
        p = editor.parameters
        assert not p.mass.isReadOnly()
        original_speed = profiles.custom_profiles()[0]['joint']['max_speed']
        p.mass.setValue(4.25)
        assert profiles.custom_profiles()[0]['body']['mass']==4.25
        assert profiles.custom_profiles()[0]['joint']['max_speed']==original_speed
        p.overrides.gravity[2].setValue(0)
        assert profiles.custom_profiles()[0]['body']['simulation_override']['gravity']==[0,0,0]
        assert profiles.builtins()[0]['body']['mass']==1
    finally:
        if old is None:st.remove(profiles.STORE)
        else:st.setValue(profiles.STORE,old)


def test_profile_sync_tracks_local_and_profile_changes_and_undo(panel,tmp_path):
    import copy
    from PySide6.QtCore import QSettings
    from newton import profiles,profile_sync
    from newton.model import settings
    st = QSettings();old = st.value(profiles.STORE)
    try:
        group = select_demo_axis(panel)
        p = profiles.save_custom(profiles.from_group(group,'Tracked'))
        panel.apply_profile(p)
        assert profile_sync.status(group,p)=='In sync'
        assert group.uid in panel.controls.rows
        panel.mass.setValue(3)
        assert profile_sync.status(group,p)=='Local changes'
        p['body']['mass']=5;p=profiles.save_custom(p)
        panel.refresh_profiles()
        assert profile_sync.status(group,p)=='Profile changed'
        original = copy.deepcopy(group.ext);mesh = group.mesh
        xform = list(group.xform.data());axis = copy.deepcopy(settings(group)['joint'])
        count = len(panel.app.viewport.history.undo_stack)
        panel.sync_profile()
        assert settings(group)['mass']==5
        assert settings(group)['joint']==axis
        assert group.mesh is mesh and list(group.xform.data())==xform
        assert profile_sync.status(group,p)=='In sync'
        assert len(panel.app.viewport.history.undo_stack)==count+1
        from formats import igz
        path = tmp_path/'linked-profile.igz';igz.save_scene(panel.app.scene,path)
        from core.scene import Scene
        loaded = Scene();igz.load_into(loaded,path)
        restored = next(g for g in loaded.groups if g.uid==group.uid)
        assert settings(restored)['profile_link']==settings(group)['profile_link']
        panel.app.viewport.history.undo();assert group.ext==original
        profiles.delete_custom(p['id']);panel.refresh_profiles()
        assert not panel.profile_sync.isEnabled()
        assert profile_sync.status(group,None)=='Missing profile'
    finally:
        if old is None:st.remove(profiles.STORE)
        else:st.setValue(profiles.STORE,old)


def test_preferences_bulk_sync_is_staged_cancel_safe_and_one_undo(panel):
    import copy
    from PySide6.QtCore import QSettings
    from views.preferences_dialog import PreferencesDialog
    from newton import profiles
    from newton.model import box,AddDemo,settings
    st = QSettings();old = st.value(profiles.STORE);st.remove(profiles.STORE)
    try:
        a,b = box('A',(0,0,1),(.1,.1,.1)),box('B',(1,0,1),(.1,.1,.1))
        panel.app.viewport.history.execute(AddDemo([a,b]))
        p = profiles.save_custom(profiles.from_group(a,'Shared'))
        for g in (a,b):
            panel.app.scene.select([g]);panel.refresh()
            panel.apply_profile(p)
        original = [copy.deepcopy(g.ext) for g in (a,b)]
        for accept in (False,True):
            dialog = PreferencesDialog(panel.app.window);editor = dialog.newton_page.profiles
            editor.list.setCurrentRow(8)
            editor.parameters.mass.setValue(6)
            editor.sync_linked()
            assert [g.ext for g in (a,b)]==original
            assert profiles.custom_profiles()[0]['body']['mass']==1
            before = len(panel.app.viewport.history.undo_stack)
            if accept:
                dialog.accept();assert len(panel.app.viewport.history.undo_stack)==before+1
                assert all(settings(g)['mass']==6 for g in (a,b))
                assert profiles.custom_profiles()[0]['body']['mass']==6
                panel.app.viewport.history.undo();assert [g.ext for g in (a,b)]==original
            else:dialog.reject();assert len(panel.app.viewport.history.undo_stack)==before
            dialog.deleteLater()
        # Legacy bodies can be associated without changing parameters, then synced.
        panel.app.scene.select([a,b]);panel.refresh()
        dialog = PreferencesDialog(panel.app.window);editor = dialog.newton_page.profiles
        editor.list.setCurrentRow(6);editor.link_selection();editor.sync_linked()
        assert settings(a)['mode']=='dynamic'
        dialog.accept();assert all(settings(g)['mode']=='static' for g in (a,b))
        panel.app.viewport.history.undo();assert [g.ext for g in (a,b)]==original
        dialog.deleteLater()
    finally:
        if old is None:st.remove(profiles.STORE)
        else:st.setValue(profiles.STORE,old)


def test_preferences_apply_commits_the_newton_page_once_and_keeps_the_dialog(panel):
    import copy
    from PySide6.QtCore import QSettings
    from views.preferences_dialog import PreferencesDialog
    from newton import profiles
    from newton.model import box,AddDemo,settings
    if not hasattr(PreferencesDialog,"apply"):pytest.skip("host before 0.6.4 has no Apply button")
    st = QSettings();key = "newton/show_colliders_by_default"
    old,old_colliders = st.value(profiles.STORE),st.value(key)
    st.remove(profiles.STORE);st.setValue(key,False)
    try:
        a,b = box('A',(0,0,1),(.1,.1,.1)),box('B',(1,0,1),(.1,.1,.1))
        panel.app.viewport.history.execute(AddDemo([a,b]))
        p = profiles.save_custom(profiles.from_group(a,'Shared'))
        for g in (a,b):
            panel.app.scene.select([g]);panel.refresh()
            panel.apply_profile(p)
        original = [copy.deepcopy(g.ext) for g in (a,b)]
        dialog = PreferencesDialog(panel.app.window);page = dialog.newton_page;editor = page.profiles
        page.colliders.setChecked(True)
        editor.list.setCurrentRow(8);editor.parameters.mass.setValue(6);editor.sync_linked()
        before = len(panel.app.viewport.history.undo_stack)
        dialog.apply()
        assert str(st.value(key)).lower()=="true"
        assert all(settings(g)['mass']==6 for g in (a,b))
        assert len(panel.app.viewport.history.undo_stack)==before+1
        dialog.apply();dialog.accept()
        assert len(panel.app.viewport.history.undo_stack)==before+1
        panel.app.viewport.history.undo();assert [g.ext for g in (a,b)]==original
        dialog.deleteLater()
    finally:
        if old is None:st.remove(profiles.STORE)
        else:st.setValue(profiles.STORE,old)
        if old_colliders is None:st.remove(key)
        else:st.setValue(key,old_colliders)


def test_bulk_profile_sync_preflights_all_bodies_without_partial_changes(panel):
    import copy
    from newton import profiles,profile_sync
    from newton.model import box,AddDemo
    a = select_demo_axis(panel);b = box('No axis',(2,0,1),(.1,.1,.1))
    panel.app.viewport.history.execute(AddDemo([b]))
    original = [copy.deepcopy(g.ext) for g in (a,b)]
    with pytest.raises(ValueError,match='Place an axis'):
        profile_sync.command(panel.app.scene,{a.uid:profiles.builtins()[0],b.uid:profiles.builtins()[0]})
    assert [g.ext for g in (a,b)]==original

def test_link_legacy_body_keeps_implicit_static_behaviour_and_undo(panel):
    from newton.model import box,AddDemo,settings
    group = box('Legacy',(0,0,1),(.1,.1,.1));group.ext = None
    panel.app.viewport.history.execute(AddDemo([group]))
    panel.app.scene.select([group]);panel.refresh();panel.show_profiles()
    editor = panel.profile_manager.editor;editor.list.setCurrentRow(7)
    editor.link_selection()
    assert settings(group)['mode']=='static' and settings(group)['profile_link']
    panel.app.viewport.history.undo();assert group.ext is None


def test_axis_placement_previews_the_axis_along_the_hover_direction(panel,qtapp):
    from newton.model import box,AddDemo
    from newton.axis_guides import axis_rows
    group = box("Flap",(2,0,2),(.5,.5,.5))
    panel.app.viewport.history.execute(AddDemo([group]))
    panel.app.scene.select([group])
    panel.refresh()
    panel.actions["rotate"].trigger()
    tool,vp = panel.placement,panel.app.viewport
    tool.on_hover(SimpleNamespace(world=QVector3D(2,0,2),viewport=vp))
    assert axis_rows(panel)==[],"no preview before the origin is picked"
    tool.on_click(SimpleNamespace(world=QVector3D(2,0,2),viewport=vp))
    tool.on_hover(SimpleNamespace(world=QVector3D(2,3,2),viewport=vp))
    [row] = axis_rows(panel)
    assert row["uid"]==group.uid and row["type"]=="hinge"
    assert row["pivot"]==pytest.approx([2,0,2]) and row["axis"]==pytest.approx([0,1,0])
    assert panel.gizmo_sizes[group.uid]==pytest.approx(.1)
    from PySide6.QtGui import QImage,QPainter
    image = QImage(400,300,QImage.Format_ARGB32);image.fill(Qt.white)
    painter = QPainter(image);panel.draw_joints(vp,painter);painter.end()
    tool.on_key(vp,Qt.Key_X,Qt.NoModifier)
    tool.on_key(vp,Qt.Key_Return,Qt.NoModifier)
    qtapp.processEvents()
    assert group.ext[KEY]["joint"]["axis"]==[1,0,0]
    panel.refresh()
    panel.actions["rotate"].trigger()  # re-placing must not draw the old axis next to the preview
    panel.placement.on_click(SimpleNamespace(world=QVector3D(2,0,2.2),viewport=vp))
    panel.placement.on_hover(SimpleNamespace(world=QVector3D(2,0,3),viewport=vp))
    rows = axis_rows(panel)
    assert [r["uid"] for r in rows]==[group.uid] and rows[0]["axis"]==pytest.approx([0,0,1])


def test_axis_objects_mirror_joints_and_host_transforms_move_the_axis(panel,qtapp):
    from core.history import MoveGroupCommand,RotateGroupCommand,DeleteGroupCommand,InsertGroupCommand
    from core.group import copy_group
    from newton.axis_objects import markers,owner_id,placement
    from newton.model import AXES_LAYER,prepare
    group = select_demo_axis(panel)
    scene,history = panel.app.scene,panel.app.viewport.history
    [marker] = [m for m in markers(scene) if owner_id(m)==group.uid]
    joint = lambda:group.ext[KEY]["joint"]
    assert marker.layer==AXES_LAYER and not marker.mesh.faces
    assert placement(marker)[0]==pytest.approx(joint()["pivot"],abs=1e-5)
    assert all(s["uid"]!=marker.uid for s in prepare(scene)[1]),"axis objects never take part in the simulation"
    scene.select([marker])
    assert panel.selected()==[group],"a selected axis object stands for its body"
    steps = len(history.undo_stack)
    original = dict(joint())
    history.execute(MoveGroupCommand(marker,QVector3D(0,.5,0)))
    assert len(history.undo_stack)==steps+1,"moving the axis and writing the joint is one undo step"
    assert joint()["pivot"]==pytest.approx([original["pivot"][0],original["pivot"][1]+.5,original["pivot"][2]],abs=1e-5)
    history.execute(RotateGroupCommand(marker,QVector3D(*joint()["pivot"]),QVector3D(1,0,0),90))
    assert joint()["axis"]==pytest.approx([0,-1,0],abs=1e-5)
    history.undo();history.undo()
    assert joint()["pivot"]==pytest.approx(original["pivot"]) and joint()["axis"]==pytest.approx(original["axis"])
    assert placement(marker)[0]==pytest.approx(original["pivot"],abs=1e-5)
    history.redo()
    assert placement(marker)[0]==pytest.approx(joint()["pivot"],abs=1e-5)
    history.undo()
    # Moving the body carries joint and axis object along.
    history.execute(MoveGroupCommand(group,QVector3D(1,0,0)))
    assert placement(marker)[0]==pytest.approx([original["pivot"][0]+1,*original["pivot"][1:]],abs=1e-5)
    history.undo()
    # A pasted copy of the axis object is dropped; a copy of the body gets its own.
    history.execute(InsertGroupCommand(copy_group(marker)))
    assert [m for m in markers(scene) if owner_id(m)==group.uid]==[marker]
    twin = copy_group(group)
    history.execute(InsertGroupCommand(twin))
    assert len([m for m in markers(scene) if owner_id(m)==twin.uid])==1
    history.undo()
    assert not any(owner_id(m)==twin.uid for m in markers(scene))
    # Deleting the axis object deletes the axis, in one undo step.
    history.execute(DeleteGroupCommand(marker))
    assert joint() is None and marker not in scene.groups
    history.undo()
    assert joint()==original and marker in scene.groups


def test_documents_without_axis_objects_get_them_on_load_without_an_undo_step(panel):
    from newton.axis_objects import markers
    group = select_demo_axis(panel)
    scene,history = panel.app.scene,panel.app.viewport.history
    for m in markers(scene):scene.groups.remove(m)
    history.clear()
    panel.selection_signature = None
    panel.refresh()
    assert [m.ext[KEY]["axis_of"] for m in markers(scene)]==[g.uid for g in scene.groups if (g.ext or {}).get(KEY,{}).get("joint")]
    assert not history.undo_stack


def test_a_document_rebuilding_its_axis_objects_opens_clean_and_stays_clean_after_a_simulation(panel,qtapp):
    from core.history import MoveGroupCommand
    from newton.axis_objects import markers
    win = panel.window()
    # Saved before axis objects existed: the pendulum's axis is rebuilt on open.
    assert win.open_path(Path(__file__).resolve().parents[1]/"models"/"domino-30-with-pendulum.igz")
    scene = panel.app.scene
    assert markers(scene) and not win._is_dirty() and not win.windowTitle().endswith("*")
    panel.start_or_pause()
    wait(qtapp,lambda:panel.session.ready,30)
    panel.session.reset()
    wait(qtapp,lambda:not panel.session.workspace)
    assert not win._is_dirty() and not win.windowTitle().endswith("*")
    body = next(g for g in scene.groups if g not in markers(scene))
    panel.app.viewport.history.execute(MoveGroupCommand(body,QVector3D(.1,0,0)))
    assert win._is_dirty(),"a real edit still marks the document"


def test_dragging_a_body_previews_its_axis_object_and_dragging_the_axis_object_its_glyph(panel):
    from newton.axis_objects import markers,owner_id
    group = select_demo_axis(panel)
    vp = panel.app.viewport
    [marker] = [m for m in markers(panel.app.scene) if owner_id(m)==group.uid]
    vp.begin_groups_preview([group])
    assert id(marker) in vp._preview_groups and group.uid in vp._newton_preview_axes
    vp.end_groups_preview()
    vp.begin_groups_preview([marker])
    assert group.uid in vp._newton_preview_axes and group.uid not in vp._newton_preview_bodies
    vp.end_groups_preview()


def test_hinge_placement_sets_the_zero_direction_and_start_angle(panel,qtapp):
    from newton.model import box,AddDemo
    from newton.axis_guides import axis_rows
    from newton.axis_objects import markers,owner_id,placement
    from core.history import RotateGroupCommand
    group = box("Flap",(2.5,0,2),(1,.1,.5))
    panel.app.viewport.history.execute(AddDemo([group]))
    panel.app.scene.select([group]);panel.refresh()
    panel.actions["rotate"].trigger()
    tool,vp = panel.placement,panel.app.viewport
    tool.on_click(SimpleNamespace(world=QVector3D(2,0,2),viewport=vp))
    tool.on_key(vp,Qt.Key_Z,Qt.NoModifier)
    assert panel.placement is tool,"a hinge asks for its 0° direction"
    tool.on_hover(SimpleNamespace(world=QVector3D(2,1,2.4),viewport=vp))
    [row] = axis_rows(panel)
    assert row["zero"]==pytest.approx([0,1,0]) and row["start"]==pytest.approx(-math.pi/2)
    tool.on_click(SimpleNamespace(world=QVector3D(2,1,2.4),viewport=vp))
    qtapp.processEvents()
    joint = group.ext[KEY]["joint"]
    assert joint["zero"]==pytest.approx([0,1,0]) and joint["start"]==pytest.approx(-math.pi/2)
    [marker] = [m for m in markers(panel.app.scene) if owner_id(m)==group.uid]
    assert placement(marker)[2]==pytest.approx([0,1,0],abs=1e-5),"the axis object carries the 0° direction"
    # Turning the axis object about its own axis turns the 0° direction and the start angle.
    vp.history.execute(RotateGroupCommand(marker,QVector3D(2,0,2),QVector3D(0,0,1),90))
    joint = group.ext[KEY]["joint"]
    assert joint["zero"]==pytest.approx([-1,0,0],abs=1e-5) and joint["start"]==pytest.approx(math.pi,abs=1e-5)
    # Turning the body turns the 0° direction with it; the start angle stays.
    vp.history.execute(RotateGroupCommand(group,QVector3D(2,0,2),QVector3D(0,0,1),90))
    joint = group.ext[KEY]["joint"]
    assert joint["zero"]==pytest.approx([0,-1,0],abs=1e-5) and joint["start"]==pytest.approx(math.pi,abs=1e-5)


def test_control_panel_marks_errors_and_warnings_but_not_hints(panel):
    controls = panel.controls
    panel.session.message.emit("The Newton process did not answer within 15 seconds. The simulation was reset.","error")
    assert not controls.banner.isHidden() and controls.banner_mark.accessibleName()=="Error"
    panel.session.message.emit("The model cannot be saved during the simulation. Reset the simulation first.","warning")
    assert not controls.banner.isHidden() and controls.banner_mark.accessibleName()=="Warning"
    controls.message("The simulation was reset and the original model is restored.")
    assert controls.banner.isHidden() and controls.hint.text()=="The simulation was reset and the original model is restored."


def test_control_panel_is_a_bottom_dock_under_the_view_and_the_sidebar_keeps_its_height(panel):
    window,dock = panel.app.window,panel.controls.dock
    assert window.dockWidgetArea(dock)==Qt.BottomDockWidgetArea
    # The host's restoreState undoes the corner; the next refresh puts it back.
    # Not asserted before it: in tests the host restores after setup, from whatever layout .test-state last saved.
    window.setCorner(Qt.BottomRightCorner,Qt.BottomDockWidgetArea)
    panel.controls.refresh([],False)
    assert window.corner(Qt.BottomRightCorner)==Qt.RightDockWidgetArea


def test_toolbar_action_shows_and_hides_the_control_panel(panel):
    dock = panel.controls.dock
    dock.hide()
    panel.actions["controls"].trigger()
    assert not dock.isHidden()
    panel.actions["controls"].trigger()
    assert dock.isHidden()


def message_text(controls):
    """The text the control panel shows: the banner for errors and warnings, the header line otherwise."""
    return controls.hint.text() if controls.banner.isHidden() else controls.banner_text.text()


def squashed_widgets(root):
    """Visible controls the layout gave less height than they need; a spin box's inner line edit is always smaller."""
    from PySide6.QtWidgets import QWidget,QAbstractSpinBox,QComboBox,QPushButton,QCheckBox,QLabel,QLineEdit
    kinds = (QAbstractSpinBox,QComboBox,QPushButton,QCheckBox,QLabel,QLineEdit)
    return [(type(w).__name__,w.height(),w.minimumSizeHint().height()) for w in root.findChildren(QWidget)
        if isinstance(w,kinds) and w.isVisible() and not isinstance(w.parentWidget(),QAbstractSpinBox)
        and w.height()<w.minimumSizeHint().height()-1]


def label_rows(root):
    """(text label, drawing label) of every visible form label; the text must stay beside the drawing."""
    from PySide6.QtWidgets import QWidget
    return [(w.text_label,w.icon_label) for w in root.findChildren(QWidget)
            if hasattr(w,"text_label") and w.isVisible()]


def test_sidebar_checkbox_toggles_on_its_drawn_box_and_on_its_text(qtapp):
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    from newton.toolbar import IconCheck
    box = IconCheck("Use limits");box.resize(240,24);box.show()
    for x in (10,30,60,150):
        box.setChecked(False)
        QTest.mouseClick(box,Qt.LeftButton,pos=QPoint(x,10))
        assert box.isChecked(),x


@pytest.mark.parametrize("width",[600,400,300,280,260])
def test_sidebar_rows_keep_their_height_at_every_width(panel,qtapp,width):
    from newton.model import box,AddDemo,Configure
    from newton.connections import apply_connection
    from newton.flexible import make
    door = select_demo_axis(panel)
    vp = panel.app.viewport
    anchor = box("Anchor",(9,9,2),(.1,.1,.1),mode="static")
    rope = make("Rope",[[i*.1,3,2] for i in range(12)])
    vp.history.execute(AddDemo([anchor,rope]))
    apply_connection(panel,door,dict(target=anchor.uid,point=[0,0,2],type="hinge",axis=[0,0,1]))
    vp.history.execute(Configure([door],dict(simulation_override=dict(gravity=[0,0,-1])),partial=True))
    panel.app.window.resize(1500,2500);panel.app.window.show();panel.show_sidebar()
    panel.setFixedWidth(width)
    # Switching from a body without a connection to one with it changes which rows show.
    for body in (anchor,door,rope,door):
        panel.app.scene.select([body]);vp.notify_scene_changed();panel.refresh()
        for fold in panel.sections:fold.set_open(True)
        for _ in range(4):qtapp.processEvents()
        assert not squashed_widgets(panel),(body.name,squashed_widgets(panel))
        scroll = panel.sections[0].parentWidget().parentWidget().parentWidget()
        assert scroll.horizontalScrollBar().maximum()==0,"no sideways scrolling"
        for text,image in label_rows(panel):
            assert text.mapTo(panel,text.rect().topLeft()).x()>image.mapTo(panel,image.rect().topRight()).x(),text.text()
            assert text.mapTo(panel,text.rect().topLeft()).y()<image.mapTo(panel,image.rect().bottomRight()).y(),text.text()


def test_folded_sidebar_sections_stack_instead_of_sharing_the_spare_height(panel,qtapp):
    select_demo_axis(panel)
    panel.app.window.resize(1500,1100);panel.app.window.show();panel.show_sidebar()
    for fold in panel.sections:fold.set_open(False)
    for _ in range(4):qtapp.processEvents()
    shown = [f for f in panel.sections if f.isVisible()]
    layout = shown[0].parentWidget().layout()
    assert len(shown)>3 and layout.spacing()>=12
    for upper,lower in zip(shown,shown[1:]):
        assert lower.y()-(upper.y()+upper.height())==layout.spacing(),(upper.header.text(),lower.header.text())


def test_collision_exemptions_live_in_the_body_and_contact_section(panel):
    assert panel.collisions_section.isAncestorOf(panel.collision_pairs)
    assert not hasattr(panel,"collision_section")


def test_fixed_and_excluded_bodies_disable_settings_without_effect(panel):
    group = select_demo_axis(panel)
    def mode(value):
        panel.mode.setCurrentIndex(panel.mode.findData(value))
        panel.refresh()
        return {fold:fold.body.isEnabled() for fold in panel.sections}
    enabled = mode("dynamic")
    assert all(enabled.values()) and panel.mass.isEnabled()
    enabled = mode("static")
    assert group.ext[KEY]["mode"]=="static"
    assert not enabled[panel.joint_box] and not enabled[panel.coupling_section] and not enabled[panel.flexible_section]
    assert enabled[panel.body_section] and enabled[panel.connection_section] and enabled[panel.editor]
    from newton.model import reference_id
    assert panel.mass.isEnabled()==bool(reference_id(group))
    enabled = mode("ignore")
    assert not enabled[panel.body_section] and not enabled[panel.connection_section] and not enabled[panel.environment_section]
    assert enabled[panel.editor] and enabled[panel.profile_box] and panel.mode.isEnabled()
    assert not any(b.isEnabled() for b in panel.reference_buttons)


def test_locked_axis_and_connection_objects_follow_their_body_only(panel,qtapp):
    from PySide6.QtWidgets import QMenu
    from core.history import MoveGroupCommand
    from newton.model import box,AddDemo
    from newton.connections import apply_connection
    from newton.axis_objects import AXIS,CONNECTION,marker_of,placement
    group = select_demo_axis(panel)
    scene,history = panel.app.scene,panel.app.viewport.history
    anchor = box("Anchor",(9,9,2),(.1,.1,.1),mode="static");history.execute(AddDemo([anchor]))
    apply_connection(panel,group,dict(target=anchor.uid,point=[0,0,2],type="ball"))
    scene.select([group]);panel.app.viewport.notify_scene_changed();panel.refresh()
    axis,connection = marker_of(scene,group,AXIS),marker_of(scene,group,CONNECTION)
    assert panel.axis_lock.isEnabled() and not panel.axis_lock.isChecked()
    steps = len(history.undo_stack)
    panel.axis_lock.setChecked(True);panel.connection_editor.lock.setChecked(True)
    assert axis.locked and connection.locked and len(history.undo_stack)==steps+2
    panel.refresh()
    assert not panel.connection_editor.fields.isEnabled()
    menu = QMenu();panel.context_menu(menu,[group])
    assert not any(a.isEnabled() for a in menu.actions() if a.text() in ("Select axis object","Select connection object"))
    pivot = placement(axis)[0]
    history.execute(MoveGroupCommand(group,QVector3D(0,.5,0)))
    assert placement(axis)[0]==pytest.approx([pivot[0],pivot[1]+.5,pivot[2]],abs=1e-5),"a locked object still follows its body"
    history.undo();history.undo()
    assert axis.locked and not connection.locked
    history.undo()
    assert not axis.locked


def test_connection_glyph_follows_its_type_in_the_same_undo_step(panel):
    from newton.model import box,AddDemo
    from newton.connections import apply_connection
    from newton.axis_objects import CONNECTION,marker_of,glyph_name
    scene,history = panel.app.scene,panel.app.viewport.history
    a,b = box("a",(0,0,2),(1,1,1)),box("b",(2,0,2),(1,1,1),mode="static")
    history.execute(AddDemo([a,b]))
    apply_connection(panel,a,dict(target=b.uid,point=[1,0,2],type="ball"))
    marker = marker_of(scene,a,CONNECTION)
    ball = len(marker.mesh.edges)
    assert marker.ext[KEY]["glyph"].startswith("ball/") and ball>40,"equator and meridian"
    steps = len(history.undo_stack)
    apply_connection(panel,a,dict(target=b.uid,point=[1,0,2],type="fixed"))
    assert len(history.undo_stack)==steps+1 and marker_of(scene,a,CONNECTION) is marker
    assert marker.ext[KEY]["glyph"].startswith("fixed/") and len(marker.mesh.edges)==12,"a plain cube"
    history.undo()
    assert marker.ext[KEY]["glyph"].startswith("ball/") and len(marker.mesh.edges)==ball
    # A wire saved with an older drawing is rebuilt on the next sync.
    marker.ext[KEY]["glyph"] = "ball/1"
    history.execute(AddDemo([box("c",(5,5,2),(1,1,1))]))
    assert marker.ext[KEY]["glyph"]==glyph_name(a.ext[KEY]["point_attachment"])


def test_small_connection_glyphs_keep_a_readable_size_on_screen(panel,qtapp):
    from newton.connections import screen_size,RADIUS,MIN_RADIUS_PX
    vp = panel.app.viewport
    panel.app.window.show();vp.resize(800,600);qtapp.processEvents()
    vp.camera.fit_to(QVector3D(-5,-5,0),QVector3D(5,5,4))
    value = dict(point=[0,0,1],type="ball")
    size = screen_size(vp,value,.001)
    xs,ys,_ = vp.world_to_pixels([[0,0,1],[size*RADIUS,0,1],[0,size*RADIUS,1],[0,0,1+size*RADIUS]])
    import math
    assert max(math.hypot(xs[i]-xs[0],ys[i]-ys[0]) for i in (1,2,3))==pytest.approx(MIN_RADIUS_PX,rel=.05)
    assert screen_size(vp,value,2.)==2.,"large glyphs keep the body's size"


def test_collision_exemptions_and_connections_get_their_own_rim_colours(panel):
    from PySide6.QtGui import QImage,QPainter,QColor
    from newton.model import box,AddDemo
    from newton.connections import apply_connection
    from newton.collision_ui import pair_command
    from newton.axis_guides import COLOURS
    from newton import glow
    scene,vp = panel.app.scene,panel.app.viewport
    a,b,c = box("a",(0,0,2),(1,1,1)),box("b",(3,0,2),(1,1,1),mode="static"),box("c",(-3,0,2),(1,1,1))
    vp.history.execute(AddDemo([a,b,c]))
    apply_connection(panel,a,dict(target=b.uid,point=[1,0,2],type="ball"))
    vp.history.execute(pair_command(a,c,False))
    assert [g.name for g in glow.linked(scene,[c],"exemption")]==["a"]
    scene.select([a])
    panel.refresh_widgets()
    def colours():
        image = QImage(vp.width(),vp.height(),QImage.Format_ARGB32);image.fill(QColor(0,0,0,0))
        painter = QPainter(image);glow.draw(panel,vp,painter);painter.end()
        return {image.pixelColor(x,y).rgb()&0xffffff for x in range(image.width()) for y in range(image.height()) if image.pixelColor(x,y).alpha()==255}
    exemption = QColor(*COLOURS["exemption"]).rgb()&0xffffff
    found = colours()
    assert QColor(*COLOURS["connected"]).rgb()&0xffffff in found
    assert QColor(*COLOURS["actual"]).rgb()&0xffffff not in found
    assert exemption not in found,"exemptions often pair every part with every other; they show only on demand"
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QEnterEvent
    panel.collision_box.enterEvent(QEnterEvent(QPointF(1,1),QPointF(1,1),QPointF(1,1)))
    assert exemption in colours(),"hovering the exemption block shows them"
    panel.collision_box.leaveEvent(QEvent(QEvent.Leave))
    assert exemption not in colours()
    panel.collision_pairs.pick()
    try:
        assert exemption in colours(),"the exempt bodies show while the next one is picked"
    finally:
        panel.app.window._activate_tool("select")
    assert exemption not in colours()


def test_selection_outlines_linked_bodies_and_picks_outline_their_candidate(panel):
    from PySide6.QtGui import QImage,QPainter,QColor
    from newton.model import box,AddDemo
    from newton.connections import apply_connection
    from newton.interaction import ReferencePickTool
    from newton.reference_table import ChooseButton
    from newton import glow
    scene,vp = panel.app.scene,panel.app.viewport
    a,b,c,d = box("a",(0,0,2),(1,1,1)),box("b",(2,0,2),(1,1,1),mode="static"),box("c",(0,3,2),(1,1,1)),box("d",(5,5,2),(1,1,1))
    c.ext[KEY]["reference"] = a.uid
    vp.history.execute(AddDemo([a,b,c,d]))
    apply_connection(panel,a,dict(target=b.uid,point=[1,0,2],type="ball"))
    assert [g.name for g in glow.linked(scene,[a])]==["c"],"dependent body"
    assert [g.name for g in glow.linked(scene,[a],"connection")]==["b"],"connection target"
    assert [g.name for g in glow.linked(scene,[b],"connection")]==["a"],"links count in both directions"
    assert glow.linked(scene,[d])==[] and glow.linked(scene,[d],"connection")==[]
    scene.select([a])
    def painted():
        image = QImage(vp.width(),vp.height(),QImage.Format_ARGB32);image.fill(QColor(0,0,0,0))
        painter = QPainter(image);glow.draw(panel,vp,painter);painter.end()
        return sum(image.pixelColor(x,y).alpha()>0 for x in range(0,image.width(),4) for y in range(0,image.height(),4))
    linked_only = painted()
    assert linked_only>0
    tool = ReferencePickTool(lambda g:None,lambda:None,lambda g:g is not d)
    class Context:
        viewport,screen = vp,type("P",(),{"x":lambda s:0,"y":lambda s:0})()
    for picked,expected in ((d,None),(b,b),(None,None)):
        vp.pick_group = lambda x,y,g=picked:g
        tool.on_hover(Context())
        assert tool.glow_group is expected,"only a body the click would accept gets a rim"
    tool.glow_group = d
    vp.active_tool = tool
    try:
        assert painted()>linked_only
    finally:
        vp.active_tool = None
    def inside(group):
        image = QImage(vp.width(),vp.height(),QImage.Format_ARGB32);image.fill(QColor(0,0,0,0))
        painter = QPainter(image);glow.draw(panel,vp,painter);painter.end()
        world = glow.points(scene,group)
        xs,ys,_ = vp.world_to_pixels([[sum(p[i] for p in world)/len(world) for i in range(3)]])
        return image.pixelColor(int(xs[0]),int(ys[0])).alpha()
    assert inside(c)==0,"a linked rim is a plain line, so a large body does not wash over the ones in front"
    glow.offer(panel,c)
    assert inside(c)>0,"the body a click would take is filled"
    glow.offer(panel,None)
    offered = []
    button = ChooseButton("Choose…",lambda:[("b",b,"b")],lambda k:None,"none",offered.append)
    button.fill()
    button.hover(button.menu.actions()[0])
    button.menu.aboutToHide.emit()
    assert offered==[b,None]
    glow.offer(panel,b)
    assert panel.glow_candidate is b
    glow.offer(panel,None)


def test_simulation_refuses_every_edit_and_never_opens_a_group(panel,qtapp):
    from core.history import FlipFacesCommand
    from newton.session import changed_meshes
    seed_demo(panel,"Servo door")
    panel.start_or_pause();wait(qtapp,lambda:panel.session.ready)
    ws,win,vp = panel.session.workspace,panel.app.window,panel.app.viewport
    clone = next(g for g in ws.scene.groups if g.name=="Door leaf")
    loops = {id(m):[tuple(v.position.toTuple() for v in f.loop) for f in m.faces] for m,*_ in ws.marks.values()}
    def edit_everything():
        vp.scene.select([clone])
        for handler in ("_on_reverse_faces","_on_orient_faces","_on_heal_overlaps","_on_rebuild_planar",
                        "_on_explode_group","_on_split_into_pieces","_on_hide","_on_make_group"):
            getattr(win,handler)()
        vp.scene.select([clone])
        QApplication.sendEvent(vp,QKeyEvent(QEvent.KeyPress,Qt.Key_Delete,Qt.NoModifier))
        vp.history.execute(FlipFacesCommand(list(clone.mesh.faces)))
        vp.begin_group_edit(clone)
        ws.scene.begin_group_edit(clone)
    edit_everything()
    assert vp.history is ws.history and not ws.history.undo_stack
    assert ws.history.last_rejected==message_text(panel.controls)=="The model cannot be edited during the simulation. Reset the simulation first."
    assert ws.scene.edit_group is None and clone in ws.scene.groups and not clone.hidden
    assert not changed_meshes(ws.marks)
    assert loops=={id(m):[tuple(v.position.toTuple() for v in f.loop) for f in m.faces] for m,*_ in ws.marks.values()}
    panel.session.reset()
    assert "begin_group_edit" not in vp.__dict__
    assert panel.controls.hint.text()=="The simulation was reset and the original model is restored."


REFUSED = "The model cannot be edited during the simulation. Reset the simulation first."


def group_state(g):
    xform = None if g.xform is None else tuple(g.xform.data())
    return (g.name,g.hidden,getattr(g,"locked",False),g.layer,repr(g.material),xform,g.component,
            [id(c) for c in g.children or ()],[group_state(c) for c in g.children or ()])


def run_refused(ws,actions):
    """Runs each action and checks that it reached the workspace history and was refused there."""
    seen = []
    refused = ws.history.refused
    ws.history.refused = lambda text:(seen.append(text),refused(text))
    for name,action in actions:
        before = len(seen)
        action()
        assert len(seen)>before,f"{name} did not reach history.execute"
    assert set(seen)=={REFUSED} and not ws.history.undo_stack


def assembly(panel):
    """A static group holding two plain groups (no matrix of their own) and one movable box."""
    from core.group import Group,transformed_mesh
    from core.mesh import Mesh
    from newton.model import AddDemo,box
    parts = []
    for i in range(2):
        b = box(f"Part {i+1}",(i*.4,2,.5),(.3,.3,.3))
        parts.append(Group(transformed_mesh(b.mesh,b.xform),b.name))
    holder = Group(Mesh(),"Assembly");holder.adopt(parts)
    body = box("Newton body",(0,0,1),(.3,.3,.3))
    panel.app.viewport.history.execute(AddDemo([holder,body]))
    panel.app.viewport.notify_scene_changed();panel.refresh()
    return holder,parts


def test_browser_actions_are_refused_during_the_simulation(panel,qtapp):
    from newton.session import changed_meshes
    from views.outliner import COL_EYE,COL_ISOLATE,COL_LOCK,COL_NAME
    source = seed_demo(panel,"Servo door")
    states = [group_state(g) for g in source]
    panel.start_or_pause();wait(qtapp,lambda:panel.session.ready)
    ws,win = panel.session.workspace,panel.app.window
    outliner = win.project_browser.outliner
    outliner.refresh()
    leaf = next(g for g in ws.scene.groups if g.name=="Door leaf")
    frame = next(g for g in ws.scene.groups if g.name=="Door frame")
    clones = [group_state(g) for g in ws.scene.groups]
    row = lambda g:outliner._items[id(g)]
    def key(k):
        outliner.tree.setCurrentItem(row(leaf))
        QApplication.sendEvent(outliner.tree,QKeyEvent(QEvent.KeyPress,k,Qt.NoModifier))
    def select_row():
        outliner.tree.clearSelection();row(leaf).setSelected(True)
    run_refused(ws,[
        ("rename in the cell",lambda:row(leaf).setText(COL_NAME,"Renamed")),
        ("rename selected",lambda:outliner.batch_rename([leaf,frame],["A","B"])),
        ("eye",lambda:outliner.cell_clicked(row(leaf),COL_EYE)),
        ("padlock",lambda:outliner.cell_clicked(row(leaf),COL_LOCK)),
        ("isolate target",lambda:outliner.cell_clicked(row(leaf),COL_ISOLATE)),
        ("eye header",lambda:outliner._on_header_clicked(COL_EYE)),
        ("padlock header",lambda:outliner._on_header_clicked(COL_LOCK)),
        ("Space",lambda:key(Qt.Key_Space)),
        ("layer",lambda:outliner.assign_layer([leaf],"Newton test layer")),
        ("paint",lambda:outliner.paint_groups([leaf],material={"color":(1,0,0)})),
        ("remove paint",lambda:outliner.paint_groups([leaf],clear=True)),
        ("make unique",lambda:outliner.make_unique_rows([leaf])),
        ("explode",lambda:outliner.make_from_rows([leaf],"explode")),
        ("delete",lambda:outliner.delete_parts([leaf])),
        ("delete row",lambda:(select_row(),outliner.delete_row())),
    ])
    # Every clone carries a matrix, so the host itself refuses a drop into one.
    outliner.tree.apply_drop(("into",row(frame)),[row(leaf)])
    assert outliner.reparent([leaf],frame) is False
    assert message_text(panel.controls)==REFUSED
    assert [group_state(g) for g in ws.scene.groups]==clones and ws.scene.edit_group is None
    assert [group_state(g) for g in source]==states and not changed_meshes(ws.marks)
    panel.session.reset()
    assert [group_state(g) for g in source]==states


def test_properties_actions_are_refused_during_the_simulation(panel,qtapp):
    from newton.session import changed_meshes
    holder,parts = assembly(panel)
    state = group_state(holder)
    panel.start_or_pause();wait(qtapp,lambda:panel.session.ready)
    ws,win,vp = panel.session.workspace,panel.app.window,panel.app.viewport
    tray = win.tray
    clone = next(g for g in ws.scene.groups if g.name=="Assembly")
    assert [c.mesh for c in clone.children]==[p.mesh for p in parts]
    vp.scene.select([clone]);tray.on_scene_changed()
    assert tray.parts._container is clone and len(tray.parts._items)==2
    def rename_info():
        tray.entity_info.refresh();tray.entity_info._name_edit.setText("Renamed")
        tray.entity_info._on_name_edited()
    first = lambda:tray.parts._items[0]
    def keep_in_file():
        rows = tray.components._components_in_model()
        groups = next(gs for _n,_f,gs,_t in rows if clone in gs)
        dict((t,cb) for t,cb,*_ in tray.components._in_model_actions(groups))["Keep in File"]()
    run_refused(ws,[
        ("entity info name",rename_info),
        ("part rename",lambda:first().setText(0,"Renamed part")),
        ("part visibility",lambda:first().setCheckState(0,Qt.Unchecked)),
        ("all parts visible",tray.parts._on_all_visible),
        ("explode step",lambda:tray.parts._run_explode(.5)),
        ("reassemble",tray.parts._on_reassemble),
        ("material finish",lambda:tray.materials._set_finish("Steel","metal")),
        ("keep in file",keep_in_file),
        ("add scene",tray.scenes._on_add),
    ])
    assert message_text(panel.controls)==REFUSED
    assert group_state(holder)==state and not changed_meshes(ws.marks)
    assert not ws.scene.saved_views and not panel.app.scene.saved_views
    panel.session.reset()
    assert group_state(holder)==state


def test_direct_view_settings_during_the_simulation_stay_in_the_workspace(panel,qtapp):
    from core.layers import Layer
    source = seed_demo(panel,"Servo door")
    doc = panel.app.scene
    doc.layers.append(Layer("Newton test layer"))
    states = [group_state(g) for g in source]
    panel.start_or_pause();wait(qtapp,lambda:panel.session.ready)
    ws,win = panel.session.workspace,panel.app.window
    leaf = next(g for g in ws.scene.groups if g.name=="Door leaf")
    fill = doc.display_style.section_fill
    # These bypass the history in the host too; they act on the workspace's copies.
    win.layers_dock.panel.set_visible(["Newton test layer"],False)
    win.project_browser.outliner.set_section_fill(not fill)
    ws.scene.select([leaf]);win.bim_tray.bim._on_tag()
    assert not ws.scene.layer("Newton test layer").visible and leaf.ifc
    assert win._parked["scene"] is doc
    assert doc.layer("Newton test layer").visible and doc.display_style.section_fill==fill
    assert not doc.saved_views and [group_state(g) for g in source]==states
    assert all(getattr(g,"ifc",None) is None for g in source)


def test_explode_slider_preview_leaves_the_document_alone(panel,qtapp):
    holder,parts = assembly(panel)
    before = group_state(holder)
    panel.start_or_pause();wait(qtapp,lambda:panel.session.ready)
    ws,tray = panel.session.workspace,panel.app.window.tray
    clone = next(g for g in ws.scene.groups if g.name=="Assembly")
    panel.app.viewport.scene.select([clone]);tray.on_scene_changed()
    slider = tray.parts._explode_slider
    slider.sliderPressed.emit()
    try:
        slider.setValue(80)
        assert all(c.xform is not None for c in clone.children),"the preview moves the clone's parts"
        assert group_state(holder)==before
    finally:
        slider.sliderReleased.emit()
    assert group_state(holder)==before and all(c.xform is None for c in clone.children)


def test_place_a_copy_leaves_the_document_alone(panel,qtapp):
    holder,parts = assembly(panel)
    before = group_state(holder)
    panel.start_or_pause();wait(qtapp,lambda:panel.session.ready)
    ws,win,vp = panel.session.workspace,panel.app.window,panel.app.viewport
    clone = next(g for g in ws.scene.groups if g.name=="Assembly")
    components = win.tray.components
    groups = next(gs for _n,_f,gs,_t in components._components_in_model() if clone in gs)
    try:
        dict((t,cb) for t,cb,*_ in components._in_model_actions(groups))["Place a Copy"]()
        assert all(c.xform is not None for c in clone.children),"copy_group gave the clone's parts a matrix"
        assert group_state(holder)==before
    finally:
        vp.active_tool.on_cancel(vp)
        win._activate_tool("select")
    assert not ws.history.undo_stack


def test_edit_copy_during_the_simulation_leaves_the_document_alone(panel,qtapp):
    from PySide6.QtGui import QAction,QKeySequence
    holder,parts = assembly(panel)
    before = group_state(holder)
    panel.start_or_pause();wait(qtapp,lambda:panel.session.ready)
    ws,win,vp = panel.session.workspace,panel.app.window,panel.app.viewport
    clone = next(g for g in ws.scene.groups if g.name=="Assembly")
    vp.scene.select([clone])
    copy = next(a for a in win.findChildren(QAction) if a.shortcut()==QKeySequence(QKeySequence.Copy))
    copy.trigger()
    assert vp.clipboard and all(c.xform is not None for c in clone.children),"Copy reached copy_group on the clone"
    assert group_state(holder)==before
    panel.session.reset()
    assert group_state(holder)==before


def test_start_and_reset_keep_the_documents_nested_groups(panel,qtapp):
    holder,parts = assembly(panel)
    before = group_state(holder)
    panel.start_or_pause();wait(qtapp,lambda:panel.session.ready)
    clone = next(g for g in panel.session.workspace.scene.groups if g.name=="Assembly")
    assert not {id(c) for c in clone.children}&{id(p) for p in parts}
    assert [(c.uid,c.mesh,c.name) for c in clone.children]==[(p.uid,p.mesh,p.name) for p in parts]
    assert holder.children==parts and group_state(holder)==before
    panel.session.reset()
    doc = panel.app.scene
    assert holder in doc.groups and all(a is b for a,b in zip(holder.children,parts)) and group_state(holder)==before


def test_geometry_changed_during_simulation_is_reported_after_reset(panel,qtapp):
    from PySide6.QtGui import QVector3D
    seed_demo(panel,"Servo door")
    panel.start_or_pause();wait(qtapp,lambda:panel.session.ready)
    clone = panel.session.workspace.scene.groups[0]
    clone.mesh.move_vertex(clone.mesh.vertices[0],QVector3D(0,0,.1))
    panel.session.reset()
    assert message_text(panel.controls)=="The geometry changed during the simulation. Check the model before saving it."


def test_face_attribute_change_during_simulation_is_reported_after_reset(panel,qtapp):
    seed_demo(panel,"Servo door")
    panel.start_or_pause();wait(qtapp,lambda:panel.session.ready)
    panel.session.workspace.scene.groups[0].mesh.faces[0].attrs["color"] = (1.0,0.0,0.0,1.0)
    panel.session.reset()
    assert message_text(panel.controls)=="The geometry changed during the simulation. Check the model before saving it."


def test_changed_meshes_sees_reversed_loops_and_face_attributes():
    from core.group import Group
    from core.mesh import Mesh
    from newton.session import changed_meshes,mesh_marks
    def square(x,size=1.0,hole=None):
        loop = [QVector3D(x,0,0),QVector3D(x+size,0,0),QVector3D(x+size,size,0),QVector3D(x,size,0)]
        return loop,[hole] if hole else None
    meshes = [Mesh() for _ in range(3)]
    for m in meshes:
        m.add_face(*square(0,3,square(1)[0]))
        m.add_face(*square(5))
        m.faces[1].attrs.update(color=(.5,.5,.5,1.0),texture={"path":"a.png","uvw":[0.0]*8},tags={"x"})
    # marshal cannot write a function: the mark falls back to repr.
    meshes[2].faces[0].attrs["probe"] = lambda: None
    scene = SimpleNamespace(mesh=Mesh(),groups=[Group(m) for m in meshes])
    def edited(change):
        marks = mesh_marks(scene)
        assert not changed_meshes(marks)
        change()
        return changed_meshes(marks)
    a,b,c = meshes
    assert a.faces[0].hole_loops and edited(lambda:a.faces[0].loop.reverse())==[a]
    assert edited(lambda:b.faces[0].hole_loops[0].reverse())==[b]
    assert edited(lambda:c.faces[1].attrs.update(color=(1.0,0.0,0.0,1.0)))==[c]
    assert edited(lambda:a.faces[0].attrs.update(material="Oak"))==[a]
    assert edited(lambda:b.faces[1].attrs["texture"]["uvw"].__setitem__(0,1.0))==[b]
    assert edited(lambda:None)==[]


def test_render_flags_of_shared_meshes_survive_the_simulation(panel,qtapp):
    groups = seed_demo(panel,"Servo door")
    mesh = groups[0].mesh
    mesh._attrs_dirty = True
    panel.start_or_pause();wait(qtapp,lambda:panel.session.ready)
    assert panel.session.movers[groups[0].uid].mesh is mesh
    mesh._chunk_dirty = mesh._attrs_dirty = False  # What drawing the clone does.
    panel.session.reset()
    assert mesh._chunk_dirty and mesh._attrs_dirty


def test_ground_warning_lists_scraping_bodies_and_can_be_switched_off(panel):
    from core.scene import Scene
    from formats import igz
    from newton.model import prepare
    scene = Scene();igz.load_into(scene,Path(__file__).resolve().parents[1]/"models/z0-contact-test.igz")
    _,specs,movers = prepare(scene)
    panel.floor.setChecked(True)
    QSettings().setValue("newton/warn_ground_contact",True)
    panel.controls.banner.hide()
    panel.warn_ground_contact(specs,movers)
    assert "below Z = 0" in panel.controls.banner_text.text() and not panel.controls.banner.isHidden()
    QSettings().setValue("newton/warn_ground_contact",False)
    panel.controls.banner.hide()
    panel.warn_ground_contact(specs,movers)
    QSettings().remove("newton/warn_ground_contact")
    assert panel.controls.banner.isHidden()


def test_ground_warning_lists_the_bodies_in_a_table_that_goes_with_the_message(panel):
    from core.scene import Scene
    from formats import igz
    from newton.model import ground_scrapers,prepare
    scene = Scene();igz.load_into(scene,Path(__file__).resolve().parents[1]/"models/z0-contact-test.igz")
    _,specs,movers = prepare(scene)
    panel.floor.setChecked(True)
    QSettings().setValue("newton/warn_ground_contact",True)
    controls = panel.controls
    panel.warn_ground_contact(specs,movers)
    names = {movers[uid].name for uid in ground_scrapers(specs,True)}
    assert not controls.bodies.isHidden()
    shown = [n for n in controls.bodies.names() if not n.startswith("…")]
    assert set(shown)==names or len(names)>len(shown)
    assert not any(n in controls.banner_text.text() for n in names)
    controls.message("Original model restored.")
    assert controls.bodies.isHidden() and controls.bodies.names()==[]
    QSettings().remove("newton/warn_ground_contact")


def body_rows(controls):
    # The plugin module is loaded under another name than the tests import, so isinstance would not match.
    lines = controls.bodies.lines
    return [w for w in (lines.itemAt(i).widget() for i in range(lines.count())) if type(w).__name__=="Row"]


def test_ground_warning_depth_follows_the_model_units(panel,qtapp):
    from PySide6.QtWidgets import QLabel
    from formats import igz
    igz.load_into(panel.app.scene,Path(__file__).resolve().parents[1]/"models/z0-contact-test.igz")
    panel.app.scene.units = {"length":"mm","precision":0}
    panel.floor.setChecked(True)
    QSettings().setValue("newton/warn_ground_contact",True)
    panel.start_or_pause();wait(qtapp,lambda:panel.session.ready)
    texts = [l.text() for row in body_rows(panel.controls) for l in row.findChildren(QLabel)]
    QSettings().remove("newton/warn_ground_contact")
    roles = [t for t in texts if t.endswith(" below")]
    assert roles and all(t.endswith(" mm below") for t in roles),roles


def z0_simulation(panel,qtapp):
    from formats import igz
    igz.load_into(panel.app.scene,Path(__file__).resolve().parents[1]/"models/z0-contact-test.igz")
    panel.floor.setChecked(True)
    QSettings().setValue("newton/warn_ground_contact",True)
    panel.start_or_pause();wait(qtapp,lambda:panel.session.ready)
    assert not panel.controls.bodies.isHidden()


def test_reset_keeps_the_ground_warning_and_its_table_when_asked_to(panel,qtapp):
    controls = panel.controls
    try:
        z0_simulation(panel,qtapp)
        text,names = controls.banner_text.text(),controls.bodies.names()
        controls.keep.setChecked(True)
        panel.session.reset()
        assert controls.banner_text.text()==text and "reset" not in text
        assert not controls.banner.isHidden() and controls.bodies.names()==names
        document = {g.uid:g for g in panel.app.scene.groups}
        rows = [r for r in body_rows(controls) if r.group is not None]
        assert rows and all(r.group is document[r.group.uid] for r in rows)
        panel.app.scene.select([])
        rows[0].mousePressEvent(SimpleNamespace(button=lambda:Qt.LeftButton))
        assert document[rows[0].group.uid] in panel.app.scene.selection
    finally:
        QSettings().remove("newton/warn_ground_contact");QSettings().remove("newton/keep_warnings_on_reset")


def test_kept_rows_stay_simulation_clones_while_running_and_vanish_with_their_bodies(panel,qtapp):
    controls = panel.controls
    try:
        z0_simulation(panel,qtapp)
        clones = {id(g) for g in panel.session.workspace.scene.groups}
        assert all(id(r.group) in clones for r in body_rows(controls) if r.group is not None)
        controls.keep.setChecked(True)
        panel.session.toggle();panel.session.toggle()
        assert controls.kept and not controls.bodies.isHidden()
        gone = controls.kept[2][0][0]
        controls.restore_kept(SimpleNamespace(groups=[]))
        assert controls.bodies.isHidden() and controls.banner_text.text()==controls.kept[0]
        assert gone is not None
    finally:
        QSettings().remove("newton/warn_ground_contact");QSettings().remove("newton/keep_warnings_on_reset")


def test_reset_replaces_the_warning_with_the_notice_unless_kept(panel,qtapp):
    try:
        z0_simulation(panel,qtapp)
        assert not panel.controls.keep.isChecked()
        panel.session.reset()
        assert panel.controls.hint.text()=="The simulation was reset and the original model is restored."
        assert panel.controls.bodies.isHidden() and panel.controls.banner.isHidden()
    finally:
        QSettings().remove("newton/warn_ground_contact")


def test_start_clears_every_message_and_checks_again(panel,qtapp):
    controls = panel.controls
    try:
        controls.keep.setChecked(True)
        controls.message("Old problem.","error")
        seed_demo(panel,"Servo door")
        panel.start_or_pause();wait(qtapp,lambda:panel.session.ready)
        assert controls.kept is None and controls.hint.text()=="Drag passive bodies with the mouse. Move actuators with the controls."
        panel.session.reset()
        assert controls.hint.text()=="The simulation was reset and the original model is restored."
        panel.start_or_pause();wait(qtapp,lambda:panel.session.ready)
        panel.session.reset()
        QSettings().setValue("newton/warn_ground_contact",True)
        panel.start_or_pause();wait(qtapp,lambda:panel.session.ready)
        assert controls.kept is None
    finally:
        QSettings().remove("newton/warn_ground_contact");QSettings().remove("newton/keep_warnings_on_reset")


def test_keep_warnings_setting_persists_and_defaults_off(panel):
    from newton.controls import keep_on_reset
    assert not panel.controls.keep.isChecked()
    try:
        panel.controls.keep.setChecked(True)
        assert keep_on_reset()
        panel.controls.keep.setChecked(False)
        assert not keep_on_reset()
    finally:
        QSettings().remove("newton/keep_warnings_on_reset")


def test_keep_options_live_in_the_options_menu(panel):
    menu = panel.controls.options_button.menu()
    assert [a.text() for a in menu.actions()]==["Keep warnings and errors on reset","Keep the pose on reset"]
    assert all(a.isCheckable() for a in menu.actions())


def test_body_table_in_the_control_panel_is_capped_with_a_count_row(panel):
    from newton.controls import MAX_BODY_ROWS
    bodies = [(None,f"Body {i}","") for i in range(MAX_BODY_ROWS+3)]
    panel.controls.message("Some text.","warning",bodies)
    assert len(panel.controls.bodies.names())==MAX_BODY_ROWS+1
    assert panel.controls.bodies.names()[-1]=="… and 3 more"
    panel.controls.message("Some text.","warning")
    assert panel.controls.bodies.isHidden()


def test_axis_object_follows_hiding_and_renaming_of_its_body(panel):
    from core.history import HideCommand,RenameGroupCommand
    from newton.axis_objects import markers,owner_id
    group = select_demo_axis(panel)
    scene,history = panel.app.scene,panel.app.viewport.history
    [marker] = [m for m in markers(scene) if owner_id(m)==group.uid]
    steps = len(history.undo_stack)
    history.execute(HideCommand([group]))
    assert marker.hidden and len(history.undo_stack)==steps+1
    history.undo()
    assert not marker.hidden and not group.hidden
    history.redo()
    assert marker.hidden
    history.execute(HideCommand([group],False))
    assert not marker.hidden
    old = marker.name
    history.execute(RenameGroupCommand(group,"Renamed"))
    assert marker.name.endswith("· Renamed") and marker.name!=old
    history.undo()
    assert marker.name==old
    history.redo()
    assert marker.name.endswith("· Renamed")


def _contrast(a,b):
    def luminance(c):
        v = [x/255 for x in (c.red(),c.green(),c.blue())]
        v = [x/12.92 if x <= 0.03928 else ((x+0.055)/1.055)**2.4 for x in v]
        return 0.2126*v[0]+0.7152*v[1]+0.0722*v[2]
    hi,lo = sorted((luminance(a),luminance(b)),reverse=True)
    return (hi+0.05)/(lo+0.05)


@pytest.mark.parametrize("mode",["light","dark"])
def test_settings_descriptions_are_readable(panel,mode):
    from PySide6.QtWidgets import QApplication,QLabel
    from PySide6.QtGui import QPalette
    from views import theme
    from newton.preferences import NewtonPreferences
    app = QApplication.instance();old = app.palette()
    app.setPalette(theme.dark_palette() if mode == "dark" else theme.light_palette())
    try:
        page = NewtonPreferences(panel)
        descriptions = [l for l in page.tabs.widget(4).findChildren(QLabel)
                        if l.text().startswith("Creates the runtime")]
        assert descriptions
        for label in descriptions:
            palette = label.palette()
            assert _contrast(palette.color(QPalette.WindowText),palette.color(QPalette.Window)) >= 4.5
        page.deleteLater()
    finally:
        app.setPalette(old)


def test_runtime_tab_links_to_the_manual_guide(panel):
    from PySide6.QtWidgets import QLabel
    from newton import runtime_setup
    from newton.preferences import NewtonPreferences
    from newton.runtime_ui import MANUAL_GUIDE_URL
    assert MANUAL_GUIDE_URL == "https://github.com/d1rty-pixel/ingetrazo-newton/blob/main/docs/runtime-setup.md#method-c-manual"
    page = NewtonPreferences(panel)
    links = [l for l in page.tabs.widget(4).findChildren(QLabel) if MANUAL_GUIDE_URL in l.text()]
    assert links and all(l.openExternalLinks() and "docs/runtime-setup.md." not in l.text() for l in links)
    headings = [l.text() for l in page.tabs.widget(4).findChildren(QLabel)]
    assert "Manual installation" in headings and headings.index("Manual installation")>headings.index("Set up automatically")
    page.deleteLater()


def test_disabled_build_points_to_the_manual_guide(qtapp,monkeypatch):
    from newton import runtime_setup
    from newton.runtime_ui import RuntimeSetupBox,MANUAL_GUIDE_URL
    from PySide6.QtWidgets import QLabel,QLineEdit
    monkeypatch.setattr(runtime_setup,"RUNTIME_SETUP_ENABLED",False)
    box = RuntimeSetupBox(QLineEdit())
    texts = [l.text() for l in box.findChildren(QLabel)]
    assert any(MANUAL_GUIDE_URL in t and "disabled" in t for t in texts)
    assert not any("docs/runtime-setup.md" in t.replace(MANUAL_GUIDE_URL,"") for t in texts)


def test_axis_plate_values_are_lighter_than_the_name(panel):
    from PySide6.QtGui import QImage,QPainter
    from newton.axis_guides import caption_font,value_font
    select_demo_axis(panel)
    vp = panel.app.viewport
    name = caption_font(vp);value = value_font(name,vp)
    assert name.bold() and not value.bold()
    assert vp.font().pointSizeF()<=value.pointSizeF()<=name.pointSizeF()
    image = QImage(1200,900,QImage.Format_ARGB32);image.fill(Qt.white)
    painter = QPainter(image);panel.draw_joints(vp,painter);painter.end()
    from PySide6.QtGui import QFontMetrics
    need = QFontMetrics(name).height()+3*QFontMetrics(value).height()+10
    assert panel.axis_label_hits[0][0].height()==need


def _runtime_box(qtapp,monkeypatch,tmp_path,marker):
    from newton import runtime_setup
    from newton.runtime_ui import RuntimeSetupBox
    from PySide6.QtWidgets import QLineEdit
    folder = tmp_path/"newton-runtime";folder.mkdir()
    if marker:(folder/runtime_setup.MARKER).write_text("")
    monkeypatch.setattr(runtime_setup,"runtime_dir",lambda data_dir=None:folder)
    return RuntimeSetupBox(QLineEdit())


def test_remove_runtime_is_enabled_only_for_a_runtime_newton_created(qtapp,monkeypatch,tmp_path):
    (tmp_path/"a").mkdir();(tmp_path/"b").mkdir()
    assert not _runtime_box(qtapp,monkeypatch,tmp_path/"a",False).remove.isEnabled()
    assert _runtime_box(qtapp,monkeypatch,tmp_path/"b",True).remove.isEnabled()


def test_check_runtime_stays_available_without_automatic_setup(qtapp,monkeypatch,tmp_path):
    from newton import runtime_setup
    monkeypatch.setattr(runtime_setup,"RUNTIME_SETUP_ENABLED",False)
    box = _runtime_box(qtapp,monkeypatch,tmp_path,False)
    assert box.verify.isEnabled() and not hasattr(box,"remove")
    box.busy(True);assert not box.verify.isEnabled()
    box.busy(False);assert box.verify.isEnabled()


def test_check_runtime_sits_with_the_python_field_and_the_log_below_it(panel):
    from PySide6.QtWidgets import QPushButton
    from newton.preferences import NewtonPreferences
    page = NewtonPreferences(panel)
    runtime = page.tabs.widget(4)
    check = [b for b in runtime.findChildren(QPushButton) if b.text() == "Check runtime"][0]
    assert check.parentWidget() is page.python.parentWidget()
    page.deleteLater()


def test_hiding_the_controls_leaves_a_running_simulation_alone_and_reopens(panel,qtapp):
    select_demo_axis(panel)
    dock = panel.controls.dock
    panel.start_or_pause();wait(qtapp,lambda:panel.session.ready)
    assert not dock.isHidden() and panel.session.workspace
    dock.hide()
    assert panel.session.workspace and dock.isHidden()
    panel.show_controls()
    assert not dock.isHidden()


def test_shutdown_does_not_reset_the_session_again(panel,qtapp,monkeypatch):
    select_demo_axis(panel)
    panel.start_or_pause();wait(qtapp,lambda:panel.session.ready)
    calls = []
    monkeypatch.setattr(panel.session,"reset",lambda:calls.append(1))
    panel.shutdown()
    assert not calls


def test_axis_sidebar_rows_explain_themselves_on_label_and_input(panel):
    select_demo_axis(panel)
    joint,body,collisions = panel.joint_form,panel.body_form,panel.collision_form
    generic = panel.editor.body.layout()
    rows = [(generic,panel.mode),(generic,panel.reference_buttons[0]),(joint,panel.name_edit),(joint,panel.drive),
            (joint,panel.ranges["lower"]),(joint,panel.ranges["upper"]),(joint,panel.ranges["target"]),
            (joint,panel.max_speed),(joint,panel.acceleration),(joint,panel.deceleration_row),(joint,panel.force),
            (collisions,panel.shape),(body,panel.mass),(body,panel.ranges["friction"]),(body,panel.ranges["bounce"])]
    for form,field in rows:
        assert field.toolTip(),field
        assert form.labelForField(field).toolTip(),field
    assert panel.lower.toolTip() and panel.target.toolTip() and panel.limited.toolTip()
    assert panel.joint_box.toolTip()==""
    for key,_,widget,_,_ in panel.environment.rows:
        assert widget.toolTip(),key
    for form in [i.layout() for i in map(panel.environment.layout().itemAt,range(3)) if i.layout()]:
        for r in range(form.rowCount()):
            label = form.itemAt(r,form.ItemRole.LabelRole)
            if label:assert label.widget().toolTip()


UNIT_CASES = [("m",1.0,3," m"),("mm",1000.0,1," mm"),("ft",1/.3048,3,"'")]


def length_fields(panel):
    from newton.worker import joint_settings  # noqa: F401
    return dict(lower=panel.lower,upper=panel.upper,target=panel.target,max_speed=panel.max_speed,
                acceleration=panel.acceleration,deceleration=panel.deceleration)


@pytest.mark.parametrize("unit,factor,decimals,suffix",UNIT_CASES)
def test_slide_axis_fields_follow_the_document_unit_and_store_metres(panel,unit,factor,decimals,suffix):
    from newton.worker import joint_settings
    set_units(panel,unit)
    group = select_demo_axis(panel,"Linear carriage")
    joint = joint_settings(group.ext[KEY]["joint"])
    fields = length_fields(panel)
    rates = dict(max_speed="/s",acceleration="/s²",deceleration="/s²")
    for key,field in fields.items():
        assert field.suffix()==suffix+rates.get(key,"") and field.decimals()==decimals
        assert field.value()==pytest.approx(joint[key]*factor,abs=10**-decimals)
    span = panel.ranges["upper"].b
    assert span==pytest.approx(factor,abs=10**-decimals) or span==pytest.approx(joint["upper"]*factor,abs=10**-decimals)
    # The typed number is rounded to the box's precision, then converted back to metres.
    panel.upper.setValue(round(.3*factor,decimals))
    assert group.ext[KEY]["joint"]["upper"]==pytest.approx(round(.3*factor,decimals)/factor,abs=1e-12)
    panel.max_speed.setValue(round(.2*factor,decimals))
    assert group.ext[KEY]["joint"]["max_speed"]==pytest.approx(round(.2*factor,decimals)/factor,abs=1e-12)
    # Opening the same value again does not move the stored one.
    stored = group.ext[KEY]["joint"]["upper"]
    panel.refresh()
    assert group.ext[KEY]["joint"]["upper"]==stored


def test_rotation_axis_stays_in_degrees_in_every_unit(panel):
    set_units(panel,"mm")
    group = select_demo_axis(panel)
    assert panel.upper.suffix()==" °" and panel.max_speed.suffix()==" °/s" and panel.acceleration.suffix()==" °/s²"
    assert panel.upper.value()==pytest.approx(math.degrees(group.ext[KEY]["joint"]["upper"]))


def test_sidebar_follows_a_unit_change_while_the_axis_stays_selected(panel):
    from newton.worker import joint_settings
    group = select_demo_axis(panel,"Linear carriage")
    upper = joint_settings(group.ext[KEY]["joint"])["upper"]
    assert panel.upper.suffix()==" m" and panel.upper.value()==pytest.approx(upper,abs=1e-3)
    set_units(panel,"mm")
    assert panel.upper.suffix()==" mm" and panel.upper.value()==pytest.approx(upper*1000,abs=.1)
    set_units(panel,"ft")
    assert panel.upper.suffix()=="'" and panel.upper.value()==pytest.approx(upper/.3048,abs=1e-3)
    assert group.ext[KEY]["joint"]["upper"]==upper


@pytest.mark.parametrize("unit,factor,decimals,suffix",UNIT_CASES)
def test_control_panel_row_of_a_slide_axis_uses_the_document_unit(panel,monkeypatch,unit,factor,decimals,suffix):
    from newton.worker import joint_settings
    set_units(panel,unit)
    group = select_demo_axis(panel,"Linear carriage")
    joint = next(j for j in joint_rows(panel.app.scene) if j["body"]==group.name)
    panel.show_controls()
    value = panel.controls.findChild(QDoubleSpinBox)
    assert value.suffix()==suffix
    assert value.decimals()==decimals
    assert value.maximum()==pytest.approx(joint["upper"]*factor,abs=10**-decimals)
    sent = {}
    monkeypatch.setattr(panel.session,"set_target",lambda uid,target:sent.update({uid:target}))
    value.setValue(round(.2*factor,decimals))
    assert sent[joint["uid"]]==pytest.approx(round(.2*factor,decimals)/factor,abs=1e-12)
    label = panel.controls.rows[joint["uid"]][0]
    panel.controls.telemetry({joint["uid"]:dict(position=.25,target=.2,command=.2,load=0)})
    assert label.text()==f"{.25*factor:.{decimals}f} {suffix.strip()}"


def test_control_panel_rebuilds_when_the_unit_changes(panel):
    group = select_demo_axis(panel,"Linear carriage")
    panel.show_controls()
    assert panel.controls.findChild(QDoubleSpinBox).suffix()==" m"
    set_units(panel,"mm")
    assert panel.controls.findChild(QDoubleSpinBox).suffix()==" mm"


@pytest.mark.parametrize("unit,factor,decimals,suffix",UNIT_CASES)
def test_connection_point_softening_velocity_and_rope_radius_use_the_document_unit(panel,unit,factor,decimals,suffix):
    from newton.model import box,AddDemo
    from newton.connections import apply_connection
    from newton.flexible import make
    set_units(panel,unit)
    vp = panel.app.viewport
    a,b = box("Link",(.5,0,2),(1,.1,.1)),box("Anchor",(0,0,2),(.1,.1,.1),mode="static")
    rope = make("Rope",[[i*.1,3,2] for i in range(12)])
    vp.history.execute(AddDemo([a,b,rope]))
    apply_connection(panel,a,dict(target=b.uid,point=[.1,0,2],type="ball"))
    vp.scene.select([a]);vp.notify_scene_changed();panel.refresh()
    point = panel.connection_editor.point
    assert point[0].suffix()==suffix and point[0].decimals()==decimals
    assert point[0].value()==pytest.approx(.1*factor,abs=10**-decimals)
    point[2].setValue(round(.25*factor,decimals))
    assert a.ext[KEY]["point_attachment"]["point"][2]==pytest.approx(round(.25*factor,decimals)/factor,abs=1e-12)
    assert a.ext[KEY]["point_attachment"]["point"][0]==.1
    environment = panel.environment
    assert environment.softening.suffix()==suffix and environment.velocity[0].suffix()==suffix+"/s"
    # The default softening reads as .01 m in every unit and is not stored.
    assert environment.softening.value()==pytest.approx(.01*factor,abs=10**-decimals)
    environment.softening.setValue(round(.05*factor,decimals))
    environment.velocity[1].setValue(round(.5*factor,decimals))
    override = a.ext[KEY]["simulation_override"]
    assert override["softening"]==pytest.approx(round(.05*factor,decimals)/factor,abs=1e-12)
    assert override["initial_velocity"][1]==pytest.approx(round(.5*factor,decimals)/factor,abs=1e-12)
    environment.reset(next(r for r in environment.rows if r[0]=="softening"))
    assert "softening" not in (a.ext[KEY].get("simulation_override") or {})
    vp.scene.select([rope]);vp.notify_scene_changed();panel.refresh()
    radius = panel.flexible_editor.radius
    assert radius.suffix()==suffix and radius.value()==pytest.approx(.015*factor,abs=10**-decimals)
    radius.setValue(round(.02*factor,decimals))
    assert rope.ext[KEY]["flexible"]["radius"]==pytest.approx(round(.02*factor,decimals)/factor,abs=1e-12)


def test_physical_constants_stay_in_si_in_every_unit(panel):
    set_units(panel,"mm")
    select_demo_axis(panel,"Linear carriage")
    assert panel.environment.attraction.suffix()==" m³/s²"
    assert panel.environment.gravity[0].suffix()==" m/s²" and panel.force.suffix()==" N"


def test_profile_editor_shows_slide_values_in_the_document_unit_and_follows_changes(panel):
    from newton import profiles
    group = select_demo_axis(panel,"Linear carriage")
    panel.show_profiles()
    parameters = panel.profile_manager.editor.parameters
    value = next(v for v in profiles.builtins() if v["id"]=="builtin_slide_position")
    parameters.load(value)
    assert parameters.motion["upper"].suffix()==" m" and parameters.overrides.softening.suffix()==" m"
    assert parameters.motion["upper"].value()==pytest.approx(value["joint"]["upper"],abs=1e-3)
    set_units(panel,"mm")
    assert parameters.motion["upper"].suffix()==" mm" and parameters.motion["max_speed"].suffix()==" mm/s"
    assert parameters.motion["upper"].value()==pytest.approx(value["joint"]["upper"]*1000,abs=.1)
    assert parameters.overrides.velocity[0].suffix()==" mm/s" and parameters.factor("max_speed")==1000
    assert parameters.motion["force"].suffix()==" N"


def test_axis_plate_labels_of_a_slide_axis_use_the_document_unit(panel):
    from newton.axis_guides import guide_geometry
    group = select_demo_axis(panel,"Linear carriage")
    j = next(r for r in joint_rows(panel.app.scene) if r["body"]==group.name)
    texts = lambda:[t for _,t,_ in guide_geometry(panel,panel.app.viewport,j,True)[1]]
    assert all(t.endswith(" m") for t in texts()) and texts()
    set_units(panel,"mm")
    assert all(t.endswith(" mm") for t in texts())


def folded(fold):
    return fold.body.isHidden()


def pick(panel,group):
    panel.app.scene.select([group]);panel.app.viewport.notify_scene_changed();panel.refresh()


def test_material_section_is_titled_material(panel):
    assert panel.flexible_section.header.text()=="Material"


def test_sidebar_sections_without_content_fold_and_with_content_open(panel):
    from newton.model import box,AddDemo,Configure
    from newton.connections import apply_connection
    from newton.flexible import make
    left,right = seed_coupled_robot(panel)[-2:]
    vp = panel.app.viewport
    plain = box("Plain",(9,9,2),(.1,.1,.1),mode="static")
    anchor = box("Anchor",(8,9,2),(.1,.1,.1),mode="static")
    rope = make("Rope",[[i*.1,3,2] for i in range(12)])
    vp.history.execute(AddDemo([plain,anchor,rope]))
    pick(panel,plain)
    assert all(folded(f) for f in (panel.coupling_section,panel.connection_section,panel.flexible_section,panel.environment_section))
    pick(panel,rope)
    assert not folded(panel.flexible_section)
    pick(panel,right)
    assert not folded(panel.coupling_section)
    pick(panel,left)
    assert not folded(panel.coupling_section)
    # Content that appears opens the section; undo folds it again.
    pick(panel,plain)
    vp.history.execute(Configure([plain],dict(simulation_override=dict(gravity=[0,0,-1])),partial=True));panel.refresh()
    assert not folded(panel.environment_section)
    vp.history.undo();vp.notify_scene_changed();panel.refresh()
    assert folded(panel.environment_section)
    apply_connection(panel,plain,dict(target=anchor.uid,point=[0,0,2],type="hinge",axis=[0,0,1]));panel.refresh()
    assert not folded(panel.connection_section)
    vp.history.undo();vp.notify_scene_changed();panel.refresh()
    assert folded(panel.connection_section)


def test_manual_fold_holds_until_the_selection_changes_and_is_not_stored(panel):
    QSettings().remove("newton/open_overrides")  # Written by older builds; the test state outlives runs.
    from newton.model import box,AddDemo
    a,b = box("A",(9,9,2),(.1,.1,.1),mode="static"),box("B",(8,9,2),(.1,.1,.1),mode="static")
    panel.app.viewport.history.execute(AddDemo([a,b]))
    pick(panel,a)
    section = panel.environment_section
    section.set_open(True)
    panel.refresh();panel.refresh()
    assert not folded(section)
    assert QSettings().value("newton/open_overrides") is None
    pick(panel,b)
    assert folded(section)


def test_sidebar_sections_follow_the_agreed_order(panel):
    select_demo_axis(panel)
    titles = [f.header.text() for f in panel.sections]
    assert titles==["Generic","Profile","Material","Body","Collisions","Motion","Mechanical connection","Axis coupling","Simulation overrides","Model"]
    layout = panel.sections[0].parentWidget().layout()
    assert [layout.itemAt(i).widget() for i in range(len(titles))]==list(panel.sections)


def test_collision_controls_live_in_collisions_not_in_body(panel):
    for widget in (panel.shape,panel.show_collider,panel.collision_pairs):
        assert panel.collisions_section.isAncestorOf(widget) and not panel.body_section.isAncestorOf(widget)
    for widget in (panel.mass,panel.friction,panel.bounce):
        assert panel.body_section.isAncestorOf(widget) and not panel.collisions_section.isAncestorOf(widget)


@pytest.fixture
def custom_profile_editor(panel):
    from PySide6.QtCore import QSettings
    from newton import profiles
    st = QSettings();old = st.value(profiles.STORE);st.remove(profiles.STORE)
    group = select_demo_axis(panel)
    full = dict(gravity=[0,0,-9.81],linear_damping=0.,angular_damping=0.,floor=True,attraction=0.,softening=.01,initial_velocity=[0,0,0])
    legacy = profiles.save_custom(dict(profiles.from_group(group,"Legacy"),id="legacy",body=dict(profiles.from_group(group,"x")["body"],simulation_override=dict(full,gravity=[0,0,-1]))))
    plain = profiles.save_custom(dict(profiles.from_group(group,"Plain"),id="plain"))
    panel.show_profiles()
    yield panel.profile_manager.editor.parameters,legacy,plain,group
    if old is None:st.remove(profiles.STORE)
    else:st.setValue(profiles.STORE,old)


def show_profile(panel,identifier):
    editor = panel.profile_manager.editor
    editor.list.setCurrentRow(next(i for i,v in enumerate(editor.values) if v["id"]==identifier))
    return editor.parameters


def test_profile_editor_pages_follow_the_sidebar_order(custom_profile_editor):
    p = custom_profile_editor[0]
    assert [p.tabs.tabText(i) for i in range(p.tabs.count())]==["Body","Collisions","Motion","Simulation overrides"]
    collisions = p.tabs.widget(1);body = p.tabs.widget(0)
    assert collisions.isAncestorOf(p.shape) and not body.isAncestorOf(p.shape)
    assert body.isAncestorOf(p.mass) and body.isAncestorOf(p.mode)


def test_profile_overrides_grey_default_store_only_differences_and_reset(custom_profile_editor,panel):
    from newton import profiles
    p,legacy,plain,_ = custom_profile_editor
    o = p.overrides
    show_profile(panel,"plain")
    assert plain["body"]["simulation_override"] is None
    assert all(not b.isEnabled() for *_,b,_ in o.rows) and not hasattr(p,"own")
    o.gravity[2].setValue(-2)
    assert p.profile["body"]["simulation_override"]=={"gravity":[0,0,-2.0]}
    row = next(r for r in o.rows if r[0]=="gravity" and r[1]==2)
    assert row[3].isEnabled()
    row[3].click()
    assert p.profile["body"]["simulation_override"] is None


def test_profile_with_stored_override_loads_and_applies_the_same(custom_profile_editor,panel):
    from newton import profiles
    p,legacy,plain,group = custom_profile_editor
    show_profile(panel,"legacy")
    assert p.overrides.gravity[2].value()==-1
    assert p.profile["body"]["simulation_override"]==legacy["body"]["simulation_override"]
    panel.app.scene.select([group]);panel.app.viewport.notify_scene_changed()
    panel.apply_profile(legacy)
    assert group.ext[KEY]["simulation_override"]==legacy["body"]["simulation_override"]


def test_axis_object_follows_hiding_and_renaming_while_another_group_is_open(panel):
    from core.history import HideCommand,RenameGroupCommand
    from core.group import Group
    from core.mesh import Mesh
    from newton.axis_objects import markers,owner_id
    group = select_demo_axis(panel)
    scene,history = panel.app.scene,panel.app.viewport.history
    [marker] = [m for m in markers(scene) if owner_id(m)==group.uid]
    other = Group(Mesh(),"Other")
    scene.groups.append(other)
    scene.begin_group_edit(other)
    assert scene.edit_group is other
    steps = len(history.undo_stack)
    history.execute(HideCommand([group]))
    assert marker.hidden and len(history.undo_stack)==steps+1
    history.undo()
    assert not marker.hidden
    history.redo()
    assert marker.hidden
    history.execute(RenameGroupCommand(group,"Renamed"))
    assert marker.name.endswith("· Renamed")
    history.undo()
    assert not marker.name.endswith("· Renamed")
    scene.end_group_edit()


def test_grouping_an_axis_object_with_other_objects_keeps_one_valid_object(panel):
    from core.history import MakeNestedGroupCommand
    from newton.axis_objects import markers,owner_id
    group = select_demo_axis(panel)
    scene,history = panel.app.scene,panel.app.viewport.history
    [marker] = [m for m in markers(scene) if owner_id(m)==group.uid]
    other = next(g for g in scene.groups if g is not group and not owner_id(g))
    history.execute(MakeNestedGroupCommand([],[],[marker,other]))
    def everywhere():
        found,todo = [],list(scene.groups)
        while todo:
            g = todo.pop()
            todo += list(getattr(g,"children",None) or [])
            if owner_id(g)==group.uid:
                found.append(g)
        return found
    assert everywhere()==[marker] and marker in scene.groups,"the object stays and is not duplicated"
    assert group.ext[KEY]["joint"] is not None
    history.undo()
    assert everywhere()==[marker] and marker in scene.groups
    history.redo()
    assert everywhere()==[marker] and marker in scene.groups


def test_grouping_a_connection_object_with_other_objects_keeps_one_valid_object(panel):
    from core.history import MakeNestedGroupCommand
    from newton.model import box,AddDemo
    from newton.connections import apply_connection
    from newton.axis_objects import CONNECTION,markers,owner_id,placement
    a,b = box("Link",(.5,0,2),(1,.1,.1)),box("Anchor",(0,0,2),(.1,.1,.1),mode="static")
    scene,history = panel.app.scene,panel.app.viewport.history
    history.execute(AddDemo([a,b]));panel.refresh()
    apply_connection(panel,a,dict(target=b.uid,point=[0,0,2],type="ball"))
    [marker] = markers(scene,CONNECTION)
    before = placement(marker)[0]
    steps = len(history.undo_stack)
    history.execute(MakeNestedGroupCommand([],[],[marker,b]))
    def ok():
        assert markers(scene,CONNECTION)==[marker] and marker in scene.groups
        assert not any(marker in (getattr(g,"children",None) or []) for g in scene.groups)
        assert a.ext[KEY]["point_attachment"] is not None
    ok()
    assert len(history.undo_stack)==steps+1 and placement(marker)[0]==pytest.approx(before,abs=1e-5)
    history.undo();ok()
    history.redo();ok()


def test_control_telemetry_restyles_only_when_the_limit_state_changes(panel,monkeypatch):
    group = select_demo_axis(panel,"Linear carriage")
    joint = next(j for j in joint_rows(panel.app.scene) if j["body"]==group.name)
    panel.show_controls()
    label = panel.controls.rows[joint["uid"]][0]
    calls = []
    original = label.setStyleSheet
    monkeypatch.setattr(label,"setStyleSheet",lambda text:(calls.append(text),original(text)))
    state = dict(position=.25,target=.2,command=.2,load=0)
    for _ in range(3):
        panel.controls.telemetry({joint["uid"]:state})
    assert len(calls)<=1
    normal = (label.text(),label.toolTip(),label.styleSheet())
    calls.clear()
    panel.controls.telemetry({joint["uid"]:dict(state,at_limit=True)})
    assert calls==["font-family: monospace; color: #e79b38"]
    assert label.text().endswith(" !") and label.toolTip().endswith("At limit") and "#e79b38" in label.styleSheet()
    panel.controls.telemetry({joint["uid"]:dict(state,at_limit=True)})
    assert len(calls)==1
    panel.controls.telemetry({joint["uid"]:state})
    assert (label.text(),label.toolTip(),label.styleSheet())==normal
    assert len(calls)==2


def test_coupling_picker_offers_motor_axes_but_not_passive_ones(panel):
    groups = seed_coupled_robot(panel)
    turret,upper,forearm = groups[1:4]
    turret.ext[KEY]["joint"]["drive"] = "velocity"
    upper.ext[KEY]["joint"]["drive"] = "free"
    panel.app.scene.select([forearm])
    panel.app.viewport.notify_scene_changed()
    offered = {uid for uid,_,_ in panel.coupling_editor.candidates()}
    assert turret.uid in offered and upper.uid not in offered


def test_the_sidebar_tab_shows_the_newton_drawing_and_follows_the_palette(panel,qtapp):
    from PySide6.QtWidgets import QTabBar
    from shiboken6 import getCppPointer
    win = panel.app.window
    qtapp.processEvents()
    # Without an icon of its own the host would put the title's initial on the tab.
    assert not panel.dock.windowIcon().isNull() and not panel.dock.property("icon_letter")
    address = getCppPointer(panel.dock)[0]
    def tab_icons():
        return [bar.tabIcon(i).cacheKey() for bar in win.findChildren(QTabBar) if bar.parent() is win
                for i in range(bar.count()) if int(bar.tabData(i) or 0)==address]
    panel.refresh_icons()
    assert tab_icons()==[panel.dock.windowIcon().cacheKey()]


def test_the_sidebar_tab_is_framed_while_the_host_opens_it_for_a_while(panel,qtapp,monkeypatch):
    from PySide6.QtGui import QIcon,QPixmap
    from views import main_window
    win = panel.app.window
    if not hasattr(win,"show_tray_temporarily"):pytest.skip("host before 0.6.4 has no temporary trays")
    marker = QIcon(QPixmap(4,4))
    monkeypatch.setattr(main_window,"_temporary_tab_icon",lambda icon:marker)
    panel.dock.hide();qtapp.processEvents()
    win.show_tray_temporarily(panel.dock);qtapp.processEvents()
    assert panel.dock.windowIcon().cacheKey()==marker.cacheKey()
    win.end_temporary_tray(panel.dock);qtapp.processEvents()
    assert panel.dock.windowIcon().cacheKey()!=marker.cacheKey()
    panel.dock.show();qtapp.processEvents()


def test_the_sidebar_tab_follows_the_palette_in_the_floating_panels_window(panel,qtapp):
    win = panel.app.window
    if not hasattr(win,"set_panels_floating"):pytest.skip("host before 0.6.4 has no floating panels window")
    win.set_panels_floating(True);qtapp.processEvents()
    try:
        assert panel.dock.parentWidget() is not win
        before = panel.dock.windowIcon().cacheKey()
        panel.refresh_icons()
        assert panel.dock.windowIcon().cacheKey()!=before
    finally:
        win.set_panels_floating(False);qtapp.processEvents()


def test_icons_take_the_host_icon_line_colour(panel):
    from views import theme
    from newton import icons
    if not hasattr(theme,"save_icon_ink"):pytest.skip("host before 0.6.4 has no icon line colour")
    old = theme.saved_icon_ink()
    try:
        theme.save_icon_ink("red")
        assert icons.colours()[0]==theme.icon_ink().name()=="#e01b24"
    finally:
        theme.save_icon_ink(old)


def test_the_sidebar_tab_stays_as_it_was_on_a_host_without_tab_icons(qtapp):
    from PySide6.QtWidgets import QDockWidget,QMainWindow,QWidget
    from newton.icons import dock_icon
    win = QMainWindow()  # 0.6.1: no set_dock_icon, tabs named in text
    dock = QDockWidget("Newton",win);dock.setWidget(QWidget())
    win.addDockWidget(Qt.RightDockWidgetArea,dock)
    dock_icon(dock,"newton")
    assert dock.windowIcon().isNull()
    win.deleteLater()
