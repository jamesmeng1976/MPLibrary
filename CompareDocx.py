import sys
import docx
from docx.table import Table
from docx.text.paragraph import Paragraph
from difflib import SequenceMatcher
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
                               QHBoxLayout, QPushButton, QFileDialog, QLabel,
                               QScrollArea, QTableWidget, QTableWidgetItem, QFrame)
from PySide6.QtGui import QColor
from PySide6.QtCore import Qt


class WordGridDiff(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Word 单元格级对比工具 - James Meng 版")
        self.resize(1400, 900)

        self.file1_path = ""
        self.file2_path = ""

        # 配色方案
        self.CLR_MOD = "#FFF5B1"  # 修改 (黄)
        self.CLR_DEL = "#FFDCE0"  # 删除 (红)
        self.CLR_INS = "#CDFFD8"  # 新增 (绿)
        self.CLR_NONE = "#F9F9F9"  # 占位背景

        self.init_ui()

    def init_ui(self):
        main_widget = QWidget()
        self.setCentralWidget(main_widget)
        outer_layout = QVBoxLayout(main_widget)

        # 顶部工具栏
        btn_layout = QHBoxLayout()
        self.btn_a = QPushButton("1. 选择原文档 (A)")
        self.btn_a.clicked.connect(lambda: self.select_file(1))
        self.btn_b = QPushButton("2. 选择修改后文档 (B)")
        self.btn_b.clicked.connect(lambda: self.select_file(2))
        self.compare_btn = QPushButton("开始深度对比")
        self.compare_btn.setStyleSheet("""
            QPushButton { background-color: #0078d4; color: white; font-weight: bold; height: 35px; border-radius: 4px; }
            QPushButton:hover { background-color: #005a9e; }
        """)
        self.compare_btn.clicked.connect(self.run_comparison)

        btn_layout.addWidget(self.btn_a)
        btn_layout.addWidget(self.btn_b)
        btn_layout.addWidget(self.compare_btn)
        outer_layout.addLayout(btn_layout)

        # 对比显示区域
        display_layout = QHBoxLayout()

        # 左侧滚动区
        self.left_scroll = QScrollArea()
        self.left_container = QWidget()
        self.left_layout = QVBoxLayout(self.left_container)
        self.left_layout.setAlignment(Qt.AlignTop)
        self.left_scroll.setWidget(self.left_container)
        self.left_scroll.setWidgetResizable(True)

        # 右侧滚动区
        self.right_scroll = QScrollArea()
        self.right_container = QWidget()
        self.right_layout = QVBoxLayout(self.right_container)
        self.right_layout.setAlignment(Qt.AlignTop)
        self.right_scroll.setWidget(self.right_container)
        self.right_scroll.setWidgetResizable(True)

        # 同步滚动
        self.left_scroll.verticalScrollBar().valueChanged.connect(self.right_scroll.verticalScrollBar().setValue)
        self.right_scroll.verticalScrollBar().valueChanged.connect(self.left_scroll.verticalScrollBar().setValue)

        display_layout.addWidget(self.left_scroll)
        display_layout.addWidget(self.right_scroll)
        outer_layout.addLayout(display_layout)

    def select_file(self, index):
        path, _ = QFileDialog.getOpenFileName(self, "选择 Word 文件", "", "Word (*.docx)")
        if path:
            if index == 1:
                self.file1_path = path
                self.btn_a.setText(f"A: {path.split('/')[-1]}")
            else:
                self.file2_path = path
                self.btn_b.setText(f"B: {path.split('/')[-1]}")

    def get_blocks(self, path):
        """解析 Word，返回块对象列表"""
        doc = docx.Document(path)
        blocks = []
        # 注意：这里使用了 docx 的内部对象判断，兼容性较好
        for block in doc.element.body.iterchildren():
            if isinstance(block, docx.oxml.text.paragraph.CT_P):
                text = Paragraph(block, doc).text.strip()
                if text: blocks.append({"type": "p", "data": text})
            elif isinstance(block, docx.oxml.table.CT_Tbl):
                table = Table(block, doc)
                grid = [[cell.text.strip() for cell in row.cells] for row in table.rows]
                blocks.append({"type": "t", "data": grid})
        return blocks

    def create_table_widget(self, data, diff_matrix=None, bg_color=None):
        """创建表格组件，解决内容压缩和对齐问题"""
        if not data: return QFrame()
        rows = len(data)
        cols = len(data[0]) if rows > 0 else 0

        table = QTableWidget(rows, cols)
        table.horizontalHeader().setVisible(False)
        table.verticalHeader().setVisible(False)

        # --- 核心修复：防止内容压缩 ---
        table.setWordWrap(True)  # 允许自动换行
        table.setTextElideMode(Qt.ElideNone)  # 禁用省略号，强制显示所有文字
        table.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)  # 禁用表格内部滚动条
        table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        for r in range(rows):
            for c in range(cols):
                item = QTableWidgetItem(data[r][c])
                # 设置单元格对齐方式
                item.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)

                if diff_matrix and r < len(diff_matrix) and c < len(diff_matrix[0]):
                    if diff_matrix[r][c]:
                        item.setBackground(QColor(diff_matrix[r][c]))
                elif bg_color:
                    item.setBackground(QColor(bg_color))
                table.setItem(r, c, item)

        # --- 自动调整布局 ---
        # 1. 先让列宽自适应内容
        table.resizeColumnsToContents()
        # 2. 再让行高根据换行后的内容自适应
        table.resizeRowsToContents()

        # --- 动态计算表格总高度 ---
        # 计算所有行高之和，确保表格在界面上完整展开
        total_height = 0
        for r in range(rows):
            total_height += table.rowHeight(r)

        # 加上边框微调值，限制最大高度防止单个表格占满全屏
        table.setFixedHeight(min(total_height + 5, 600))

        # 如果表格太宽，允许横向伸展
        table.setMinimumWidth(sum([table.columnWidth(i) for i in range(cols)]) + 20)

        return table

    def compare_tables(self, grid1, grid2):
        """核心：比对两个表格，标记差异坐标"""
        r1, r2 = len(grid1), len(grid2)
        c1 = len(grid1[0]) if r1 > 0 else 0
        c2 = len(grid2[0]) if r2 > 0 else 0

        m1 = [[None for _ in range(c1)] for _ in range(r1)]
        m2 = [[None for _ in range(c2)] for _ in range(r2)]

        for r in range(max(r1, r2)):
            for c in range(max(c1, c2)):
                v1 = grid1[r][c] if r < r1 and c < c1 else None
                v2 = grid2[r][c] if r < r2 and c < c2 else None

                if v1 != v2:
                    if v1 is not None and v2 is not None:
                        m1[r][c] = m2[r][c] = self.CLR_MOD
                    elif v1 is not None:
                        m1[r][c] = self.CLR_DEL
                    elif v2 is not None:
                        m2[r][c] = self.CLR_INS
        return m1, m2

    def add_placeholder(self, layout, height=35):
        """添加占位块，确保视觉对齐"""
        frame = QFrame()
        frame.setMinimumHeight(height)
        frame.setStyleSheet(f"background-color: {self.CLR_NONE}; border: 1px dashed #ddd; border-radius: 4px;")
        layout.addWidget(frame)

    def run_comparison(self):
        if not self.file1_path or not self.file2_path: return

        # 清除布局中的旧组件
        for layout in [self.left_layout, self.right_layout]:
            while layout.count():
                child = layout.takeAt(0)
                if child.widget(): child.widget().deleteLater()

        blocks1 = self.get_blocks(self.file1_path)
        blocks2 = self.get_blocks(self.file2_path)

        # 序列化块内容用于序列比对
        keys1 = [f"{b['type']}_{str(b['data'])}" for b in blocks1]
        keys2 = [f"{b['type']}_{str(b['data'])}" for b in blocks2]

        matcher = SequenceMatcher(None, keys1, keys2)

        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            # 相同内容
            if tag == 'equal':
                for idx_a, idx_b in zip(range(i1, i2), range(j1, j2)):
                    b1, b2 = blocks1[idx_a], blocks2[idx_b]
                    if b1['type'] == 'p':
                        self.left_layout.addWidget(QLabel(b1['data']))
                        self.right_layout.addWidget(QLabel(b2['data']))
                    else:
                        self.left_layout.addWidget(self.create_table_widget(b1['data']))
                        self.right_layout.addWidget(self.create_table_widget(b2['data']))

            # 修改内容
            elif tag == 'replace':
                max_range = max(i2 - i1, j2 - j1)
                for k in range(max_range):
                    idx_a = i1 + k
                    idx_b = j1 + k

                    # A 侧渲染
                    if idx_a < i2:
                        b1 = blocks1[idx_a]
                        # 检查 B 侧是否有可对应的块进行精细比对
                        if idx_b < j2 and b1['type'] == 't' and blocks2[idx_b]['type'] == 't':
                            m1, m2 = self.compare_tables(b1['data'], blocks2[idx_b]['data'])
                            self.left_layout.addWidget(self.create_table_widget(b1['data'], m1))
                            self.right_layout.addWidget(self.create_table_widget(blocks2[idx_b]['data'], m2))
                        else:
                            # 块类型不匹配或 B 侧已空，作为修改/删除处理
                            w = QLabel(str(b1['data'])) if b1['type'] == 'p' else self.create_table_widget(b1['data'],
                                                                                                           bg_color=self.CLR_MOD)
                            w.setStyleSheet(f"background-color: {self.CLR_MOD}; border: 1px solid #e6db55;")
                            self.left_layout.addWidget(w)
                            if idx_b >= j2: self.add_placeholder(self.right_layout)

                    # B 侧渲染 (处理 A 侧已耗尽或块类型错位的情况)
                    if idx_b < j2:
                        # 只有当刚才没有在“精细比对”中渲染过 B 侧时，才独立渲染
                        if idx_a >= i2 or (blocks1[idx_a]['type'] != blocks2[idx_b]['type']):
                            b2 = blocks2[idx_b]
                            w = QLabel(str(b2['data'])) if b2['type'] == 'p' else self.create_table_widget(b2['data'],
                                                                                                           bg_color=self.CLR_MOD)
                            w.setStyleSheet(f"background-color: {self.CLR_MOD}; border: 1px solid #e6db55;")
                            self.right_layout.addWidget(w)
                            if idx_a >= i2: self.add_placeholder(self.left_layout)

            # 删除内容
            elif tag == 'delete':
                for idx in range(i1, i2):
                    b = blocks1[idx]
                    w = QLabel(b['data']) if b['type'] == 'p' else self.create_table_widget(b['data'],
                                                                                            bg_color=self.CLR_DEL)
                    w.setStyleSheet(f"background-color: {self.CLR_DEL}")
                    self.left_layout.addWidget(w)
                    self.add_placeholder(self.right_layout)

            # 新增内容
            elif tag == 'insert':
                for idx in range(j1, j2):
                    b = blocks2[idx]
                    w = QLabel(b['data']) if b['type'] == 'p' else self.create_table_widget(b['data'],
                                                                                            bg_color=self.CLR_INS)
                    w.setStyleSheet(f"background-color: {self.CLR_INS}")
                    self.right_layout.addWidget(w)
                    self.add_placeholder(self.left_layout)

        # 底部填充，防止最后一个组件拉伸过大
        self.left_layout.addStretch()
        self.right_layout.addStretch()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = WordGridDiff()
    window.show()
    sys.exit(app.exec())