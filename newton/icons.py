"""Newton's icon library: one SVG file per drawing in ``icons/``, looked up by file name.

A drawing has two groups, like IngeTrazo's tool icons: ``ink`` (the shape, drawn in the host's icon
line colour, or the palette's text colour on hosts without one) and ``accent`` (the defining detail, drawn in the host accent colour). A file without
these groups, such as a status mark, keeps its own fixed colours. One concept has one drawing, so
the toolbar, the dropdowns and the forms cannot drift apart."""
import weakref
import xml.etree.ElementTree as ET
from functools import cache
from pathlib import Path
import shiboken6
from PySide6.QtCore import QEvent,QObject
from PySide6.QtGui import QIcon,QPixmap,QPalette
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).with_name("icons")
NS = "http://www.w3.org/2000/svg"
# The header every file starts with; previews in a browser or editor use its fallback colours.
HEADER = ('<svg xmlns="'+NS+'" width="24" height="24" viewBox="0 0 24 24" fill="none" '
          'stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">')
ET.register_namespace("",NS)


def names():
    return sorted(path.stem for path in ROOT.glob("*.svg"))


@cache
def drawing(name):
    """(ink, accent) markup of a two-colour drawing, or None for a file with fixed colours."""
    root = ET.parse(ROOT/(name+".svg")).getroot()
    groups = {group.get("id"):"".join(ET.tostring(child,encoding="unicode").strip() for child in group)
              for group in root.findall("{"+NS+"}g")}
    if "ink" not in groups and "accent" not in groups:
        return None
    return groups.get("ink",""),groups.get("accent","")


def svg(name,ink,accent,size=24):
    """The drawing as a standalone SVG document of ``size`` pixels in the given colours."""
    parts = drawing(name)
    if parts is None:
        text = (ROOT/(name+".svg")).read_text(encoding="utf-8")
        return text.replace('width="24" height="24"','width="'+str(size)+'" height="'+str(size)+'"',1)
    shape,detail = parts
    # Scaled slightly inside the frame so the icons sit lighter next to IngeTrazo's own.
    return ('<svg xmlns="'+NS+'" width="'+str(size)+'" height="'+str(size)+'" viewBox="0 0 24 24">'
            '<g fill="none" stroke="'+ink+'" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" '
            'transform="translate(12 12) scale(0.86) translate(-12 -12)">'
            +shape+'<g stroke="'+accent+'">'+detail+'</g></g></svg>')


def colours():
    """(ink, accent, disabled grey): the host's icon line colour and accent, the palette's grey."""
    from views import theme
    app = QApplication.instance()
    palette = app.palette() if app else None
    if app is not None and hasattr(theme,"icon_ink"):
        # 0.6.2 draws its own icons in this softer grey, 0.6.4 lets the user choose it.
        ink = theme.icon_ink().name()
    else:
        ink = palette.windowText().color().name() if palette else "#30343a"
    grey = palette.color(QPalette.Disabled,QPalette.WindowText).name() if palette else "#9a9da3"
    return ink,theme.accent_color().name(),grey


def _pixmap(text,size):
    pix = QPixmap()
    pix.loadFromData(text.encode(),"SVG")
    pix.setDevicePixelRatio(pix.width()/size)
    return pix


def pixmap(name,size=20):
    """The drawing at ``size`` logical pixels, sharp on high-density screens."""
    ink,accent,_ = colours()
    return _pixmap(svg(name,ink,accent,size*2),size)


def icon(name):
    """An icon with a grey pixmap that Qt uses whenever the action or button is disabled."""
    ink,accent,grey = colours()
    result = QIcon()
    result.addPixmap(_pixmap(svg(name,ink,accent,48),24),QIcon.Normal)
    if drawing(name) is not None:
        result.addPixmap(_pixmap(svg(name,grey,grey,48),24),QIcon.Disabled)
    return result


_attached = weakref.WeakKeyDictionary()


def attach(widget,name,size=20):
    """Show the drawing on a button or label and repaint it with ``repaint()`` after a palette change."""
    _attached[widget] = (name,size)
    if hasattr(widget,"setIcon"):widget.setIcon(icon(name))
    else:widget.setPixmap(pixmap(name,size))
    return widget


def dock_icon(dock,name):
    """Give a side tray tab the drawing on hosts whose tabs show only an icon (0.6.2 and later).

    0.6.1 names its tabs in text and has no ``set_dock_icon``; there the tab stays as it was. Qt
    copies a dock's icon into its tab only when the tab forms, so a tab that already exists (a
    palette change) gets the new icon directly; the tab's data holds the dock's address."""
    window = dock.parentWidget()
    # 0.6.4 can put the trays into a floating panels window, a child of the main window.
    while window is not None and not hasattr(window,"set_dock_icon"):
        window = window.parentWidget()
    if window is None:
        return
    # The host frames the icon of a tray it opened for a while (0.6.4), but redraws only its own.
    window.set_dock_icon(dock,icon(name))
    if dock not in _temporary_watch:
        _temporary_watch[dock] = TemporaryWatch(dock,name)
    drawn = dock.windowIcon()
    from PySide6.QtWidgets import QTabBar
    address = shiboken6.getCppPointer(dock)[0]
    for bar in window.findChildren(QTabBar):
        for i in range(bar.count()):
            try:
                if int(bar.tabData(i) or 0)==address:bar.setTabIcon(i,drawn)
            except (TypeError,ValueError):
                pass


class TemporaryWatch(QObject):
    """Draws the tab icon again when the host opens or closes the tray for a while."""

    def __init__(self,dock,name):
        super().__init__(dock)
        self.name = name
        dock.installEventFilter(self)

    def eventFilter(self,obj,event):
        if (event.type()==QEvent.DynamicPropertyChange
                and bytes(event.propertyName())==b"ingetrazo_temporary"):
            dock_icon(obj,self.name)
        return False


_temporary_watch = weakref.WeakKeyDictionary()


def repaint():
    # A Python wrapper can outlive its deleted widget, so the weak registry keeps the entry.
    for widget,(name,size) in list(_attached.items()):
        if shiboken6.isValid(widget):attach(widget,name,size)
        else:del _attached[widget]
