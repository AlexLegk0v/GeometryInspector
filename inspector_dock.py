    def _on_tree_selection(self):
        # Сбрасываем только точку, исходящий сегмент и прошлые связи (синий контур пока не трогаем)
        self.vertex_marker.reset(QgsWkbTypes.PointGeometry)
        self.segment_highlight.reset(QgsWkbTypes.LineGeometry)
        self._clear_topo_highlights()
        self.topo_tree.clear()

        ctx_layer = self._get_active_context_layer()
        if not self.is_inspector_active:
            self.part_highlight.reset(QgsWkbTypes.LineGeometry)
            self._last_group_wkb = None
            return

        items = self.tree.selectedItems()
        prec = self.spin_precision.value()
        if not items or not ctx_layer:
            self.part_highlight.reset(QgsWkbTypes.LineGeometry)
            self._last_group_wkb = None
            self.btn_copy_selected.setEnabled(False)
            self.lbl_selection_stats.setText(f"Выделено элементов: 0 | Сумма длин сегментов: {0:.{prec}f}")
            return

        # ... (остальной сбор group_geoms, seg_geoms, selected_map_pts без изменений) ...

        # Обновляем синий контур (part_highlight) ТОЛЬКО если он реально изменился
        if group_geoms:
            combined_group = QgsGeometry.collectGeometry(group_geoms)
            new_wkb = combined_group.asWkb()
            if new_wkb != getattr(self, "_last_group_wkb", None):
                self.part_highlight.setToGeometry(combined_group, None)
                self._last_group_wkb = new_wkb
        else:
            if getattr(self, "_last_group_wkb", None) is not None:
                self.part_highlight.reset(QgsWkbTypes.LineGeometry)
                self._last_group_wkb = None

        if seg_geoms:
            self.segment_highlight.setToGeometry(QgsGeometry.collectGeometry(seg_geoms), None)



        self.topo_tree.setUpdatesEnabled(False)
        try:
            for layer in self.canvas.layers():
                if found_count >= 100:
                    break
                # ... (код проверки слоя и поиска объектов) ...
                for feat in layer.getFeatures(req):
                    if found_count >= 100:
                        break
                    # ... (код добавления совпадения) ...
        finally:
            self.topo_tree.setUpdatesEnabled(True)
