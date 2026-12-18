        self.chk_topo = QCheckBox("Связи")
        self.chk_topo.setChecked(False)
        self.chk_topo.setToolTip("Искать и подсвечивать топологически связанные объекты в пределах допуска")
        self.chk_topo.toggled.connect(self._on_topo_toggled)
        settings_bar.addWidget(self.chk_topo)

        settings_bar.addWidget(QLabel("Допуск:"))
        self.spin_tolerance = QDoubleSpinBox()
        self.spin_tolerance.setRange(0.0, 10000.0)
        self.spin_tolerance.setDecimals(4)
        self.spin_tolerance.setSingleStep(0.01)
        self.spin_tolerance.setValue(0.01)
        self.spin_tolerance.setEnabled(False)
        self.spin_tolerance.setToolTip("Допуск поиска топологических связей в единицах карты")
        self.spin_tolerance.valueChanged.connect(self._on_tree_selection)
        settings_bar.addWidget(self.spin_tolerance)




    def _on_topo_toggled(self, checked: bool):
        self.spin_tolerance.setEnabled(checked)
        self.tabs.setTabVisible(1, checked)
        if not checked and self.tabs.currentIndex() == 1:
            self.tabs.setCurrentIndex(0)
        self._on_tree_selection()

    


    def _highlight_connected_features(self, map_pts) -> int:
        if not self.chk_topo.isChecked():
            return 0
        tol = self.spin_tolerance.value()
        if tol <= 0:
            return 0




        self.tab_topo = QWidget()
        topo_layout = QVBoxLayout(self.tab_topo)
        topo_layout.setContentsMargins(2, 2, 2, 2)

        self.topo_tree = QTreeWidget()
        self.topo_tree.setColumnCount(4)
        self.topo_tree.setHeaderLabels(["Слой / Объект", "FID", "Тип геометрии", "Расстояние"])
        self.topo_tree.setAlternatingRowColors(True)
        self.topo_tree.setUniformRowHeights(True)
        self.topo_tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.topo_tree.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.topo_tree.header().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.topo_tree.header().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.topo_tree.itemSelectionChanged.connect(self._on_topo_selection_changed)
        self.topo_tree.itemDoubleClicked.connect(self._on_topo_item_double_clicked)
        self.topo_tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.topo_tree.customContextMenuRequested.connect(self._on_topo_context_menu)
        topo_layout.addWidget(self.topo_tree)

        self.lbl_topo_hint = QLabel("Выберите вершину на первой вкладке для поиска смежных объектов (двойной клик — перейти)")
        self.lbl_topo_hint.setStyleSheet("color: #555; font-size: 11px;")
        topo_layout.addWidget(self.lbl_topo_hint)

        self.tabs.addTab(self.tab_topo, "Связи (0)")
        self.tabs.setTabVisible(1, False)



