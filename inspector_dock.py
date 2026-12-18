        # 3. Контрастная подсветка выбранного объекта со вкладки «Связи»
        self.topo_sel_poly_hl = QgsRubberBand(self.canvas, QgsWkbTypes.PolygonGeometry)
        self.topo_sel_poly_hl.setColor(QColor(220, 0, 180, 60))
        self.topo_sel_poly_hl.setStrokeColor(QColor(220, 0, 180, 240))
        self.topo_sel_poly_hl.setWidth(4)

        self.topo_sel_line_hl = QgsRubberBand(self.canvas, QgsWkbTypes.LineGeometry)
        self.topo_sel_line_hl.setColor(QColor(220, 0, 180, 240))
        self.topo_sel_line_hl.setWidth(4)

        self.topo_sel_point_hl = QgsRubberBand(self.canvas, QgsWkbTypes.PointGeometry)
        self.topo_sel_point_hl.setColor(QColor(220, 0, 180, 250))
        self.topo_sel_point_hl.setIcon(QgsRubberBand.ICON_DIAMOND)
        self.topo_sel_point_hl.setIconSize(13)





        self.topo_tree.itemSelectionChanged.connect(self._on_topo_selection_changed)





    def _on_topo_selection_changed(self):
        self.topo_sel_poly_hl.reset(QgsWkbTypes.PolygonGeometry)
        self.topo_sel_line_hl.reset(QgsWkbTypes.LineGeometry)
        self.topo_sel_point_hl.reset(QgsWkbTypes.PointGeometry)

        if not self.is_inspector_active:
            return

        items = self.topo_tree.selectedItems()
        if not items:
            return

        map_crs = self.canvas.mapSettings().destinationCrs()
        poly_geoms, line_geoms, point_geoms = [], [], []

        for item in items:
            data = item.data(0, Qt.UserRole)
            if not data:
                continue
            layer = QgsProject.instance().mapLayer(data.get("layer_id"))
            fid = data.get("fid")
            if not isinstance(layer, QgsVectorLayer) or fid is None:
                continue
            feat = layer.getFeature(fid)
            if not feat.isValid() or not feat.hasGeometry() or feat.geometry().isEmpty():
                continue

            geom = QgsGeometry(feat.geometry())
            if layer.crs() != map_crs:
                tr = QgsCoordinateTransform(layer.crs(), map_crs, QgsProject.instance())
                geom.transform(tr)

            gtype = geom.type()
            if gtype == QgsWkbTypes.PolygonGeometry:
                poly_geoms.append(geom)
            elif gtype == QgsWkbTypes.LineGeometry:
                line_geoms.append(geom)
            elif gtype == QgsWkbTypes.PointGeometry:
                point_geoms.append(geom)

        if poly_geoms:
            self.topo_sel_poly_hl.setToGeometry(QgsGeometry.collectGeometry(poly_geoms), None)
        if line_geoms:
            self.topo_sel_line_hl.setToGeometry(QgsGeometry.collectGeometry(line_geoms), None)
        if point_geoms:
            self.topo_sel_point_hl.setToGeometry(QgsGeometry.collectGeometry(point_geoms), None)

    def clear_highlights(self):
        self.vertex_marker.reset(QgsWkbTypes.PointGeometry)
        self.part_highlight.reset(QgsWkbTypes.LineGeometry)
        self.segment_highlight.reset(QgsWkbTypes.LineGeometry)
        self.topo_poly_hl.reset(QgsWkbTypes.PolygonGeometry)
        self.topo_line_hl.reset(QgsWkbTypes.LineGeometry)
        self.topo_point_hl.reset(QgsWkbTypes.PointGeometry)
        self.topo_sel_poly_hl.reset(QgsWkbTypes.PolygonGeometry)
        self.topo_sel_line_hl.reset(QgsWkbTypes.LineGeometry)
        self.topo_sel_point_hl.reset(QgsWkbTypes.PointGeometry)

