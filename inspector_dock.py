        self.tree = QTreeWidget()
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.itemSelectionChanged.connect(self._on_tree_selection)
        self.tree.itemDoubleClicked.connect(self._on_tree_item_double_clicked)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._on_context_menu)

    def _on_tree_item_double_clicked(self, item, column):
        if not self.is_inspector_active or not item:
            return
        data = item.data(0, Qt.UserRole)
        if not data:
            return

        if data.get("type") == "vertex":
            pts = data.get("points", [])
            if pts:
                map_pt = self._to_map_point(pts[0])
                self.canvas.setCenter(map_pt)
                if self.canvas.scale() > 500:
                    self.canvas.zoomScale(500)
                else:
                    self.canvas.zoomByFactor(0.5)
                self.canvas.refresh()
        elif data.get("type") == "group":
            h_geom = data.get("highlight_geom")
            if h_geom and not h_geom.isEmpty():
                map_geom = self._to_map_geometry(h_geom)
                rect = map_geom.boundingBox()
                if not rect.isEmpty():
                    rect.scale(1.2)
                    self.canvas.setExtent(rect)
                    self.canvas.refresh()
