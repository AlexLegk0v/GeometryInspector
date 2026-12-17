import csv
import json
import math
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor, QFont, QKeySequence, QCursor, QIcon
from qgis.PyQt.QtWidgets import (
    QDockWidget, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QTreeWidget, QTreeWidgetItem, QTableWidget, QTableWidgetItem,
    QHeaderView, QPushButton, QTextEdit, QTabWidget, QApplication,
    QMenu, QComboBox, QSpinBox, QShortcut, QFileDialog,
    QAbstractItemView, QCheckBox, QSplitter
)
from qgis.core import (
    QgsWkbTypes, QgsVectorLayer, QgsGeometry, QgsPoint, QgsPointXY,
    QgsCoordinateTransform, QgsProject, QgsVertexId, QgsGeometryUtils,
    QgsCircularString, QgsCompoundCurve, QgsCurvePolygon, QgsLineString
)
from qgis.gui import QgsRubberBand, QgsMapToolIdentify


class IdentifyAnyVectorMapTool(QgsMapToolIdentify):
    """Инструмент указания на карте с выбором из перекрывающихся объектов без изменения выделения."""
    featurePicked = pyqtSignal(object, object)

    def __init__(self, canvas):
        super().__init__(canvas)
        self.setCursor(Qt.CrossCursor)

    def canvasReleaseEvent(self, event):
        if event.button() != Qt.LeftButton:
            return
        results = self.identify(event.x(), event.y(), self.TopDownAll, self.VectorLayer)
        if not results:
            return
        if len(results) == 1:
            res = results[0]
            self.featurePicked.emit(res.mLayer, res.mFeature)
        else:
            menu = QMenu(self.canvas())
            actions = {}
            for res in results:
                layer_name = res.mLayer.name() if res.mLayer else "Слой"
                fid = res.mFeature.id()
                act = menu.addAction(f"{layer_name} — FID: {fid}")
                actions[act] = (res.mLayer, res.mFeature)
            chosen = menu.exec_(QCursor.pos())
            if chosen in actions:
                lyr, feat = actions[chosen]
                self.featurePicked.emit(lyr, feat)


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
        self.active_vertex_rows = []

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
        self.cmb_crs.addItem("СК проекта", "project")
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

        self.chk_metrics = QCheckBox("Длины и углы")
        self.chk_metrics.setChecked(False)
        self.chk_metrics.setToolTip("Показывать длину сегментов, дирекционный угол и угол поворота в вершинах")
        self.chk_metrics.toggled.connect(self._on_metrics_toggled)
        settings_bar.addWidget(self.chk_metrics)

        layout.addLayout(settings_bar)

        tabs = QTabWidget()

        tab_main = QWidget()
        main_layout = QVBoxLayout(tab_main)
        main_layout.setContentsMargins(2, 2, 2, 2)

        v_splitter = QSplitter(Qt.Vertical)
        top_splitter = QSplitter(Qt.Horizontal)

        self.info_table = QTableWidget()
        self.info_table.setColumnCount(2)
        self.info_table.setHorizontalHeaderLabels(["Параметр", "Значение"])
        self.info_table.verticalHeader().setVisible(False)
        self.info_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.info_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.info_table.setAlternatingRowColors(True)
        self.info_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.info_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        top_splitter.addWidget(self.info_table)

        self.struct_tree = QTreeWidget()
        self.struct_tree.setColumnCount(2)
        self.struct_tree.setHeaderLabels(["Структура компонентов", "Детали"])
        self.struct_tree.setAlternatingRowColors(True)
        self.struct_tree.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.struct_tree.header().setSectionResizeMode(1, QHeaderView.Stretch)
        self.struct_tree.itemSelectionChanged.connect(self._on_struct_selection)
        top_splitter.addWidget(self.struct_tree)

        top_splitter.setSizes([220, 240])
        v_splitter.addWidget(top_splitter)

        bottom_widget = QWidget()
        bottom_layout = QVBoxLayout(bottom_widget)
        bottom_layout.setContentsMargins(0, 0, 0, 0)

        self.coords_table = QTableWidget()
        self.coords_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.coords_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.coords_table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.coords_table.setAlternatingRowColors(True)
        self.coords_table.verticalHeader().setVisible(False)
        self.coords_table.itemSelectionChanged.connect(self._on_coords_selection)
        self.coords_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.coords_table.customContextMenuRequested.connect(self._on_context_menu)
        bottom_layout.addWidget(self.coords_table)

        self.lbl_selection_stats = QLabel("Выделено вершин: 0 | Сумма длин сегментов: 0")
        self.lbl_selection_stats.setStyleSheet("color: #333; padding: 2px 4px; background: #f2f4f7; border-radius: 3px;")
        bottom_layout.addWidget(self.lbl_selection_stats)

        v_splitter.addWidget(bottom_widget)
        v_splitter.setSizes([180, 280])
        main_layout.addWidget(v_splitter)
                copy_bar = QHBoxLayout()
        self.btn_copy_selected = QPushButton("Копировать выделенное (Ctrl+C)")
        self.btn_copy_selected.setEnabled(False)
        self.btn_copy_selected.clicked.connect(self.copy_selected_item)

        self.btn_copy_all = QPushButton("Копировать все (Ctrl+Shift+C)")
        self.btn_copy_all.setEnabled(False)
        self.btn_copy_all.clicked.connect(self.copy_all_coordinates)

        copy_bar.addWidget(self.btn_copy_selected)
        copy_bar.addWidget(self.btn_copy_all)
        main_layout.addLayout(copy_bar)

        export_bar = QHBoxLayout()
        self.btn_export_csv = QPushButton("Экспорт в CSV...")
        self.btn_export_csv.setEnabled(False)
        self.btn_export_csv.clicked.connect(self.export_to_csv)

        self.btn_export_geojson = QPushButton("Экспорт в GeoJSON...")
        self.btn_export_geojson.setEnabled(False)
        self.btn_export_geojson.clicked.connect(self.export_to_geojson)

        export_bar.addWidget(self.btn_export_csv)
        export_bar.addWidget(self.btn_export_geojson)
        main_layout.addLayout(export_bar)

        tabs.addTab(tab_main, "Инспектор геометрии")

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
        self.sc_copy_sel = QShortcut(QKeySequence("Ctrl+C"), self.coords_table)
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

    def _on_metrics_toggled(self, checked: bool):
        if self.active_vertex_rows:
            self._populate_coords_table(self.active_vertex_rows)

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
        self.info_table.setRowCount(0)
        self.struct_tree.clear()
        self.coords_table.setRowCount(0)
        self.coords_table.setColumnCount(0)
        self.txt_wkt.clear()
        self.all_vertices.clear()
        self.export_rows.clear()
        self.active_vertex_rows.clear()
        self.current_feature = None
        self.current_geom = None
        self.lbl_header.setText(message)
        self.lbl_selection_stats.setText("Выделено вершин: 0 | Сумма длин сегментов: 0")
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
        self.info_table.setRowCount(0)
        self.struct_tree.clear()
        self.coords_table.setRowCount(0)
        self.txt_wkt.clear()
        self.all_vertices.clear()
        self.export_rows.clear()
        self.active_vertex_rows.clear()

        prec = self.spin_precision.value()
        self.lbl_selection_stats.setText(f"Выделено вершин: 0 | Сумма длин сегментов: {0:.{prec}f}")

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
            self._fill_info_table([("Геометрия", "Пустая (NULL / Empty)")])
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

        self.export_rows = self._analyze_feature_geometry(feat, display_geom, build_ui=True)

    def _fill_info_table(self, pairs):
        self.info_table.setRowCount(len(pairs))
        for r, (k, v) in enumerate(pairs):
            self.info_table.setItem(r, 0, QTableWidgetItem(str(k)))
            self.info_table.setItem(r, 1, QTableWidgetItem(str(v)))

    def _is_closed_ring(self, pts_list) -> bool:
        if len(pts_list) < 4:
            return False
        p_first = pts_list[0]
        p_last = pts_list[-1]
        return math.isclose(p_first.x(), p_last.x(), abs_tol=1e-9) and math.isclose(p_first.y(), p_last.y(), abs_tol=1e-9)
    def _analyze_feature_geometry(self, feat, geom: QgsGeometry, build_ui: bool = False):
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

        if build_ui:
            info_pairs = [
                ("Тип геометрии", QgsWkbTypes.displayString(wkb_type)),
                ("Слой", ctx_layer.name() if ctx_layer else "—"),
                ("Выбранная СК", target_crs.authid()),
                ("СК слоя", ctx_layer.crs().authid() if ctx_layer else "—"),
                ("Размерность", f"Z: {'Да' if has_z else 'Нет'}, M: {'Да' if has_m else 'Нет'}"),
                ("Кривые / дуги", "Да (Curved)" if has_curves else "Нет"),
                ("Валидность", "Валидна" if geom.isGeosValid() else "Невалидна"),
            ]
            if geom_type == QgsWkbTypes.PolygonGeometry:
                info_pairs.append(("Площадь", f"{geom.area():.{prec}f}"))
                info_pairs.append(("Периметр", f"{geom.length():.{prec}f}"))
            elif geom_type == QgsWkbTypes.LineGeometry:
                info_pairs.append(("Длина", f"{geom.length():.{prec}f}"))

            bbox = geom.boundingBox()
            info_pairs.append(("BBox X", f"{bbox.xMinimum():.{prec}f} .. {bbox.xMaximum():.{prec}f}"))
            info_pairs.append(("BBox Y", f"{bbox.yMinimum():.{prec}f} .. {bbox.yMaximum():.{prec}f}"))
            self._fill_info_table(info_pairs)

            struct_root = QTreeWidgetItem(self.struct_tree, ["Вся геометрия", f"Частей: {abs_geom.partCount()}"])
        else:
            struct_root = None

        all_verts = []

        for p_idx in range(abs_geom.partCount()):
            part_verts = []
            part_rows = []
            ring_count = abs_geom.ringCount(p_idx)
            part_geom = QgsGeometry(abs_geom.childGeometry(p_idx).clone()) if hasattr(abs_geom, "childGeometry") else geom
            part_item = QTreeWidgetItem(struct_root, [f"Часть #{p_idx + 1}", f"Контуров: {ring_count}"]) if build_ui else None

            for r_idx in range(ring_count):
                ring_verts = []
                ring_rows = []
                if geom_type == QgsWkbTypes.PolygonGeometry:
                    ring_label = "Внешний контур" if r_idx == 0 else f"Внутренний вырез #{r_idx}"
                else:
                    ring_label = f"Контур / Линия #{r_idx + 1}"

                ring_curve = self._extract_ring_curve(abs_geom, p_idx, r_idx)
                v_count = abs_geom.vertexCount(p_idx, r_idx)
                ring_item = QTreeWidgetItem(part_item, [ring_label, f"Вершин: {v_count}"]) if build_ui else None

                if isinstance(ring_curve, QgsCompoundCurve):
                    if ring_item:
                        ring_item.setText(1, f"Сегментов: {ring_curve.nCurves()}, Вершин: {v_count}")
                    for c_idx in range(ring_curve.nCurves()):
                        sub_curve = ring_curve.curveAt(c_idx)
                        sub_verts, sub_rows = self._process_curve_element(
                            feat, ring_item, sub_curve, p_idx + 1, ring_label, c_idx + 1,
                            has_z, has_m, prec, build_ui=build_ui
                        )
                        ring_verts.extend(sub_verts)
                        ring_rows.extend(sub_rows)
                elif isinstance(ring_curve, QgsCircularString):
                    sub_verts, sub_rows = self._process_curve_element(
                        feat, ring_item, ring_curve, p_idx + 1, ring_label, 1,
                        has_z, has_m, prec, is_single_arc=True, build_ui=build_ui
                    )
                    ring_verts.extend(sub_verts)
                    ring_rows.extend(sub_rows)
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

                        row_rec = self._build_vertex_record(
                            feat, f"Вершина #{v_idx + 1}", pt, has_z, has_m, prec,
                            part_num=p_idx + 1, ring_name=ring_label,
                            seg_type="LineString", seg_num=1, v_num=v_idx + 1,
                            dist_to_next=dist_next, azimuth_to_next=az_next,
                            turn_angle=turn_angle, outgoing_seg_geom=seg_geom
                        )
                        ring_rows.append(row_rec)

                part_verts.extend(ring_verts)
                part_rows.extend(ring_rows)
                all_verts.extend(ring_verts)
                rows_collector.extend(ring_rows)

                if build_ui and ring_item:
                    ring_highlight_geom = QgsGeometry(ring_curve.clone()) if ring_curve else None
                    ring_item.setData(0, Qt.UserRole, {
                        "points": ring_verts,
                        "rows": ring_rows,
                        "highlight_geom": ring_highlight_geom
                    })

            if build_ui and part_item:
                part_item.setData(0, Qt.UserRole, {
                    "points": part_verts,
                    "rows": part_rows,
                    "highlight_geom": part_geom
                })

        if build_ui:
            struct_root.setData(0, Qt.UserRole, {
                "points": all_verts,
                "rows": rows_collector,
                "highlight_geom": geom
            })
            self.all_vertices = all_verts
            self.struct_tree.expandAll()
            struct_root.setSelected(True)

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
        has_z, has_m, prec, is_single_arc=False, build_ui=True
    ):
        verts = []
        rows = []
        seg_geom = QgsGeometry(curve.clone())

        if isinstance(curve, QgsCircularString):
            num_pts = curve.numPoints()
            arc_count = (num_pts - 1) // 2 if num_pts >= 3 else 0
            title = "Дуга (CircularString)" if is_single_arc else f"Сегмент #{seg_num}: Дуга"
            seg_item = QTreeWidgetItem(parent_item, [title, f"Дуг: {arc_count}, Вершин: {num_pts}"]) if build_ui else None

            for a_idx in range(arc_count):
                p1 = curve.pointN(a_idx * 2)
                p2 = curve.pointN(a_idx * 2 + 1)
                p3 = curve.pointN(a_idx * 2 + 2)

                arc_sub_geom = QgsGeometry(QgsCircularString(p1, p2, p3))
                arc_len = arc_sub_geom.length()
                _, chord_az = self._calc_segment_metrics(p1, p3)
                cx, cy, radius = QgsGeometryUtils.circleCenterRadius(p1, p2, p3)
                is_valid_arc = not math.isnan(radius) and not math.isinf(radius)

                if build_ui:
                    detail_txt = f"R={radius:.{prec}f}, L={arc_len:.{prec}f}" if is_valid_arc else "Вырожденная"
                    arc_item = seg_item if arc_count == 1 else QTreeWidgetItem(seg_item, [f"Дуга #{a_idx + 1}", detail_txt])
                    if arc_count == 1 and seg_item:
                        seg_item.setText(1, detail_txt)
                else:
                    arc_item = None

                arc_meta = {
                    "arc_radius": round(radius, prec) if is_valid_arc else None,
                    "arc_center_x": round(cx, prec) if is_valid_arc else None,
                    "arc_center_y": round(cy, prec) if is_valid_arc else None,
                    "arc_length": round(arc_len, prec)
                }

                r1 = self._build_vertex_record(
                    feat, "Начало дуги", p1, has_z, has_m, prec,
                    part_num=part_num, ring_name=ring_label, seg_type="CircularString",
                    seg_num=seg_num, v_num=a_idx * 2 + 1, arc_meta=arc_meta,
                    dist_to_next=arc_len, azimuth_to_next=chord_az,
                    outgoing_seg_geom=arc_sub_geom
                )
                r2 = self._build_vertex_record(
                    feat, "Точка на дуге", p2, has_z, has_m, prec,
                    part_num=part_num, ring_name=ring_label, seg_type="CircularString",
                    seg_num=seg_num, v_num=a_idx * 2 + 2, arc_meta=arc_meta
                )
                r3 = self._build_vertex_record(
                    feat, "Конец дуги", p3, has_z, has_m, prec,
                    part_num=part_num, ring_name=ring_label, seg_type="CircularString",
                    seg_num=seg_num, v_num=a_idx * 2 + 3, arc_meta=arc_meta
                )
                arc_rows = [r1, r2, r3]
                rows.extend(arc_rows)

                if build_ui and arc_item:
                    arc_item.setData(0, Qt.UserRole, {
                        "points": [p1, p2, p3],
                        "rows": arc_rows,
                        "highlight_geom": arc_sub_geom
                    })

            for i in range(num_pts):
                verts.append(curve.pointN(i))

            if build_ui and seg_item and arc_count > 1:
                seg_item.setData(0, Qt.UserRole, {
                    "points": verts,
                    "rows": rows,
                    "highlight_geom": seg_geom
                })
        else:
            num_pts = curve.numPoints()
            seg_item = QTreeWidgetItem(
                parent_item,
                [f"Сегмент #{seg_num}: Линия", f"L={seg_geom.length():.{prec}f}, Вершин: {num_pts}"]
            ) if build_ui else None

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

                rows.append(self._build_vertex_record(
                    feat, f"Вершина #{i + 1}", pt, has_z, has_m, prec,
                    part_num=part_num, ring_name=ring_label, seg_type="LineString",
                    seg_num=seg_num, v_num=i + 1, dist_to_next=dist_next, azimuth_to_next=az_next,
                    turn_angle=turn_angle, outgoing_seg_geom=out_geom
                ))

            if build_ui and seg_item:
                seg_item.setData(0, Qt.UserRole, {
                    "points": verts,
                    "rows": rows,
                    "highlight_geom": seg_geom
                })

        return verts, rows

    def _build_vertex_record(
        self, feat, label, pt: QgsPoint, has_z, has_m, prec,
        part_num=1, ring_name="", seg_type="LineString", seg_num=1, v_num=1,
        arc_meta=None, dist_to_next=None, azimuth_to_next=None,
        turn_angle=None, outgoing_seg_geom=None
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

        return {
            "fid": feat.id() if feat else None,
            "crs": self._get_target_crs().authid(),
            "part": part_num,
            "ring": ring_name,
            "segment": seg_num,
            "segment_type": seg_type,
            "vertex_index": v_num,
            "role": label,
            "point": pt,
            "outgoing_seg_geom": outgoing_seg_geom,
            "raw_seg_length": dist_to_next if dist_to_next is not None else 0.0,
            "x": x_val,
            "y": y_val,
            "z": z_val,
            "m": m_val,
            "x_str": f"{pt.x():.{prec}f}",
            "y_str": f"{pt.y():.{prec}f}",
            "z_str": f"{pt.z():.{prec}f}" if z_val is not None else "—",
            "m_str": f"{pt.m():.{prec}f}" if m_val is not None else "—",
            "dist_str": f"{dist_to_next:.{prec}f}" if dist_to_next is not None else "—",
            "segment_length": dist_val,
            "azimuth_deg": az_val,
            "azimuth_dms": az_dms_str,
            "vertex_angle_deg": turn_val,
            "vertex_angle_dms": turn_dms_str,
            "arc_radius": arc_meta["arc_radius"] if arc_meta else None,
            "arc_center_x": arc_meta["arc_center_x"] if arc_meta else None,
            "arc_center_y": arc_meta["arc_center_y"] if arc_meta else None,
            "arc_length": arc_meta["arc_length"] if arc_meta else None,
        }
    def _on_struct_selection(self):
        self.clear_highlights()
        if not self.is_inspector_active:
            return

        items = self.struct_tree.selectedItems()
        if not items:
            self.active_vertex_rows = []
            self.coords_table.setRowCount(0)
            return

        data = items[0].data(0, Qt.UserRole)
        if not data:
            return

        h_geom = data.get("highlight_geom")
        pts = data.get("points", [])
        if h_geom and not h_geom.isEmpty():
            map_geom = self._to_map_geometry(h_geom).convertToType(QgsWkbTypes.LineGeometry, False)
            if map_geom and not map_geom.isEmpty():
                self.part_highlight.setToGeometry(map_geom, None)
        elif len(pts) > 1:
            line_pts = [self._to_map_point(pt) for pt in pts]
            self.part_highlight.setToGeometry(QgsGeometry.fromPolylineXY(line_pts), None)

        self.active_vertex_rows = data.get("rows", [])
        self._populate_coords_table(self.active_vertex_rows)

    def _populate_coords_table(self, rows):
        self.coords_table.blockSignals(True)
        self.coords_table.clear()

        if not rows or not self.current_geom:
            self.coords_table.setRowCount(0)
            self.coords_table.setColumnCount(0)
            self.coords_table.blockSignals(False)
            return

        wkb_type = self.current_geom.wkbType()
        has_z = QgsWkbTypes.hasZ(wkb_type)
        has_m = QgsWkbTypes.hasM(wkb_type)
        show_metrics = self.chk_metrics.isChecked()

        headers = ["#", "Узел", "X", "Y"]
        if has_z:
            headers.append("Z")
        if has_m:
            headers.append("M")
        if show_metrics:
            headers.extend(["Длина сегм.", "Дир. угол", "Угол пов."])

        self.coords_table.setColumnCount(len(headers))
        self.coords_table.setHorizontalHeaderLabels(headers)
        self.coords_table.setRowCount(len(rows))

        for r_idx, row in enumerate(rows):
            col = 0
            idx_item = QTableWidgetItem(str(r_idx + 1))
            idx_item.setData(Qt.UserRole, row)
            self.coords_table.setItem(r_idx, col, idx_item)
            col += 1

            self.coords_table.setItem(r_idx, col, QTableWidgetItem(row["role"]))
            col += 1

            self.coords_table.setItem(r_idx, col, QTableWidgetItem(row["x_str"]))
            col += 1

            self.coords_table.setItem(r_idx, col, QTableWidgetItem(row["y_str"]))
            col += 1

            if has_z:
                self.coords_table.setItem(r_idx, col, QTableWidgetItem(row["z_str"]))
                col += 1
            if has_m:
                self.coords_table.setItem(r_idx, col, QTableWidgetItem(row["m_str"]))
                col += 1
            if show_metrics:
                self.coords_table.setItem(r_idx, col, QTableWidgetItem(row["dist_str"]))
                col += 1
                self.coords_table.setItem(r_idx, col, QTableWidgetItem(row["azimuth_dms"]))
                col += 1
                self.coords_table.setItem(r_idx, col, QTableWidgetItem(row["vertex_angle_dms"]))
                col += 1

        self.coords_table.resizeColumnsToContents()
        self.coords_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.coords_table.blockSignals(False)

        prec = self.spin_precision.value()
        self.lbl_selection_stats.setText(f"Выделено вершин: 0 | Сумма длин сегментов: {0:.{prec}f}")
        self.btn_copy_selected.setEnabled(False)

    def _on_coords_selection(self):
        self.vertex_marker.reset(QgsWkbTypes.PointGeometry)
        self.segment_highlight.reset(QgsWkbTypes.LineGeometry)

        if not self.is_inspector_active:
            return

        selected_rows = self.coords_table.selectionModel().selectedRows()
        prec = self.spin_precision.value()

        if not selected_rows:
            self.btn_copy_selected.setEnabled(False)
            self.lbl_selection_stats.setText(f"Выделено вершин: 0 | Сумма длин сегментов: {0:.{prec}f}")
            return

        self.btn_copy_selected.setEnabled(True)
        total_len = 0.0
        seg_geoms = []

        for model_idx in selected_rows:
            r = model_idx.row()
            item = self.coords_table.item(r, 0)
            if not item:
                continue
            row_data = item.data(Qt.UserRole)
            if not row_data:
                continue

            total_len += float(row_data.get("raw_seg_length", 0.0))
            pt = row_data.get("point")
            if pt:
                self.vertex_marker.addPoint(self._to_map_point(pt))

            out_seg = row_data.get("outgoing_seg_geom")
            if out_seg and not out_seg.isEmpty():
                map_seg = self._to_map_geometry(out_seg).convertToType(QgsWkbTypes.LineGeometry, False)
                if map_seg and not map_seg.isEmpty():
                    seg_geoms.append(map_seg)

        if seg_geoms:
            self.segment_highlight.setToGeometry(QgsGeometry.collectGeometry(seg_geoms), None)

        self.lbl_selection_stats.setText(
            f"Выделено вершин: {len(selected_rows)} | Сумма длин сегментов: {total_len:.{prec}f}"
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

    def _get_selected_table_points(self):
        pts = []
        if not self.coords_table.selectionModel():
            return pts
        for model_idx in sorted(self.coords_table.selectionModel().selectedRows(), key=lambda x: x.row()):
            item = self.coords_table.item(model_idx.row(), 0)
            if item:
                row_data = item.data(Qt.UserRole)
                if row_data and row_data.get("point"):
                    pts.append(row_data["point"])
        return pts

    def copy_selected_item(self):
        if not self.is_inspector_active:
            return
        pts = self._get_selected_table_points()
        if not pts and self.active_vertex_rows:
            pts = [r["point"] for r in self.active_vertex_rows if r.get("point")]

        text = self._format_points(pts, sep="\t")
        if text:
            QApplication.clipboard().setText(text)
            self.iface.messageBar().pushInfo("Инспектор геометрии", f"Скопировано координат: {len(pts)}")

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
                all_rows.extend(self._analyze_feature_geometry(feat, disp_geom, build_ui=False))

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
                    out = {}
                    for k in fieldnames:
                        val = row.get(k)
                                                out[k] = "" if (val is None or val == "—") else val
                    writer.writerow(out)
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

        export_keys = [
            "fid", "crs", "part", "ring", "segment", "segment_type",
            "vertex_index", "role", "x", "y", "z", "m",
            "segment_length", "azimuth_deg", "azimuth_dms",
            "vertex_angle_deg", "vertex_angle_dms",
            "arc_radius", "arc_center_x", "arc_center_y", "arc_length"
        ]

        for feat in features_to_export:
            if not feat.hasGeometry() or feat.geometry().isEmpty():
                continue

            disp_geom = self._get_display_geometry(feat.geometry())
            feat_rows = self._analyze_feature_geometry(feat, disp_geom, build_ui=False)

            linear_geom = disp_geom.convertToType(disp_geom.type(), False)
            if linear_geom.isEmpty():
                linear_geom = disp_geom

            geom_dict = json.loads(linear_geom.asJson(prec))

            arcs_summary = []
            seen_arcs = set()
            clean_rows = []

            for row in feat_rows:
                clean_row = {k: (None if row.get(k) == "—" else row.get(k)) for k in export_keys}
                clean_rows.append(clean_row)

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
                    "vertices_details": clean_rows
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
        pts = self._get_selected_table_points()
        if not pts:
            return

        menu = QMenu(self)
        act_tab = menu.addAction("Копировать координаты (X\\tY... для Excel) [Ctrl+C]")
        act_comma = menu.addAction("Копировать координаты (X, Y...)")
        act_wkt_pts = menu.addAction("Копировать как WKT-список")

        action = menu.exec_(self.coords_table.viewport().mapToGlobal(pos))
        if action == act_tab:
            QApplication.clipboard().setText(self._format_points(pts, sep="\t"))
            self.iface.messageBar().pushInfo("Инспектор геометрии", "Координаты скопированы (TSV)")
        elif action == act_comma:
            QApplication.clipboard().setText(self._format_points(pts, sep=", "))
            self.iface.messageBar().pushInfo("Инспектор геометрии", "Координаты скопированы (через запятую)")
        elif action == act_wkt_pts:
            QApplication.clipboard().setText(", ".join(self._format_points(pts, sep=" ").splitlines()))
            self.iface.messageBar().pushInfo("Инспектор геометрии", "Координаты скопированы в формате WKT")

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




