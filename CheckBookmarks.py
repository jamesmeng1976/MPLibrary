import sys
import requests
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
                               QHBoxLayout, QPushButton, QFileDialog, QTableWidget,
                               QTableWidgetItem, QProgressBar, QPlainTextEdit,
                               QLabel, QHeaderView, QMessageBox, QAbstractItemView)
from PySide6.QtCore import Qt, QThread, Signal, Slot, QEvent
from PySide6.QtGui import QDesktopServices, QKeyEvent


# ==========================================================
# 自定义表格控件：支持快捷键删除
# ==========================================================
class SafeTableWidget(QTableWidget):
    # 定义自定义信号，通知主界面执行删除逻辑
    delete_pressed = Signal()

    def __init__(self, rows, cols):
        super().__init__(rows, cols)
        # 设置选中行为：选中整行
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        # 设置选中模式：支持多选 (Ctrl/Shift)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        # 开启交替行颜色
        self.setAlternatingRowColors(True)

    def keyPressEvent(self, event: QKeyEvent):
        # 捕获 Del 键
        if event.key() == Qt.Key_Delete:
            self.delete_pressed.emit()
        else:
            super().keyPressEvent(event)


# ==========================================================
# 后台扫描线程
# ==========================================================
class CheckWorker(QThread):
    progress_update = Signal(int)
    log_update = Signal(str)
    result_ready = Signal(dict)  # 传递包含标签对象的字典
    finished_signal = Signal(int)

    def __init__(self, bookmark_tags, max_workers=20):
        super().__init__()
        self.bookmark_tags = bookmark_tags
        self.max_workers = max_workers
        self.is_running = True

    def run(self):
        total = len(self.bookmark_tags)
        invalid_count = 0

        # 使用线程池并发请求
        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            # 将 tag 对象直接传递给任务
            futures = {executor.submit(self.check_url, tag): tag for tag in self.bookmark_tags}

            for i, future in enumerate(futures):
                if not self.is_running:
                    break

                res = future.result()
                if res:
                    invalid_count += 1
                    self.result_ready.emit(res)

                self.progress_update.emit(int(((i + 1) / total) * 100))

        self.finished_signal.emit(invalid_count)

    def check_url(self, tag):
        url = tag.get('href')
        name = tag.get_text().strip()[:60]
        if not url or not url.startswith('http'):
            return None

        # 模拟更完整的浏览器头
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,webp,image/apng,*/*;q=0.8',
            'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
            'Cache-Control': 'no-cache',
            'Pragma': 'no-cache',
        }

        try:
            # --- 第一步：尝试 HEAD 请求 (极速) ---
            response = requests.head(url, timeout=5, headers=headers, allow_redirects=True, verify=False)

            # 如果状态码异常，进入第二步：二次确认
            if response.status_code >= 400:
                # --- 第二步：尝试 GET 请求 (更像真实访问) ---
                # 使用 stream=True 目的是只下载响应头，不下载巨大的 HTML 正文，兼顾效率和准确度
                response = requests.get(url, timeout=7, headers=headers, allow_redirects=True, verify=False,
                                        stream=True)

            if response.status_code >= 400:
                return {
                    "tag_obj": tag,
                    "name": name,
                    "url": url,
                    "status": str(response.status_code)
                }

        except Exception as e:
            # 捕获所有连接错误（超时、DNS解析失败等）
            return {"tag_obj": tag, "name": name, "url": url, "status": "Connect Error"}

        return None

    def stop(self):
        self.is_running = False


# ==========================================================
# 主窗口逻辑
# ==========================================================
class BookmarkProManager(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Chrome 书签清理专家 V3 (James Meng 版)")
        self.resize(1200, 850)
        self.soup = None
        self.init_ui()

    def init_ui(self):
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        layout = QVBoxLayout(central_widget)

        # 顶部操作栏
        btn_layout = QHBoxLayout()
        self.btn_import = QPushButton("📁 1. 导入书签 (HTML)")
        self.btn_scan = QPushButton("🔍 2. 扫描失效链接")
        self.btn_save = QPushButton("💾 3. 导出已清理书签")

        self.btn_scan.setEnabled(False)
        self.btn_save.setEnabled(False)

        btn_layout.addWidget(self.btn_import)
        btn_layout.addWidget(self.btn_scan)
        btn_layout.addWidget(self.btn_save)
        layout.addLayout(btn_layout)

        # 进度条
        self.progress_bar = QProgressBar()
        layout.addWidget(self.progress_bar)

        # 使用自定义的表格
        self.table = SafeTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["名称 (点击预览)", "URL", "响应状态", "操作指导"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)

        # 信号绑定
        self.table.cellClicked.connect(self.on_cell_clicked)
        self.table.delete_pressed.connect(self.delete_selected_rows)
        layout.addWidget(self.table)

        # 底部提示与日志
        hint_label = QLabel("💡 提示：点击[名称]可打开预览。选中一行或多行按 [Delete] 键可直接删除。")
        hint_label.setStyleSheet("color: #666; font-style: italic;")
        layout.addWidget(hint_label)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(100)
        self.log_view.setStyleSheet("background-color: #1e1e1e; color: #00ff00; font-family: 'Consolas';")
        layout.addWidget(self.log_view)

        # 按钮槽函数
        self.btn_import.clicked.connect(self.import_html)
        self.btn_scan.clicked.connect(self.start_scan)
        self.btn_save.clicked.connect(self.save_html)

    def import_html(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择 Chrome 书签文件", "", "HTML Files (*.html)")
        if path:
            with open(path, 'r', encoding='utf-8') as f:
                self.soup = BeautifulSoup(f.read(), 'html.parser')

            self.btn_scan.setEnabled(True)
            self.log_view.appendPlainText(f"成功导入书签，待处理链接: {len(self.soup.find_all('a'))}")

    def start_scan(self):
        self.table.setRowCount(0)
        self.btn_scan.setEnabled(False)
        self.btn_save.setEnabled(False)

        tags = self.soup.find_all('a')
        self.worker = CheckWorker(tags)
        self.worker.progress_update.connect(lambda v: self.progress_bar.setValue(v))
        self.worker.result_ready.connect(self.append_table_row)
        self.worker.finished_signal.connect(self.on_scan_finished)
        self.worker.start()

    @Slot(dict)
    def append_table_row(self, data):
        row = self.table.rowCount()
        self.table.insertRow(row)

        # 1. 名称 (存储 tag 对象引用在 UserRole 中)
        name_item = QTableWidgetItem(data['name'])
        name_item.setData(Qt.UserRole, data['tag_obj'])  # 关键：绑定对象
        name_item.setForeground(Qt.blue)
        font = name_item.font()
        font.setUnderline(True)
        name_item.setFont(font)
        self.table.setItem(row, 0, name_item)

        # 2. URL / 3. 状态
        self.table.setItem(row, 1, QTableWidgetItem(data['url']))
        status_item = QTableWidgetItem(data['status'])
        status_item.setTextAlignment(Qt.AlignCenter)
        self.table.setItem(row, 2, status_item)

        self.table.setItem(row, 3, QTableWidgetItem("选中并按 Del 删除"))

    def on_cell_clicked(self, row, col):
        if col == 0:
            url = self.table.item(row, 1).text()
            QDesktopServices.openUrl(url)
            self.log_view.appendPlainText(f"预览访问: {url}")

    @Slot()
    def delete_selected_rows(self):
        selected_items = self.table.selectedItems()
        if not selected_items:
            return

        # 获取所有选中的行号并去重
        rows = sorted(list(set(item.row() for item in selected_items)), reverse=True)

        count = len(rows)
        reply = QMessageBox.question(self, '确认删除',
                                     f'确定要删除选中的 {count} 条书签吗？\n(这会同时从内存模型中移除它们)',
                                     QMessageBox.Yes | QMessageBox.No)

        if reply == QMessageBox.Yes:
            for row in rows:
                # 从第一列取出绑定的 tag 对象
                tag_obj = self.table.item(row, 0).data(Qt.UserRole)

                # 物理删除：从 BeautifulSoup 树中移除对应的 DT 标签
                parent = tag_obj.find_parent('dt')
                if parent:
                    parent.decompose()
                else:
                    tag_obj.decompose()

                # 界面删除
                self.table.removeRow(row)

            self.log_view.appendPlainText(f"已成功删除 {count} 条异常链接。")
            self.btn_save.setEnabled(True)

    def on_scan_finished(self, count):
        self.btn_scan.setEnabled(True)
        self.btn_save.setEnabled(True)
        self.log_view.appendPlainText(f"扫描完成，发现 {count} 个潜在失效链接。")

    def save_html(self):
        save_path, _ = QFileDialog.getSaveFileName(self, "保存清理后的书签", "bookmarks_cleaned.html",
                                                   "HTML Files (*.html)")
        if save_path:
            # 保持 Chrome 标准头部
            header = '<!DOCTYPE NETSCAPE-Bookmark-file-1>\n' \
                     '<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">\n' \
                     '<TITLE>Bookmarks</TITLE>\n<H1>Bookmarks</H1>\n'

            # BeautifulSoup 自动处理了 decompose 后的结构
            body = self.soup.decode()

            try:
                with open(save_path, 'w', encoding='utf-8') as f:
                    f.write(header + body)
                QMessageBox.information(self, "完成", "清理后的书签已导出，请重新导入 Chrome 即可。")
            except Exception as e:
                QMessageBox.critical(self, "错误", f"保存失败: {str(e)}")


if __name__ == "__main__":
    app = QApplication(sys.argv)
    # 稍微调整表格样式，方便工控大屏操作
    app.setStyleSheet("QTableWidget { font-size: 14px; } QTableWidget::item { padding: 8px; }")
    window = BookmarkProManager()
    window.show()
    sys.exit(app.exec())