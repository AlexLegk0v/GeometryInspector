    def _make_group_item(self, parent, texts):
        item = QTreeWidgetItem(parent, texts)
        font = item.font(0)
        font.setBold(True)
        item.setFont(0, font)
        return item


struct_root = self._make_group_item(self.tree, ["Вся геометрия", f"Частей: {abs_geom.partCount()}"])

part_item = self._make_group_item(struct_root, [f"Часть #{p_idx + 1}", f"Контуров: {ring_count}"]) if build_ui else None

ring_item = self._make_group_item(part_item, [ring_label, f"Вершин: {v_count}"]) if build_ui else None

arc_item = seg_item if arc_count == 1 else self._make_group_item(seg_item, [f"Дуга #{a_idx + 1}", detail_txt])

seg_item = self._make_group_item(parent_item, [title, f"Дуг: {arc_count}, Вершин: {num_pts}"]) if build_ui else None
arc_item = seg_item if arc_count == 1 else self._make_group_item(seg_item, [f"Дуга #{a_idx + 1}", detail_txt])

            seg_item = self._make_group_item(
                parent_item,
                [f"Сегмент #{seg_num}: Линия", f"L={seg_geom.length():.{prec}f}, Вершин: {num_pts}"]
            ) if build_ui else None
