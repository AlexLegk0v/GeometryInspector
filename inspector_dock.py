from qgis.PyQt.QtCore import Qt, pyqtSignal, QTimer

        self.topo_timer = QTimer(self)
        self.topo_timer.setSingleShot(True)
        self.topo_timer.setInterval(120)
        self.topo_timer.timeout.connect(self._run_delayed_topo_check)
        self._pending_topo_pts = []


        # В конце метода _on_tree_selection вместо прямого вызова _highlight_connected_features:
        self.topo_timer.stop()
        self._pending_topo_pts = selected_map_pts
        if selected_map_pts and self.chk_topo.isChecked():
            self.tabs.setTabText(1, "Связи (...)")
            self.topo_timer.start()
        else:
            self.tabs.setTabText(1, "Связи (0)")

        self.lbl_selection_stats.setText(
            f"Выделено элементов: {len(items)} | Сумма длин сегментов: {total_selected_length:.{prec}f}"
        )

    def _run_delayed_topo_check(self):
        if not self.is_inspector_active or not self._pending_topo_pts:
            return
        count = self._highlight_connected_features(self._pending_topo_pts)
        self.tabs.setTabText(1, f"Связи ({count})")

    def _highlight_connected_features(self, map_pts) -> int:
        if not self.chk_topo.isChecked():
            return 0
        tol = self.spin_tolerance.value()
        if tol <= 0:
            return 0

        prec = self.spin_precision.value()
        map_crs = self.canvas.mapSettings().destinationCrs()
        current_scale = self.canvas.scale()
        ctx_layer = self._get_active_context_layer()
        curr_fid = self.current_feature.id() if self.current_feature else None

        poly_geoms, line_geoms, point_geoms = [], [], []
        found_count = 0

        for layer in self.canvas.layers():
            # 1. Пропускаем не-векторные, невалидные, непространственные и скрытые по масштабу слои
            if (
                not isinstance(layer, QgsVectorLayer)
                or not layer.isValid()
                or not layer.isSpatial()
                or not layer.isInScaleRange(current_scale)
            ):
                continue

            layer_crs = layer.crs()
            need_transform = (layer_crs != map_crs)
            to_layer_tr = QgsCoordinateTransform(map_crs, layer_crs, QgsProject.instance()) if need_transform else None
            to_map_tr = QgsCoordinateTransform(layer_crs, map_crs, QgsProject.instance()) if need_transform else None

            # 2. Переводим искомые точки и допуск в СК проверяемого слоя ОДИН раз
            layer_pt_geoms = []
            layer_tol = tol
            search_rect = QgsRectangle()

            for mp in map_pts:
                r_map = QgsRectangle(mp.x() - tol, mp.y() - tol, mp.x() + tol, mp.y() + tol)
                if need_transform:
                    lp = to_layer_tr.transform(mp)
                    r_lyr = to_layer_tr.transformBoundingBox(r_map)
                    layer_pt_geoms.append(QgsGeometry.fromPointXY(lp))
                    # Адаптируем допуск под СК слоя по ширине трансформированного окна
                    layer_tol = max(r_lyr.width(), r_lyr.height()) * 0.5
                else:
                    r_lyr = r_map
                    layer_pt_geoms.append(QgsGeometry.fromPointXY(mp))
                search_rect.combineExtentWith(r_lyr)

            # Быстрая отсечка по общему экстенту слоя
            if not layer.extent().intersects(search_rect):
                continue

            # 3. Запрашиваем только геометрию (NoAttributes) в пределах BBox
            req = (
                QgsFeatureRequest()
                .setFilterRect(search_rect)
                .setFlags(QgsFeatureRequest.NoAttributes | QgsFeatureRequest.ExactIntersect)
            )

            layer_items = []
            for feat in layer.getFeatures(req):
                if ctx_layer and layer.id() == ctx_layer.id() and feat.id() == curr_fid:
                    continue
                if not feat.hasGeometry():
                    continue

                raw_geom = feat.geometry()
                if raw_geom.isEmpty():
                    continue

                # Считаем расстояние в нативной СК слоя без лишних трансформаций
                min_dist = min(raw_geom.distance(lpg) for lpg in layer_pt_geoms)
                if min_dist > layer_tol:
                    continue

                found_count += 1
                # Перепроецируем для зелёной подсветки только реально совпавшие объекты
                f_geom_map = QgsGeometry(raw_geom)
                if need_transform:
                    f_geom_map.transform(to_map_tr)

                gtype = f_geom_map.type()
                if gtype == QgsWkbTypes.PolygonGeometry:
                    poly_geoms.append(f_geom_map)
                elif gtype == QgsWkbTypes.LineGeometry:
                    line_geoms.append(f_geom_map)
                elif gtype == QgsWkbTypes.PointGeometry:
                    point_geoms.append(f_geom_map)

                # Для отображения расстояния приводим к единицам карты
                disp_dist = min(f_geom_map.distance(QgsGeometry.fromPointXY(mp)) for mp in map_pts) if need_transform else min_dist
                layer_items.append((feat.id(), raw_geom.wkbType(), disp_dist))

            if layer_items:
                lyr_node = self._make_group_item(self.topo_tree, [layer.name(), f"{len(layer_items)} шт.", "", ""])
                for fid, wkb_t, dist_val in sorted(layer_items, key=lambda x: x[0]):
                    wkb_str = QgsWkbTypes.displayString(wkb_t)
                    f_item = QTreeWidgetItem(lyr_node, [f"Объект #{fid}", str(fid), wkb_str, f"{dist_val:.{prec}f}"])
                    f_item.setData(0, Qt.UserRole, {"layer_id": layer.id(), "fid": fid})
                lyr_node.setExpanded(True)

        if poly_geoms:
            self.topo_poly_hl.setToGeometry(QgsGeometry.collectGeometry(poly_geoms), None)
        if line_geoms:
            self.topo_line_hl.setToGeometry(QgsGeometry.collectGeometry(line_geoms), None)
        if point_geoms:
            self.topo_point_hl.setToGeometry(QgsGeometry.collectGeometry(point_geoms), None)

        return found_count
