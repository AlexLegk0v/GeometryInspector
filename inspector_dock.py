from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor, QFont
from qgis.PyQt.QtWidgets import (
    QDockWidget, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QTreeWidget, QTreeWidgetItem, QTableWidget, QTableWidgetItem,
    QSplitter, QHeaderView, QPushButton, QTextEdit, QTabWidget
)
from qgis.core import (
    QgsWkbTypes, QgsVectorLayer, QgsGeometry, QgsPointXY,
    QgsCoordinateTransform, QgsProject, QgsVertexId
)
from qgis.gui import QgsRubberBand


class GeometryInspectorDock(QDockWidget):
    def __init__(self, iface):
        super().__init__("Инспектор геометрии", iface.mainWindow())
        self.iface = iface
        self.canvas = iface.mapCanvas()
        self.current_layer = None
        self.current_geom = None
        self.parts_vertices = {}

        self.vertex_marker = QgsRubberBand(self.canvas, QgsWkbTypes.PointGeometry)
        self.vertex_marker.setColor(QColor(255, 0, 0, 220))
        self.vertex_marker.setIcon(QgsRubberBand.ICON_CIRCLE)
        self.vertex_marker.setIconSize(12)

        self.part_highlight = QgsRubberBand(self.canvas, QgsWkbTypes.LineGeometry)
        self.part_highlight.setColor(QColor(0, 170, 255, 200))
        self.part_highlight.setWidth(3)

        self._build_ui()
        self._connect_signals()

    def _build_ui(self):
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(6, 6, 6, 6)

        top_bar = QHBoxLayout()
        self.lbl_header = QLabel("Выберите векторный объект на карте")
        self.lbl_header.setStyleSheet("font-weight: bold;")
        self.btn_zoom = QPushButton("Приблизить")
        self.btn_zoom.setEnabled(False)
        self.btn_zoom.clicked.connect(self.zoom_to_feature)
        top_bar.addWidget(self.lbl_header, 1)
        top_bar.addWidget(self.btn_zoom)
        layout.addLayout(top_bar)

        tabs = QTabWidget()

        tab_inspector = QWidget()
        insp_layout = QVBoxLayout(tab_inspector)
        insp_layout.setContentsMargins(2, 2, 2, 2)

        splitter = QSplitter(Qt.Vertical)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Компонент геометрии", "Значение / Детали"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tree.itemSelectionChanged.connect(self._on_tree_selection)
        splitter.addWidget(self.tree)

        self.table = QTableWidget()
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(["#", "X", "Y", "Z", "M"])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.itemSelectionChanged.connect(self._on_vertex_selected)
        splitter.addWidget(self.table)

        splitter.setSizes([180, 260])
        insp_layout.addWidget(splitter)
        tabs.addTab(tab_inspector, "Структура и вершины")

        self.txt_wkt = QTextEdit()
        self.txt_wkt.setReadOnly(True)
        self.txt_wkt.setFont(QFont("Monospace", 9))
        tabs.addTab(self.txt_wkt, "WKT")

        layout.addWidget(tabs)
        self.setWidget(container)

    def _connect_signals(self):
        self.iface.currentLayerChanged.connect(self._on_layer_changed)
        self._on_layer_changed(self.iface.activeLayer())

    def _on_layer_changed(self, layer):
        if self.current_layer:
            try:
                self.current_layer.selectionChanged.disconnect(self.refresh_from_selection)
            except Exception:
                pass

        if isinstance(layer, QgsVectorLayer):
            self.current_layer = layer
            self.current_layer.selectionChanged.connect(self.refresh_from_selection)
        else:
            self.current_layer = None

        self.refresh_from_selection()

    def refresh_from_selection(self):
        self.clear_highlights()
        self.tree.clear()
        self.table.setRowCount(0)
        self.txt_wkt.clear()
        self.parts_vertices.clear()
        self.current_geom = None
        self.btn_zoom.setEnabled(False)

        if not self.current_layer:
            self.lbl_header.setText("Нет активного векторного слоя")
            return

        selected = self.current_layer.selectedFeatures()
        if not selected:
            self.lbl_header.setText(f"Слой «{self.current_layer.name()}»: объекты не выбраны")
            return

        feat = selected[0]
        count_sel = len(selected)
        suffix = f" (показан 1-й из {count_sel})" if count_sel > 1 else ""
        self.lbl_header.setText(f"Слой: {self.current_layer.name()} | FID: {feat.id()}{suffix}")

        if not feat.hasGeometry() or feat.geometry().isEmpty():
            QTreeWidgetItem(self.tree, ["Геометрия", "Пустая (NULL / Empty)"])
            return

        geom = feat.geometry()
        self.current_geom = geom
        self.btn_zoom.setEnabled(True)
        self.txt_wkt.setPlainText(geom.asWkt(6))

        self._populate_geometry_tree(geom)

    def _populate_geometry_tree(self, geom: QgsGeometry):
        wkb_type = geom.wkbType()
        abs_geom = geom.constGet()

        root = QTreeWidgetItem(self.tree, ["Общая информация", QgsWkbTypes.displayString(wkb_type)])
        QTreeWidgetItem(root, ["СК слоя (CRS)", self.current_layer.crs().authid()])
        QTreeWidgetItem(root, ["Размерность", f"Z: {'Да' if QgsWkbTypes.hasZ(wkb_type) else 'Нет'}, M: {'Да' if QgsWkbTypes.hasM(wkb_type) else 'Нет'}"])
        QTreeWidgetItem(root, ["Валидность", "Валидна" if geom.isGeosValid() else "Невалидна (ошибка топологии)"])

        geom_type = geom.type()
        if geom_type == QgsWkbTypes.PolygonGeometry:
            QTreeWidgetItem(root, ["Площадь (в ед. слоя)", f"{geom.area():.4f}"])
            QTreeWidgetItem(root, ["Периметр (в ед. слоя)", f"{geom.length():.4f}"])
        elif geom_type == QgsWkbTypes.LineGeometry:
            QTreeWidgetItem(root, ["Длина (в ед. слоя)", f"{geom.length():.4f}"])

        bbox = geom.boundingBox()
        QTreeWidgetItem(root, ["BBox", f"X:[{bbox.xMinimum():.3f}; {bbox.xMaximum():.3f}] Y:[{bbox.yMinimum():.3f}; {bbox.yMaximum():.3f}]"])

        struct_root = QTreeWidgetItem(self.tree, ["Структура компонентов", f"Частей: {abs_geom.partCount()}"])
        all_vertices = []

        for p_idx in range(abs_geom.partCount()):
            part_key = f"part_{p_idx}"
            part_verts = []
            ring_count = abs_geom.ringCount(p_idx)
            part_item = QTreeWidgetItem(struct_root, [f"Часть #{p_idx + 1}", f"Колец/сегментов: {ring_count}"])
            part_item.setData(0, Qt.UserRole, part_key)

            for r_idx in range(ring_count):
                ring_key = f"part_{p_idx}_ring_{r_idx}"
                ring_verts = []
                v_count = abs_geom.vertexCount(p_idx, r_idx)

                if geom_type == QgsWkbTypes.PolygonGeometry:
                    ring_label = "Внешний контур" if r_idx == 0 else f"Внутренний вырез (дырка) #{r_idx}"
                else:
                    ring_label = f"Сегмент #{r_idx + 1}"

                ring_item = QTreeWidgetItem(part_item, [ring_label, f"Вершин: {v_count}"])
                ring_item.setData(0, Qt.UserRole, ring_key)

                for v_idx in range(v_count):
                    pt = abs_geom.vertexAt(QgsVertexId(p_idx, r_idx, v_idx))
                    ring_verts.append(pt)
                    part_verts.append(pt)
                    all_vertices.append(pt)

                self.parts_vertices[ring_key] = ring_verts

            self.parts_vertices[part_key] = part_verts

        self.parts_vertices["all"] = all_vertices
        struct_root.setData(0, Qt.UserRole, "all")

        self.tree.expandAll()
        struct_root.setSelected(True)

    def _on_tree_selection(self):
        items = self.tree.selectedItems()
        if not items:
            return
        key = items[0].data(0, Qt.UserRole) or "all"
        verts = self.parts_vertices.get(key, [])
        self._fill_vertices_table(verts)

        self.part_highlight.reset(QgsWkbTypes.LineGeometry)
        if len(verts) > 1 and self.current_layer:
            tr = QgsCoordinateTransform(
                self.current_layer.crs(),
                self.canvas.mapSettings().destinationCrs(),
                QgsProject.instance()
            )
            pts = [tr.transform(QgsPointXY(pt.x(), pt.y())) for pt in verts]
            self.part_highlight.setToGeometry(QgsGeometry.fromPolylineXY(pts), None)

    def _fill_vertices_table(self, vertices):
        self.vertex_marker.reset(QgsWkbTypes.PointGeometry)
        self.table.setRowCount(len(vertices))

        has_z = QgsWkbTypes.hasZ(self.current_geom.wkbType()) if self.current_geom else False
        has_m = QgsWkbTypes.hasM(self.current_geom.wkbType()) if self.current_geom else False

        for row, pt in enumerate(vertices):
            self.table.setItem(row, 0, QTableWidgetItem(str(row + 1)))
            self.table.setItem(row, 1, QTableWidgetItem(f"{pt.x():.6f}"))
            self.table.setItem(row, 2, QTableWidgetItem(f"{pt.y():.6f}"))
            self.table.setItem(row, 3, QTableWidgetItem(f"{pt.z():.4f}" if has_z else "—"))
            self.table.setItem(row, 4, QTableWidgetItem(f"{pt.m():.4f}" if has_m else "—"))

    def _on_vertex_selected(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows or not self.current_layer:
            return
        row = rows[0].row()
        x = float(self.table.item(row, 1).text())
        y = float(self.table.item(row, 2).text())

        tr = QgsCoordinateTransform(
            self.current_layer.crs(),
            self.canvas.mapSettings().destinationCrs(),
            QgsProject.instance()
        )
        map_pt = tr.transform(QgsPointXY(x, y))

        self.vertex_marker.reset(QgsWkbTypes.PointGeometry)
        self.vertex_marker.addPoint(map_pt)

    def zoom_to_feature(self):
        if self.current_geom and self.current_layer:
            self.canvas.zoomToFeatureIds(self.current_layer, [self.current_layer.selectedFeatureIds()[0]])

    def clear_highlights(self):
        self.vertex_marker.reset(QgsWkbTypes.PointGeometry)
        self.part_highlight.reset(QgsWkbTypes.LineGeometry)

    def cleanup(self):
        self.clear_highlights()
        if self.current_layer:
            try:
                self.current_layer.selectionChanged.disconnect(self.refresh_from_selection)
            except Exception:
                pass
        try:
            self.iface.currentLayerChanged.disconnect(self._on_layer_changed)
        except Exception:
            pass
