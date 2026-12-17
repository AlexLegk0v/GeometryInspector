import csv
import json
import math
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFont, QKeySequence, QCursor, QIcon
from qgis.PyQt.QtWidgets import (
    QDockWidget, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QTreeWidget, QTreeWidgetItem, QHeaderView, QPushButton,
    QTextEdit, QTabWidget, QApplication, QMenu, QComboBox,
    QSpinBox, QShortcut, QFileDialog, QAbstractItemView
)
from qgis.core import (
    QgsWkbTypes, QgsVectorLayer, QgsGeometry, QgsPoint, QgsPointXY,
    QgsCoordinateTransform, QgsProject, QgsVertexId, QgsGeometryUtils,
    QgsCircularString, QgsCompoundCurve, QgsCurvePolygon, QgsLineString
)
from qgis.gui import QgsRubberBand, QgsMapToolIdentify


class IdentifyAnyVectorMapTool(QgsMapToolIdentify):
    featurePicked = pyqtSignal(object, object)

    def __init__(self, canvas):
        super().__init__(canvas)
        self.setCursor(Qt.CrossCursor)

    def canvasReleaseEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        results = self.identify(event.x(), event.y(), self.TopDownStopAtFirst, self.VectorLayer)
        if results:
            res = results[0]
            self.featurePicked.emit(res.mLayer, res.mFeature)


class GeometryInspectorDock(QDockWidget):
    def __init__(self, iface):
        super().__init__("Инспектор геометрии", iface.mainWindow())
        self.iface = iface
        self.canvas = iface.mapCanvas()
        self.is_inspector_active = False

        self.inspect_mode = "selection"
        self.picked_layer = None
        self.picked_feature = None

        self.current_layer = None
        self.selected_features = []
        self.current_index = 0
        self.current_feature = None
        self.current_geom = None
        self.all_vertices = []
        self.export_rows = []

        self.identify_tool = IdentifyAnyVectorMapTool(self.canvas)
        self.identify_tool.featurePicked.connect(self._on_feature_picked)
        self.prev_map_tool = None

        self.vertex_marker = QgsRubberBand(self.canvas, QgsWkbTypes.PointGeometry)
        self.vertex_marker.setColor(QColor(255, 0, 0, 230))
        self.vertex_marker.setIcon(QgsRubberBand.ICON_CIRCLE)
        self.vertex_marker.setIconSize(12)

        self.part_highlight = QgsRubberBand(self.canvas, QgsWkbTypes.LineGeometry)
        self.part_highlight.setColor(QColor(0, 170, 255, 200))
        self.part_highlight.setWidth(3)

        self.segment_highlight = QgsRubberBand(self.canvas, QgsWkbTypes.LineGeometry)
        self.segment_highlight.setColor(QColor(255, 110, 0, 240))
        self.segment_highlight.setWidth(4)

        self._build_ui()
        self._setup_shortcuts()

    def _build_ui(self):
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(6, 6, 6, 6)

        top_bar = QHBoxLayout()
        self.lbl_header = QLabel("Выберите векторный объект на карте")
        self.lbl_header.setStyleSheet("font-weight: bold;")

        self.btn_pick_tool = QPushButton(QIcon(":/images/themes/default/mActionIdentify.svg"), "")
        self.btn_pick_tool.setCheckable(True)
        self.btn_pick_tool.setFixedWidth(30)
        self.btn_pick_tool.setToolTip("Указать объект на карте без изменения выделения (Alt+I)")
        self.btn_pick_tool.toggled.connect(self._toggle_pick_tool)

        self.btn_prev = QPushButton("◀")
        self.btn_prev.setFixedWidth(28)
        self.btn_prev.setEnabled(False)
        self.btn_prev.setToolTip("Предыдущий выделенный объект (Alt+Left)")
        self.btn_prev.clicked.connect(self.prev_feature)

        self.btn_next = QPushButton("▶")
        self.btn_next.setFixedWidth(28)
        self.btn_next.setEnabled(False)
        self.btn_next.setToolTip("Следующий выделенный объект (Alt+Right)")
        self.btn_next.clicked.connect(self.next_feature)

        self.btn_zoom = QPushButton("Приблизить")
        self.btn_zoom.setEnabled(False)
        self.btn_zoom.setToolTip("Приблизить к текущему объекту (Ctrl+Z)")
        self.btn_zoom.clicked.connect(self.zoom_to_feature)

        top_bar.addWidget(self.lbl_header, 1)
        top_bar.addWidget(self.btn_pick_tool)
        top_bar.addWidget(self.btn_prev)
        top_bar.addWidget(self.btn_next)
        top_bar.addWidget(self.btn_zoom)
        layout.addLayout(top_bar)

        settings_bar = QHBoxLayout()
        settings_bar.addWidget(QLabel("СК:"))
        self.cmb_crs = QComboBox()
        self.cmb_crs.addItem("СК слоя", "layer")
        self.cmb_crs.addItem("СК проекта (рабочего набора)", "project")
        self.cmb_crs.setToolTip("Система координат для отображения, копирования и экспорта")
        self.cmb_crs.currentIndexChanged.connect(self._render_current_feature)
        settings_bar.addWidget(self.cmb_crs, 1)

        settings_bar.addWidget(QLabel("Точность:"))
        self.spin_precision = QSpinBox()
        self.spin_precision.setRange(0, 12)
        self.spin_precision.setValue(6)
        self.spin_precision.setToolTip("Количество знаков после запятой для координат")
        self.spin_precision.valueChanged.connect(self._render_current_feature)
        settings_bar.addWidget(self.spin_precision)
        layout.addLayout(settings_bar)

        tabs = QTabWidget()

        tab_tree = QWidget()
        tree_layout = QVBoxLayout(tab_tree)
        tree_layout.setContentsMargins(2, 2, 2, 2)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(8)
        self.tree.setHeaderLabels([
            "Элемент / Вершина", "X / Значение", "Y", "Z", "M", "Длина сегм.", "Дир. угол", "Угол пов."
        ])
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.tree.header().setSectionResizeMode(1, QHeaderView.Interactive)
        self.tree.header().setSectionResizeMode(2, QHeaderView.Interactive)
        self.tree.header().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.tree.header().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.tree.header().setSectionResizeMode(5, QHeaderView.ResizeToContents)
        self.tree.header().setSectionResizeMode(6, QHeaderView.ResizeToContents)
        self.tree.header().setSectionResizeMode(7, QHeaderView.ResizeToContents)
        self.tree.itemSelectionChanged.connect(self._on_tree_selection)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._on_context_menu)
        tree_layout.addWidget(self.tree)

        self.lbl_selection_stats = QLabel("Выделено элементов: 0 | Сумма длин сегментов: 0")
        self.lbl_selection_stats.setStyleSheet("color: #333; padding: 2px 4px; background: #f2f4f7; border-radius: 3px;")
        tree_layout.addWidget(self.lbl_selection_stats)

        copy_bar = QHBoxLayout()
        self.btn_copy_selected = QPushButton("Копировать выделенное (Ctrl+C)")
        self.btn_copy_selected.setEnabled(False)
        self.btn_copy_selected.clicked.connect(self.copy_selected_item)

        self.btn_copy_all = QPushButton("Копировать все (Ctrl+Shift+C)")
        self.btn_copy_all.setEnabled(False)
        self.btn_copy_all.clicked.connect(self.copy_all_coordinates)

        copy_bar.addWidget(self.btn_copy_selected)
        copy_bar.addWidget(self.btn_copy_all)
        tree_layout.addLayout(copy_bar)

        export_bar = QHBoxLayout()
        self.btn_export_csv = QPushButton("Экспорт в CSV...")
        self.btn_export_csv.setEnabled(False)
        self.btn_export_csv.setToolTip("Сохранить вершины, длины, углы и дуги в CSV")
        self.btn_export_csv.clicked.connect(self.export_to_csv)

        self.btn_export_geojson = QPushButton("Экспорт в GeoJSON...")
        self.btn_export_geojson.setEnabled(False)
        self.btn_export_geojson.setToolTip("Сохранить геометрию и параметры в GeoJSON")
        self.btn_export_geojson.clicked.connect(self.export_to_geojson)

        export_bar.addWidget(self.btn_export_csv)
        export_bar.addWidget(self.btn_export_geojson)
        tree_layout.addLayout(export_bar)

        tabs.addTab(tab_tree, "Структура и координаты")

        tab_wkt = QWidget()
        wkt_layout = QVBoxLayout(tab_wkt)
        wkt_layout.setContentsMargins(2, 2, 2, 2)

        self.txt_wkt = QTextEdit()
        self.txt_wkt.setReadOnly(True)
        self.txt_wkt.setFont(QFont("Monospace", 9))
        wkt_layout.addWidget(self.txt_wkt)

        self.btn_copy_wkt = QPushButton("Копировать WKT")
        self.btn_copy_wkt.setEnabled(False)
        self.btn_copy_wkt.clicked.connect(self.copy_wkt)
        wkt_layout.addWidget(self.btn_copy_wkt)

        tabs.addTab(tab_wkt, "WKT")

        layout.addWidget(tabs)
        self.setWidget(container)

    def _setup_shortcuts(self):
        self.sc_copy_sel = QShortcut(QKeySequence("Ctrl+C"), self.tree)
        self.sc_copy_sel.setContext(Qt.WidgetWithChildrenShortcut)
        self.sc_copy_sel.activated.connect(self.copy_selected_item)

        self.sc_copy_all = QShortcut(QKeySequence("Ctrl+Shift+C"), self)
        self.sc_copy_all.setContext(Qt.WidgetWithChildrenShortcut)
        self.sc_copy_all.activated.connect(self.copy_all_coordinates)

        self.sc_zoom = QShortcut(QKeySequence("Ctrl+Z"), self)
        self.sc_zoom.setContext(Qt.WidgetWithChildrenShortcut)
        self.sc_zoom.activated.connect(self.zoom_to_feature)

        self.sc_refresh = QShortcut(QKeySequence("F5"), self)
        self.sc_refresh.setContext(Qt.WidgetWithChildrenShortcut)
        self.sc_refresh.activated.connect(self.refresh_from_selection)

        self.sc_prev = QShortcut(QKeySequence("Alt+Left"), self)
        self.sc_prev.setContext(Qt.WidgetWithChildrenShortcut)
        self.sc_prev.activated.connect(self.prev_feature)

        self.sc_next = QShortcut(QKeySequence("Alt+Right"), self)
        self.sc_next.setContext(Qt.WidgetWithChildrenShortcut)
        self.sc_next.activated.connect(self.next_feature)

        self.sc_pick = QShortcut(QKeySequence("Alt+I"), self)
        self.sc_pick.setContext(Qt.WidgetWithChildrenShortcut)
        self.sc_pick.activated.connect(self.btn_pick_tool.toggle)

    def _toggle_pick_tool(self, checked: bool):
        if checked:
            if not self.is_inspector_active:
                self.btn_pick_tool.blockSignals(True)
                self.btn_pick_tool.setChecked(False)
                self.btn_pick_tool.blockSignals(False)
                return
            self.prev_map_tool = self.canvas.mapTool()
            self.canvas.setMapTool(self.identify_tool)
        else:
            if self.canvas.mapTool() == self.identify_tool:
                if self.prev_map_tool and self.prev_map_tool != self.identify_tool:
                    self.canvas.setMapTool(self.prev_map_tool)
                else:
                    self.iface.actionPan().trigger()

    def _on_map_tool_changed(self, new_tool, old_tool):
        if new_tool != self.identify_tool and self.btn_pick_tool.isChecked():
            self.btn_pick_tool.blockSignals(True)
            self.btn_pick_tool.setChecked(False)
            self.btn_pick_tool.blockSignals(False)

    def _on_feature_picked(self, layer, feature):
        if not self.is_inspector_active or not isinstance(layer, QgsVectorLayer):
            return
        self.inspect_mode = "picked"
        self.picked_layer = layer
        self.picked_feature = feature
        self.selected_features = [feature]
        self.current_index = 0
        self._render_current_feature()

    def set_active_state(self, active: bool):
        if self.is_inspector_active == active:
            return
        self.is_inspector_active = active

        if active:
            self._connect_signals()
            self._on_layer_changed(self.iface.activeLayer())
        else:
            if self.btn_pick_tool.isChecked():
                self.btn_pick_tool.setChecked(False)
            self._disconnect_signals()
            self.inspect_mode = "selection"
            self.picked_layer = None
            self.picked_feature = None
            self._clear_ui("Инспектор закрыт")

    def _connect_signals(self):
        try:
            self.iface.currentLayerChanged.connect(self._on_layer_changed)
        except Exception:
            pass
        try:
            self.canvas.destinationCrsChanged.connect(self._on_project_crs_changed)
        except Exception:
            pass
        try:
            self.canvas.mapToolSet.connect(self._on_map_tool_changed)
        except Exception:
            pass

    def _disconnect_signals(self):
        if self.current_layer:
            try:
                self.current_layer.selectionChanged.disconnect(self.refresh_from_selection)
            except Exception:
                pass
            self.current_layer = None

        try:
            self.iface.currentLayerChanged.disconnect(self._on_layer_changed)
        except Exception:
            pass
        try:
            self.canvas.destinationCrsChanged.disconnect(self._on_project_crs_changed)
        except Exception:
            pass
        try:
            self.canvas.mapToolSet.disconnect(self._on_map_tool_changed)
        except Exception:
            pass

    def _on_project_crs_changed(self):
        if not self.is_inspector_active:
            return
        if self.cmb_crs.currentData() == "project":
            self._render_current_feature()

    def _on_layer_changed(self, layer):
        if not self.is_inspector_active:
            return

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

    def _get_active_context_layer(self):
        if self.inspect_mode == "picked" and self.picked_layer:
            return self.picked_layer
        return self.current_layer

    def _get_target_crs(self):
        ctx_layer = self._get_active_context_layer()
        if not ctx_layer:
            return QgsProject.instance().crs()
        if self.cmb_crs.currentData() == "project":
            return self.canvas.mapSettings().destinationCrs()
        return ctx_layer.crs()

    def _get_display_geometry(self, geom: QgsGeometry) -> QgsGeometry:
        display_geom = QgsGeometry(geom)
        ctx_layer = self._get_active_context_layer()
        if ctx_layer and self.cmb_crs.currentData() == "project":
            src_crs = ctx_layer.crs()
            dst_crs = self.canvas.mapSettings().destinationCrs()
            if src_crs != dst_crs:
                tr = QgsCoordinateTransform(src_crs, dst_crs, QgsProject.instance())
                display_geom.transform(tr)
        return display_geom

    def _to_map_geometry(self, geom: QgsGeometry) -> QgsGeometry:
        map_geom = QgsGeometry(geom)
        target_crs = self._get_target_crs()
        map_crs = self.canvas.mapSettings().destinationCrs()
        if target_crs != map_crs:
            tr = QgsCoordinateTransform(target_crs, map_crs, QgsProject.instance())
            map_geom.transform(tr)
        return map_geom

    def _to_map_point(self, pt: QgsPoint) -> QgsPointXY:
        target_crs = self._get_target_crs()
        map_crs = self.canvas.mapSettings().destinationCrs()
        pxy = QgsPointXY(pt.x(), pt.y())
        if target_crs != map_crs:
            tr = QgsCoordinateTransform(target_crs, map_crs, QgsProject.instance())
            return tr.transform(pxy)
        return pxy

    def _calc_segment_metrics(self, p1: QgsPoint, p2: QgsPoint):
        dx = p2.x() - p1.x()
        dy = p2.y() - p1.y()
        dist = math.hypot(dx, dy)
        if dist == 0:
            return 0.0, None
        angle = math.degrees(math.atan2(dx, dy))
        if angle < 0:
            angle += 360.0
        return dist, angle

    def _calc_turn_angle(self, p_prev: QgsPoint, p_curr: QgsPoint, p_next: QgsPoint):
        v1x, v1y = p_curr.x() - p_prev.x(), p_curr.y() - p_prev.y()
        v2x, v2y = p_next.x() - p_curr.x(), p_next.y() - p_curr.y()
        len1 = math.hypot(v1x, v1y)
        len2 = math.hypot(v2x, v2y)
        if len1 == 0 or len2 == 0:
            return None

        dot = (v1x * v2x + v1y * v2y) / (len1 * len2)
        dot = max(-1.0, min(1.0, dot))
        deflection = math.degrees(math.acos(dot))
        return 180.0 - deflection

    def _format_dms(self, angle_deg: float) -> str:
        deg = int(angle_deg)
        rem_min = (angle_deg - deg) * 60.0
        minutes = int(rem_min)
        seconds = (rem_min - minutes) * 60.0
        if round(seconds, 1) >= 60.0:
            seconds = 0.0
            minutes += 1
        if minutes >= 60:
            minutes = 0
            deg = (deg + 1) % 360
        return f"{deg}°{minutes:02d}'{seconds:04.1f}\""

    def refresh_from_selection(self):
        if not self.is_inspector_active:
            self.clear_highlights()
            return

        self.inspect_mode = "selection"
        self.picked_layer = None
        self.picked_feature = None
        self.selected_features = []
        self.current_index = 0

        if not self.current_layer:
            self._clear_ui("Нет активного векторного слоя")
            return

        selected = self.current_layer.selectedFeatures()
        if not selected:
            self._clear_ui(f"Слой «{self.current_layer.name()}»: объекты не выбраны")
            return

        self.selected_features = sorted(selected, key=lambda f: f.id())
        self.current_index = 0
        self._render_current_feature()

    def prev_feature(self):
        if not self.is_inspector_active:
            return
        if len(self.selected_features) > 1:
            self.current_index = (self.current_index - 1) % len(self.selected_features)
            self._render_current_feature()

    def next_feature(self):
        if not self.is_inspector_active:
            return
        if len(self.selected_features) > 1:
            self.current_index = (self.current_index + 1) % len(self.selected_features)
            self._render_current_feature()

    def _clear_ui(self, message: str):
        self.clear_highlights()
        self.tree.clear()
        self.txt_wkt.clear()
        self.all_vertices.clear()
        self.export_rows.clear()
        self.current_feature = None
        self.current_geom = None
        self.lbl_header.setText(message)
        self.lbl_selection_stats.setText("Выделено элементов: 0 | Сумма длин сегментов: 0")
        self.btn_prev.setEnabled(False)
        self.btn_next.setEnabled(False)
        self.btn_zoom.setEnabled(False)
        self.btn_copy_selected.setEnabled(False)
        self.btn_copy_all.setEnabled(False)
        self.btn_copy_wkt.setEnabled(False)
        self.btn_export_csv.setEnabled(False)
        self.btn_export_geojson.setEnabled(False)

    def _render_current_feature(self):
        ctx_layer = self._get_active_context_layer()
        if not self.is_inspector_active or not ctx_layer or not self.selected_features:
            return

        self.clear_highlights()
        self.tree.clear()
        self.txt_wkt.clear()
        self.all_vertices.clear()
        self.export_rows.clear()

        prec = self.spin_precision.value()
        self.lbl_selection_stats.setText(f"Выделено элементов: 0 | Сумма длин сегментов: {0:.{prec}f}")

        total = len(self.selected_features)
        self.btn_prev.setEnabled(total > 1)
        self.btn_next.setEnabled(total > 1)

        feat = self.selected_features[self.current_index]
        self.current_feature = feat

        if self.inspect_mode == "picked":
            self.lbl_header.setText(f"[Указан] {ctx_layer.name()} | FID: {feat.id()}")
        else:
            nav_info = f" [{self.current_index + 1} из {total}]" if total > 1 else ""
            self.lbl_header.setText(f"{ctx_layer.name()} | FID: {feat.id()}{nav_info}")

        if not feat.hasGeometry() or feat.geometry().isEmpty():
            self.current_geom = None
            self.btn_zoom.setEnabled(False)
            self.btn_copy_selected.setEnabled(False)
            self.btn_copy_all.setEnabled(False)
            self.btn_copy_wkt.setEnabled(False)
            self.btn_export_csv.setEnabled(total > 1)
            self.btn_export_geojson.setEnabled(total > 1)
            QTreeWidgetItem(self.tree, ["Геометрия", "Пустая (NULL / Empty)"])
            return

        raw_geom = feat.geometry()
        display_geom = self._get_display_geometry(raw_geom)
        self.current_geom = display_geom

        self.btn_zoom.setEnabled(True)
        self.btn_copy_all.setEnabled(True)
        self.btn_copy_wkt.setEnabled(True)
        self.btn_export_csv.setEnabled(True)
        self.btn_export_geojson.setEnabled(True)
        self.txt_wkt.setPlainText(display_geom.asWkt(prec))

        self.export_rows = self._analyze_feature_geometry(feat, display_geom, build_tree=True)

        map_geom = self._to_map_geometry(display_geom)
        linear_geom = map_geom.convertToType(QgsWkbTypes.LineGeometry, False)
        if linear_geom and not linear_geom.isEmpty():
            self.part_highlight.setToGeometry(linear_geom, None)

    def _is_closed_ring(self, pts_list) -> bool:
        if len(pts_list) < 4:
            return False
        p_first = pts_list[0]
        p_last = pts_list[-1]
        return math.isclose(p_first.x(), p_last.x(), abs_tol=1e-9) and math.isclose(p_first.y(), p_last.y(), abs_tol=1e-9)

    def _analyze_feature_geometry(self, feat, geom: QgsGeometry, build_tree: bool = False):
        ctx_layer = self._get_active_context_layer()
        wkb_type = geom.wkbType()
        abs_geom = geom.constGet()
        has_z = QgsWkbTypes.hasZ(wkb_type)
        has_m = QgsWkbTypes.hasM(wkb_type)
        has_curves = QgsWkbTypes.isCurvedType(wkb_type)
        prec = self.spin_precision.value()
        target_crs = self._get_target_crs()
        geom_type = geom.type()
        rows_collector = []

        if build_tree:
            root_info = QTreeWidgetItem(self.tree, ["Общая информация", QgsWkbTypes.displayString(wkb_type)])
            QTreeWidgetItem(root_info, ["Слой", ctx_layer.name() if ctx_layer else "—"])
            QTreeWidgetItem(root_info, ["Выбранная СК", f"{target_crs.authid()} ({target_crs.description()})"])
            QTreeWidgetItem(root_info, ["СК слоя", ctx_layer.crs().authid() if ctx_layer else "—"])
            QTreeWidgetItem(root_info, ["Размерность", f"Z: {'Да' if has_z else 'Нет'}, M: {'Да' if has_m else 'Нет'}"])
            QTreeWidgetItem(root_info, ["Кривые / дуги", "Да (Curved)" if has_curves else "Нет (Линейная)"])
            QTreeWidgetItem(root_info, ["Валидность", "Валидна" if geom.isGeosValid() else "Невалидна (ошибка топологии)"])

            if geom_type == QgsWkbTypes.PolygonGeometry:
                QTreeWidgetItem(root_info, ["Площадь (в ед. СК)", f"{geom.area():.{prec}f}"])
                QTreeWidgetItem(root_info, ["Периметр (в ед. СК)", f"{geom.length():.{prec}f}"])
            elif geom_type == QgsWkbTypes.LineGeometry:
                QTreeWidgetItem(root_info, ["Длина (в ед. СК)", f"{geom.length():.{prec}f}"])

            bbox = geom.boundingBox()
            QTreeWidgetItem(root_info, ["BBox X", f"{bbox.xMinimum():.{prec}f} .. {bbox.xMaximum():.{prec}f}"])
            QTreeWidgetItem(root_info, ["BBox Y", f"{bbox.yMinimum():.{prec}f} .. {bbox.yMaximum():.{prec}f}"])

            struct_root = QTreeWidgetItem(self.tree, ["Структура и координаты", f"Частей: {abs_geom.partCount()}"])
        else:
            root_info = None
            struct_root = None

        all_verts = []

        for p_idx in range(abs_geom.partCount()):
            part_verts = []
            ring_count = abs_geom.ringCount(p_idx)
            part_geom = QgsGeometry(abs_geom.childGeometry(p_idx).clone()) if hasattr(abs_geom, "childGeometry") else geom
            part_item = QTreeWidgetItem(struct_root, [f"Часть #{p_idx + 1}", f"Колец/контуров: {ring_count}"]) if build_tree else None

            for r_idx in range(ring_count):
                ring_verts = []
                if geom_type == QgsWkbTypes.PolygonGeometry:
                    ring_label = "Внешний контур" if r_idx == 0 else f"Внутренний вырез #{r_idx}"
                else:
                    ring_label = f"Контур / Линия #{r_idx + 1}"

                ring_curve = self._extract_ring_curve(abs_geom, p_idx, r_idx)
                v_count = abs_geom.vertexCount(p_idx, r_idx)
                ring_item = QTreeWidgetItem(part_item, [ring_label, f"Вершин: {v_count}"]) if build_tree else None

                if isinstance(ring_curve, QgsCompoundCurve):
                    if ring_item:
                        ring_item.setText(1, f"Сегментов: {ring_curve.nCurves()}, Вершин: {v_count}")
                    for c_idx in range(ring_curve.nCurves()):
                        sub_curve = ring_curve.curveAt(c_idx)
                        sub_verts = self._process_curve_element(
                            feat, ring_item, sub_curve, p_idx + 1, ring_label, c_idx + 1,
                            has_z, has_m, prec, rows_collector, build_tree=build_tree
                        )
                        ring_verts.extend(sub_verts)
                elif isinstance(ring_curve, QgsCircularString):
                    sub_verts = self._process_curve_element(
                        feat, ring_item, ring_curve, p_idx + 1, ring_label, 1,
                        has_z, has_m, prec, rows_collector, is_single_arc=True, build_tree=build_tree
                    )
                    ring_verts.extend(sub_verts)
                else:
                    pts_list = [abs_geom.vertexAt(QgsVertexId(p_idx, r_idx, v_idx)) for v_idx in range(v_count)]
                    closed = self._is_closed_ring(pts_list)

                    for v_idx, pt in enumerate(pts_list):
                        ring_verts.append(pt)
                        dist_next, az_next = (None, None)
                        seg_geom = None

                        if v_idx + 1 < len(pts_list):
                            next_pt = pts_list[v_idx + 1]
                            dist_next, az_next = self._calc_segment_metrics(pt, next_pt)
                            seg_geom = QgsGeometry(QgsLineString([pt, next_pt]))

                        turn_angle = None
                        if 0 < v_idx < len(pts_list) - 1:
                            turn_angle = self._calc_turn_angle(pts_list[v_idx - 1], pt, pts_list[v_idx + 1])
                        elif closed and v_idx == 0 and len(pts_list) >= 4:
                            turn_angle = self._calc_turn_angle(pts_list[-2], pt, pts_list[1])
                        elif closed and v_idx == len(pts_list) - 1 and len(pts_list) >= 4:
                            turn_angle = self._calc_turn_angle(pts_list[-2], pt, pts_list[1])

                        self._record_vertex(
                            feat, ring_item, f"Вершина #{v_idx + 1}", pt, has_z, has_m, prec,
                            rows_collector, part_num=p_idx + 1, ring_name=ring_label,
                            seg_type="LineString", seg_num=1, v_num=v_idx + 1,
                            dist_to_next=dist_next, azimuth_to_next=az_next,
                            turn_angle=turn_angle, outgoing_seg_geom=seg_geom,
                            build_tree=build_tree
                        )

                part_verts.extend(ring_verts)
                all_verts.extend(ring_verts)

                if build_tree and ring_item:
                    ring_highlight_geom = QgsGeometry(ring_curve.clone()) if ring_curve else None
                    ring_length = ring_highlight_geom.length() if ring_highlight_geom else 0.0
                    ring_item.setData(0, Qt.UserRole, {
                        "type": "group",
                        "points": ring_verts,
                        "highlight_geom": ring_highlight_geom,
                        "seg_length": ring_length
                    })

            if build_tree and part_item:
                part_length = part_geom.length() if part_geom else 0.0
                part_item.setData(0, Qt.UserRole, {
                    "type": "group",
                    "points": part_verts,
                    "highlight_geom": part_geom,
                    "seg_length": part_length
                })

        if build_tree:
            struct_root.setData(0, Qt.UserRole, {
                "type": "group",
                "points": all_verts,
                "highlight_geom": geom,
                "seg_length": geom.length()
            })
            self.all_vertices = all_verts

            root_info.setExpanded(True)
            struct_root.setExpanded(True)
            if len(all_verts) <= 500:
                self.tree.expandAll()
            else:
                for i in range(struct_root.childCount()):
                    struct_root.child(i).setExpanded(True)

        return rows_collector

    def _extract_ring_curve(self, abs_geom, p_idx, r_idx):
        sub = abs_geom.childGeometry(p_idx) if hasattr(abs_geom, "childGeometry") else abs_geom
        if isinstance(sub, QgsCurvePolygon):
            return sub.exteriorRing() if r_idx == 0 else sub.interiorRing(r_idx - 1)
        if isinstance(sub, (QgsCompoundCurve, QgsCircularString, QgsLineString)):
            return sub
        return None

    def _process_curve_element(
        self, feat, parent_item, curve, part_num, ring_label, seg_num,
        has_z, has_m, prec, rows_collector, is_single_arc=False, build_tree=True
    ):
        verts = []
        seg_geom = QgsGeometry(curve.clone())

        if isinstance(curve, QgsCircularString):
            num_pts = curve.numPoints()
            arc_count = (num_pts - 1) // 2 if num_pts >= 3 else 0
            title = "Дуга (CircularString)" if is_single_arc else f"Сегмент #{seg_num}: Дуга (CircularString)"
            seg_item = QTreeWidgetItem(parent_item, [title, f"Дуг: {arc_count}, Вершин: {num_pts}"]) if build_tree else None

            for a_idx in range(arc_count):
                p1 = curve.pointN(a_idx * 2)
                p2 = curve.pointN(a_idx * 2 + 1)
                p3 = curve.pointN(a_idx * 2 + 2)

                arc_sub_geom = QgsGeometry(QgsCircularString(p1, p2, p3))
                arc_len = arc_sub_geom.length()
                _, chord_az = self._calc_segment_metrics(p1, p3)
                chord_len = math.hypot(p3.x() - p1.x(), p3.y() - p1.y())

                if build_tree:
                    arc_item = seg_item if arc_count == 1 else QTreeWidgetItem(
                        seg_item, [f"Дуга #{a_idx + 1}", f"Длина: {arc_len:.{prec}f}"]
                    )
                else:
                    arc_item = None

                cx, cy, radius = QgsGeometryUtils.circleCenterRadius(p1, p2, p3)
                is_valid_arc = not math.isnan(radius) and not math.isinf(radius)

                if build_tree and arc_item:
                    if is_valid_arc:
                        QTreeWidgetItem(arc_item, ["Радиус", f"{radius:.{prec}f}"])
                        QTreeWidgetItem(arc_item, ["Центр дуги", f"{cx:.{prec}f}", f"{cy:.{prec}f}"])
                        QTreeWidgetItem(
                            arc_item,
                            ["Длина дуги / Хорда", f"{arc_len:.{prec}f}", f"Хорда: {chord_len:.{prec}f}", "", "", f"{arc_len:.{prec}f}", self._format_dms(chord_az) if chord_az is not None else "—", "—"]
                        )
                    else:
                        QTreeWidgetItem(arc_item, ["Параметры дуги", "Вырожденная (точки на одной прямой)"])

                arc_meta = {
                    "arc_radius": round(radius, prec) if is_valid_arc else None,
                    "arc_center_x": round(cx, prec) if is_valid_arc else None,
                    "arc_center_y": round(cy, prec) if is_valid_arc else None,
                    "arc_length": round(arc_len, prec)
                }

                self._record_vertex(
                    feat, arc_item, "Начальная точка", p1, has_z, has_m, prec, rows_collector,
                    part_num=part_num, ring_name=ring_label, seg_type="CircularString",
                    seg_num=seg_num, v_num=a_idx * 2 + 1, arc_meta=arc_meta,
                    dist_to_next=arc_len, azimuth_to_next=chord_az,
                    outgoing_seg_geom=arc_sub_geom, build_tree=build_tree
                )
                self._record_vertex(
                    feat, arc_item, "Промежуточная точка (на дуге)", p2, has_z, has_m, prec, rows_collector,
                    part_num=part_num, ring_name=ring_label, seg_type="CircularString",
                    seg_num=seg_num, v_num=a_idx * 2 + 2, arc_meta=arc_meta,
                    dist_to_next=None, azimuth_to_next=None, build_tree=build_tree
                )
                self._record_vertex(
                    feat, arc_item, "Конечная точка", p3, has_z, has_m, prec, rows_collector,
                    part_num=part_num, ring_name=ring_label, seg_type="CircularString",
                    seg_num=seg_num, v_num=a_idx * 2 + 3, arc_meta=arc_meta,
                    dist_to_next=None, azimuth_to_next=None, build_tree=build_tree
                )

                if build_tree and arc_item:
                    arc_item.setData(0, Qt.UserRole, {
                        "type": "group",
                        "points": [p1, p2, p3],
                        "highlight_geom": arc_sub_geom,
                        "seg_length": arc_len
                    })

            for i in range(num_pts):
                verts.append(curve.pointN(i))

            if build_tree and seg_item:
                seg_item.setData(0, Qt.UserRole, {
                    "type": "group",
                    "points": verts,
                    "highlight_geom": seg_geom,
                    "seg_length": seg_geom.length()
                })
        else:
            num_pts = curve.numPoints()
            seg_item = QTreeWidgetItem(
                parent_item,
                [f"Сегмент #{seg_num}: Линия (LineString)", f"Длина: {seg_geom.length():.{prec}f}, Вершин: {num_pts}"]
            ) if build_tree else None

            pts_list = [curve.pointN(i) for i in range(num_pts)]
            for i, pt in enumerate(pts_list):
                verts.append(pt)
                dist_next, az_next = (None, None)
                out_geom = None
                if i + 1 < len(pts_list):
                    dist_next, az_next = self._calc_segment_metrics(pt, pts_list[i + 1])
                    out_geom = QgsGeometry(QgsLineString([pt, pts_list[i + 1]]))

                turn_angle = None
                if 0 < i < len(pts_list) - 1:
                    turn_angle = self._calc_turn_angle(pts_list[i - 1], pt, pts_list[i + 1])

                self._record_vertex(
                    feat, seg_item, f"Вершина #{i + 1}", pt, has_z, has_m, prec, rows_collector,
                    part_num=part_num, ring_name=ring_label, seg_type="LineString",
                    seg_num=seg_num, v_num=i + 1, dist_to_next=dist_next, azimuth_to_next=az_next,
                    turn_angle=turn_angle, outgoing_seg_geom=out_geom, build_tree=build_tree
                )

            if build_tree and seg_item:
                seg_item.setData(0, Qt.UserRole, {
                    "type": "group",
                    "points": verts,
                    "highlight_geom": seg_geom,
                    "seg_length": seg_geom.length()
                })

        return verts

    def _record_vertex(
        self, feat, parent_item, label, pt: QgsPoint, has_z, has_m, prec, rows_collector,
        part_num=1, ring_name="", seg_type="LineString", seg_num=1, v_num=1,
        arc_meta=None, dist_to_next=None, azimuth_to_next=None,
        turn_angle=None, outgoing_seg_geom=None, build_tree=True
    ):
        x_val = round(pt.x(), prec)
        y_val = round(pt.y(), prec)
        z_val = round(pt.z(), prec) if has_z and not math.isnan(pt.z()) else None
        m_val = round(pt.m(), prec) if has_m and not math.isnan(pt.m()) else None
        dist_val = round(dist_to_next, prec) if dist_to_next is not None else None
        az_val = round(azimuth_to_next, 4) if azimuth_to_next is not None else None
        az_dms_str = self._format_dms(azimuth_to_next) if azimuth_to_next is not None else "—"
        turn_val = round(turn_angle, 4) if turn_angle is not None else None
        turn_dms_str = self._format_dms(turn_angle) if turn_angle is not None else "—"

        if build_tree and parent_item is not None:
            x_str = f"{pt.x():.{prec}f}"
            y_str = f"{pt.y():.{prec}f}"
            z_str = f"{pt.z():.{prec}f}" if z_val is not None else "—"
            m_str = f"{pt.m():.{prec}f}" if m_val is not None else "—"
            dist_str = f"{dist_to_next:.{prec}f}" if dist_to_next is not None else "—"

            v_item = QTreeWidgetItem(
                parent_item,
                [label, x_str, y_str, z_str, m_str, dist_str, az_dms_str, turn_dms_str]
            )
            v_item.setData(0, Qt.UserRole, {
                "type": "vertex",
                "points": [pt],
                "outgoing_seg_geom": outgoing_seg_geom,
                "seg_length": dist_to_next if dist_to_next is not None else 0.0
            })

        row_record = {
            "fid": feat.id() if feat else None,
            "crs": self._get_target_crs().authid(),
            "part": part_num,
            "ring": ring_name,
            "segment": seg_num,
            "segment_type": seg_type,
            "vertex_index": v_num,
            "role": label,
            "x": x_val,
            "y": y_val,
            "z": z_val,
            "m": m_val,
            "segment_length": dist_val,
            "azimuth_deg": az_val,
            "azimuth_dms": az_dms_str if azimuth_to_next is not None else None,
            "vertex_angle_deg": turn_val,
            "vertex_angle_dms": turn_dms_str if turn_angle is not None else None,
            "arc_radius": arc_meta["arc_radius"] if arc_meta else None,
            "arc_center_x": arc_meta["arc_center_x"] if arc_meta else None,
            "arc_center_y": arc_meta["arc_center_y"] if arc_meta else None,
            "arc_length": arc_meta["arc_length"] if arc_meta else None,
        }
        rows_collector.append(row_record)

    def _on_tree_selection(self):
        self.clear_highlights()
        ctx_layer = self._get_active_context_layer()
        if not self.is_inspector_active:
            return

        items = self.tree.selectedItems()
        prec = self.spin_precision.value()
        if not items or not ctx_layer:
            self.btn_copy_selected.setEnabled(False)
            self.lbl_selection_stats.setText(f"Выделено элементов: 0 | Сумма длин сегментов: {0:.{prec}f}")
            return

        self.btn_copy_selected.setEnabled(True)

        total_selected_length = 0.0
        group_geoms = []
        seg_geoms = []

        for item in items:
            data = item.data(0, Qt.UserRole)
            if not data:
                continue

            total_selected_length += float(data.get("seg_length", 0.0))
            pts = data.get("points", [])

            if data.get("type") == "vertex" and pts:
                map_pt = self._to_map_point(pts[0])
                self.vertex_marker.addPoint(map_pt)

                out_seg = data.get("outgoing_seg_geom")
                if out_seg and not out_seg.isEmpty():
                    map_seg = self._to_map_geometry(out_seg).convertToType(QgsWkbTypes.LineGeometry, False)
                    if map_seg and not map_seg.isEmpty():
                        seg_geoms.append(map_seg)

            elif data.get("type") == "group":
                h_geom = data.get("highlight_geom")
                if h_geom and not h_geom.isEmpty():
                    map_geom = self._to_map_geometry(h_geom).convertToType(QgsWkbTypes.LineGeometry, False)
                    if map_geom and not map_geom.isEmpty():
                        group_geoms.append(map_geom)
                elif len(pts) > 1:
                    line_pts = [self._to_map_point(pt) for pt in pts]
                    group_geoms.append(QgsGeometry.fromPolylineXY(line_pts))

        if group_geoms:
            combined_group = QgsGeometry.collectGeometry(group_geoms)
            self.part_highlight.setToGeometry(combined_group, None)

        if seg_geoms:
            combined_segs = QgsGeometry.collectGeometry(seg_geoms)
            self.segment_highlight.setToGeometry(combined_segs, None)

        self.lbl_selection_stats.setText(
            f"Выделено элементов: {len(items)} | Сумма длин сегментов: {total_selected_length:.{prec}f}"
        )

    def _format_points(self, points, sep="\t"):
        if not points or not self.current_geom:
            return ""
        has_z = QgsWkbTypes.hasZ(self.current_geom.wkbType())
        has_m = QgsWkbTypes.hasM(self.current_geom.wkbType())
        prec = self.spin_precision.value()

        lines = []
        for pt in points:
            coords = [f"{pt.x():.{prec}f}", f"{pt.y():.{prec}f}"]
            if has_z and not math.isnan(pt.z()):
                coords.append(f"{pt.z():.{prec}f}")
            if has_m and not math.isnan(pt.m()):
                coords.append(f"{pt.m():.{prec}f}")
            lines.append(sep.join(coords))
        return "\n".join(lines)

    def copy_selected_item(self):
        if not self.is_inspector_active:
            return
        items = self.tree.selectedItems()
        if not items:
            return

        collected_points = []
        fallback_lines = []

        for item in items:
            data = item.data(0, Qt.UserRole)
            if data and data.get("points"):
                collected_points.extend(data["points"])
            else:
                cols = [item.text(c) for c in range(self.tree.columnCount()) if item.text(c) and item.text(c) != "—"]
                if cols:
                    fallback_lines.append("\t".join(cols))

        if collected_points:
            text = self._format_points(collected_points, sep="\t")
        else:
            text = "\n".join(fallback_lines)

        if text:
            QApplication.clipboard().setText(text)
            self.iface.messageBar().pushInfo("Инспектор геометрии", "Скопировано в буфер обмена")

    def copy_all_coordinates(self):
        if not self.is_inspector_active:
            return
        text = self._format_points(self.all_vertices, sep="\t")
        if text:
            QApplication.clipboard().setText(text)
            self.iface.messageBar().pushInfo(
                "Инспектор геометрии",
                f"Скопировано координат: {len(self.all_vertices)}"
            )

    def copy_wkt(self):
        if not self.is_inspector_active:
            return
        text = self.txt_wkt.toPlainText()
        if text:
            QApplication.clipboard().setText(text)
            self.iface.messageBar().pushInfo("Инспектор геометрии", "WKT скопирован в буфер обмена")

    def _collect_export_features(self):
        if len(self.selected_features) <= 1:
            return [self.current_feature] if self.current_feature else []

        menu = QMenu(self)
        act_current = menu.addAction(f"Только текущий объект (FID: {self.current_feature.id()})")
        act_all = menu.addAction(f"Все выделенные объекты ({len(self.selected_features)} шт.)")

        chosen = menu.exec_(QCursor.pos())
        if chosen == act_current:
            return [self.current_feature]
        if chosen == act_all:
            return self.selected_features
        return []

    def export_to_csv(self):
        ctx_layer = self._get_active_context_layer()
        features_to_export = self._collect_export_features()
        if not features_to_export or not ctx_layer:
            return

        if len(features_to_export) == 1:
            default_name = f"{ctx_layer.name()}_fid_{features_to_export[0].id()}.csv"
        else:
            default_name = f"{ctx_layer.name()}_selected_{len(features_to_export)}.csv"

        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Экспорт координат, углов и параметров дуг в CSV",
            default_name,
            "CSV Files (*.csv);;All Files (*)"
        )
        if not file_path:
            return

        all_rows = []
        for feat in features_to_export:
            if feat.hasGeometry() and not feat.geometry().isEmpty():
                disp_geom = self._get_display_geometry(feat.geometry())
                all_rows.extend(self._analyze_feature_geometry(feat, disp_geom, build_tree=False))

        fieldnames = [
            "fid", "crs", "part", "ring", "segment", "segment_type",
            "vertex_index", "role", "x", "y", "z", "m",
            "segment_length", "azimuth_deg", "azimuth_dms",
            "vertex_angle_deg", "vertex_angle_dms",
            "arc_radius", "arc_center_x", "arc_center_y", "arc_length"
        ]

        try:
            with open(file_path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames, delimiter=";")
                writer.writeheader()
                for row in all_rows:
                    writer.writerow({k: ("" if v is None else v) for k, v in row.items()})
            self.iface.messageBar().pushSuccess(
                "Инспектор геометрии",
                f"CSV сохранён ({len(features_to_export)} об., {len(all_rows)} вершин): {file_path}"
            )
        except Exception as e:
            self.iface.messageBar().pushCritical("Инспектор геометрии", f"Ошибка сохранения CSV: {e}")

    def export_to_geojson(self):
        ctx_layer = self._get_active_context_layer()
        features_to_export = self._collect_export_features()
        if not features_to_export or not ctx_layer:
            return

        if len(features_to_export) == 1:
            default_name = f"{ctx_layer.name()}_fid_{features_to_export[0].id()}.geojson"
        else:
            default_name = f"{ctx_layer.name()}_selected_{len(features_to_export)}.geojson"

        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Экспорт геометрии и параметров в GeoJSON",
            default_name,
            "GeoJSON Files (*.geojson *.json);;All Files (*)"
        )
        if not file_path:
            return

        prec = self.spin_precision.value()
        geojson_features = []

        for feat in features_to_export:
            if not feat.hasGeometry() or feat.geometry().isEmpty():
                continue

            disp_geom = self._get_display_geometry(feat.geometry())
            feat_rows = self._analyze_feature_geometry(feat, disp_geom, build_tree=False)

            linear_geom = disp_geom.convertToType(disp_geom.type(), False)
            if linear_geom.isEmpty():
                linear_geom = disp_geom

            geom_dict = json.loads(linear_geom.asJson(prec))

            arcs_summary = []
            seen_arcs = set()
            for row in feat_rows:
                if row["segment_type"] == "CircularString" and row["arc_radius"] is not None:
                    key = (row["part"], row["ring"], row["segment"], row["arc_center_x"], row["arc_center_y"], row["arc_radius"])
                    if key not in seen_arcs:
                        seen_arcs.add(key)
                        arcs_summary.append({
                            "part": row["part"],
                            "ring": row["ring"],
                            "segment": row["segment"],
                            "radius": row["arc_radius"],
                            "center_x": row["arc_center_x"],
                            "center_y": row["arc_center_y"],
                            "arc_length": row["arc_length"]
                        })

            geojson_features.append({
                "type": "Feature",
                "id": feat.id(),
                "properties": {
                    "layer": ctx_layer.name(),
                    "fid": feat.id(),
                    "wkb_type": QgsWkbTypes.displayString(disp_geom.wkbType()),
                    "arcs": arcs_summary,
                    "vertices_details": feat_rows
                },
                "geometry": geom_dict
            })

        feature_collection = {
            "type": "FeatureCollection",
            "crs": {
                "type": "name",
                "properties": {"name": self._get_target_crs().authid()}
            },
            "features": geojson_features
        }

        try:
            with open(file_path, "w", encoding="utf-8") as f:
                json.dump(feature_collection, f, ensure_ascii=False, indent=2)
            self.iface.messageBar().pushSuccess(
                "Инспектор геометрии",
                f"GeoJSON сохранён ({len(geojson_features)} об.): {file_path}"
            )
        except Exception as e:
            self.iface.messageBar().pushCritical("Инспектор геометрии", f"Ошибка сохранения GeoJSON: {e}")

    def _on_context_menu(self, pos):
        items = self.tree.selectedItems()
        if not items:
            item = self.tree.itemAt(pos)
            if not item:
                return
            items = [item]

        menu = QMenu(self)
        collected_points = []
        for it in items:
            d = it.data(0, Qt.UserRole)
            if d and d.get("points"):
                collected_points.extend(d["points"])

        if collected_points:
            act_tab = menu.addAction("Копировать координаты (X\\tY... для Excel) [Ctrl+C]")
            act_comma = menu.addAction("Копировать координаты (X, Y...)")
            act_wkt_pts = menu.addAction("Копировать как WKT-список")

            action = menu.exec_(self.tree.viewport().mapToGlobal(pos))
            if action == act_tab:
                QApplication.clipboard().setText(self._format_points(collected_points, sep="\t"))
                self.iface.messageBar().pushInfo("Инспектор геометрии", "Координаты скопированы (TSV)")
            elif action == act_comma:
                QApplication.clipboard().setText(self._format_points(collected_points, sep=", "))
                self.iface.messageBar().pushInfo("Инспектор геометрии", "Координаты скопированы (через запятую)")
            elif action == act_wkt_pts:
                QApplication.clipboard().setText(", ".join(self._format_points(collected_points, sep=" ").splitlines()))
                self.iface.messageBar().pushInfo("Инспектор геометрии", "Координаты скопированы в формате WKT")
        else:
            act_copy = menu.addAction("Копировать значение [Ctrl+C]")
            action = menu.exec_(self.tree.viewport().mapToGlobal(pos))
            if action == act_copy:
                self.copy_selected_item()

    def zoom_to_feature(self):
        ctx_layer = self._get_active_context_layer()
        if not self.is_inspector_active:
            return
        if self.current_feature and ctx_layer:
            self.canvas.zoomToFeatureIds(ctx_layer, [self.current_feature.id()])

    def clear_highlights(self):
        self.vertex_marker.reset(QgsWkbTypes.PointGeometry)
        self.part_highlight.reset(QgsWkbTypes.LineGeometry)
        self.segment_highlight.reset(QgsWkbTypes.LineGeometry)

    def cleanup(self):
        self.is_inspector_active = False
        if self.btn_pick_tool.isChecked():
            self.btn_pick_tool.setChecked(False)
        self._disconnect_signals()
        self.clear_highlights()
