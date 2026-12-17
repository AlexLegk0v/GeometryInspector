from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction
from .inspector_dock import GeometryInspectorDock


class GeomediaInspectorPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.dock = None
        self.action = None

    def initGui(self):
        icon = QIcon(":/images/themes/default/mActionIdentify.svg")
        self.action = QAction(icon, "Инспектор геометрии (GeoMedia)", self.iface.mainWindow())
        self.action.setCheckable(True)
        self.action.triggered.connect(self.toggle_dock)

        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToVectorMenu("&Инспектор геометрии", self.action)

        self.dock = GeometryInspectorDock(self.iface)
        self.dock.visibilityChanged.connect(self._on_dock_visibility_changed)
        self.iface.addDockWidget(Qt.RightDockWidgetArea, self.dock)
        self.dock.hide()

    def _on_dock_visibility_changed(self, visible):
        self.action.setChecked(visible)
        self.dock.set_active_state(visible)

    def toggle_dock(self, checked):
        if checked:
            self.dock.show()
            self.dock.raise_()
        else:
            self.dock.hide()

    def unload(self):
        if self.dock:
            self.dock.cleanup()
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
        if self.action:
            self.iface.removePluginVectorMenu("&Инспектор геометрии", self.action)
            self.iface.removeToolBarIcon(self.action)
