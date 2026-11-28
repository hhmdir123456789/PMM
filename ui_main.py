"""PMM 个人记忆体 —— PySide6 主界面（DeepSeek / Harness 三栏风格）"""
from __future__ import annotations

import argparse
import html
import json
import os
import sys
from datetime import date
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices, QFont, QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFileDialog, QHBoxLayout, QHeaderView, QInputDialog,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
    QMessageBox, QPushButton, QSplitter, QStackedWidget, QTableWidget,
    QTableWidgetItem, QTextBrowser, QTextEdit, QVBoxLayout, QWidget,
)

from api import (
    api_add_authorization, api_add_memory,
    api_ability_catalog, api_agent_plan, api_agent_run,
    api_bionic_run, api_eternity_report_text,
    api_attach_media, api_create_replica, api_design_agent,
    api_ensure_agent_design, api_expire_authorizations,
    api_find_expired_authorizations, api_get_identity_instance,
    api_list_authorizations, api_list_carriers, api_list_media,
    api_list_memories, api_list_persons, api_latest_successful_migration,
    api_migrate, api_remove_media, api_revoke_authorization,
    api_rollback_migration, api_run_continuity_test, api_update_memory,
    api_verify_authorization, api_verify_media, api_verify_replica,
    api_knowledge_grow, api_knowledge_list, api_knowledge_search,
    api_agent_pack, api_agent_pack_inspect, api_agent_pack_install,
    api_agent_pack_list, api_agent_pack_mark, api_agent_pack_registry,
    api_agent_pack_remove,
    api_list_agent_sessions, api_get_agent_session,
)
from audit import tail, verify_chain
from db import db_path, get_conn, init_db
from legacy import VALID_DOC_TYPES
from migration import VALID_REPLICA_TYPE
from backup_utils import create_backup
import auth_utils
import signals as signal_bus
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
from PySide6.QtCore import QUrl
import os
from tts_engine import generate_voice
MEMORY_TYPES = ("episodic", "semantic", "procedural", "emotional", "value")
DOC_TYPE_CN = {
    "pre_death": "生前预嘱", "will": "遗嘱",
    "ethics_review": "伦理审查", "resource_agreement": "资源协议",
}
STATUS_CN = {
    "active": "生效中", "revoked": "已撤销", "expired": "已到期",
    "normal": "正常", "corrupted": "已损坏",
    "running": "运行中", "sealed": "已封存", "memorial": "纪念中",
    "defining": "定义中", "terminated": "已终止",
    "healthy": "健康", "degraded": "降级", "offline": "离线",
}


def _brief(value, n: int = 180) -> str:
    s = json.dumps(value, ensure_ascii=False, default=str)
    return s if len(s) <= n else s[:n] + "…"


DARK_QSS = """
QMainWindow, QDialog { background-color: #0E1117; color: #E6E9EF; }
QWidget { color: #E6E9EF; }
QMainWindow::separator { background: #1F2633; width: 1px; }
QSplitter::handle { background-color: #1F2633; }
QSplitter::handle:hover { background-color: #3A4760; }

/* 三栏 */
#rail { background: #10141B; border-right: 1px solid #1F2633; }
#inspector { background: #10141B; border-left: 1px solid #1F2633; }
#brand { font-size: 20px; font-weight: 600; color: #FFFFFF; }
#subtle { color: #6B7587; font-size: 11px; }
#sectionLabel { color: #6B7587; font-size: 10px; letter-spacing: 1px; }
#pageTitle { font-size: 15px; font-weight: 600; color: #FFFFFF; }
#inspectorTitle { font-size: 13px; font-weight: 600; color: #FFFFFF; }
#identity { color: #8B93A3; font-size: 11px; }

QListWidget#navList { background: transparent; border: none; outline: none; }
QListWidget#navList::item { padding: 9px 12px; border-radius: 6px; color: #AEB6C2; }
QListWidget#navList::item:hover { background: #161C27; }
QListWidget#navList::item:selected { background: #1D2635; color: #FFFFFF; }
QListWidget#personList { background: transparent; border: none; outline: none; }
QListWidget#personList::item { padding: 7px 8px; border-radius: 6px; color: #C9D0DB; }
QListWidget#personList::item:selected { background: #1D2C4A; color: #FFFFFF; }

QLineEdit, QComboBox { background: #151A22; color: #E6E9EF; border: 1px solid #242C3A;
                       border-radius: 6px; padding: 6px 8px; }
QLineEdit:focus, QComboBox:focus { border-color: #4D6BFE; }
QPushButton { background: #1A212E; color: #E6E9EF; border: 1px solid #2A3444;
              border-radius: 6px; padding: 6px 12px; }
QPushButton:hover { background: #232C3D; border-color: #3A4760; }
QPushButton:pressed { background: #1C2534; }
QPushButton:disabled { color: #5A6270; border-color: #202634; }
QLabel { color: #E6E9EF; }
QTableWidget { background: #0F141C; color: #E6E9EF; border: 1px solid #1F2633;
              gridline-color: #1A2230; alternate-background-color: #121822;
              selection-background-color: #1D2C4A; selection-color: #FFFFFF; }
QTableWidget::item { padding: 4px 6px; }
QHeaderView::section { background: #141A24; color: #9AA4B2; padding: 6px;
                       border: none; border-right: 1px solid #1F2633;
                       border-bottom: 1px solid #1F2633; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #2A3444; border-radius: 4px; min-height: 24px; }
QScrollBar::handle:vertical:hover { background: #3A4760; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
QTextEdit { background: #0F141C; color: #E6E9EF; border: 1px solid #1F2633;
            border-radius: 6px; padding: 4px; }
QTextBrowser#chat { background: #0B0F15; border: 1px solid #1F2633;
                    border-radius: 8px; padding: 6px; }
QCheckBox { color: #C9D0DB; spacing: 8px; }
QCheckBox::indicator { width: 14px; height: 14px; border-radius: 3px;
                       border: 1px solid #3A4760; background: #151A22; }
QCheckBox::indicator:checked { background: #4D6BFE; border-color: #4D6BFE; }
QMenuBar { background: #10141B; color: #C9D0DB; border-bottom: 1px solid #1F2633; }
QMenuBar::item:selected, QMenu::item:selected { background: #1D2635; }
QMenu { background: #151A22; color: #E6E9EF; border: 1px solid #242C3A; }
QToolBar { background: #10141B; border-bottom: 1px solid #1F2633; spacing: 4px; padding: 3px; }
QToolButton { color: #C9D0DB; padding: 5px 9px; border-radius: 5px; }
QToolButton:hover { background: #1D2635; }
QStatusBar { background: #10141B; color: #6B7587; border-top: 1px solid #1F2633; }
QMessageBox { background: #151A22; }
"""


class SectionStack(QWidget):
    changed = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._stack = QStackedWidget(self)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._stack)

    def addTab(self, page: QWidget, title: str) -> None:
        self._stack.addWidget(page)

    def currentIndex(self) -> int:
        return self._stack.currentIndex()

    def count(self) -> int:
        return self._stack.count()

    def setCurrentIndex(self, index: int) -> None:
        if 0 <= index < self._stack.count():
            self._stack.setCurrentIndex(index)
            self.changed.emit(index)


class BionicWorker(QThread):
    progressed = Signal(str)
    completed = Signal(dict)
    failed = Signal(str)

    def __init__(self, agent_uid: str, goal: str, parent=None):
        super().__init__(parent)
        self.agent_uid = agent_uid
        self.goal = goal

    def run(self) -> None:
        from api import api_bionic_run
        conn = None
        try:
            conn = get_conn(str(db_path()))
            res = api_bionic_run(
                conn, self.agent_uid, self.goal,
                on_event=lambda topic, payload=None: self.progressed.emit(topic),
                parallel=True)
            self.completed.emit(res)
        except Exception as e:
            self.failed.emit(f"{type(e).__name__}: {e}")
        finally:
            if conn is not None:
                conn.close()


class AsyncWorker(QThread):
    finished = Signal(object)
    error = Signal(str)

    def __init__(self, func, *args, **kwargs):
        super().__init__()
        self.func = func
        self.args = args
        self.kwargs = kwargs

    def run(self):
        try:
            # 核心修复：子线程必须使用自己的数据库连接
            from db import get_conn
            conn = get_conn()
            try:
                # 把新连接作为第一个参数传进去
                result = self.func(conn, *self.args, **self.kwargs)
                self.finished.emit(result)
            finally:
                conn.close()
        except Exception as e:
            self.error.emit(str(e))


class PmmMainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("PMM 个人记忆体 — 主界面")
        self.resize(1360, 820)
        self.conn = init_db()
        self.persons: list = []
        self.carriers: list = []
        self._docs: list = []
        self._memories: list = []
        self._knowledge: list = []
        self._packs: list = []
        self._installed: list = []
        self._bio_worker: Optional[BionicWorker] = None
        self._async_worker: Optional[AsyncWorker] = None

        self._build_ui()
        self.refresh_all()

        # 初始化语音播放器
        self.player = QMediaPlayer()
        self.audio_output = QAudioOutput()
        self.player.setAudioOutput(self.audio_output)

    def _build_ui(self) -> None:
        self._build_menus()
        self._build_toolbar()
        self._build_left_rail()
        self._build_tabs()
        self.statusBar().showMessage("就绪")
        self._signal_label = QLabel("信号 0")
        self.statusBar().addPermanentWidget(self._signal_label)

    def _action(self, text: str, slot, shortcut: Optional[str] = None) -> QAction:
        act = QAction(text, self)
        act.triggered.connect(slot)
        if shortcut:
            act.setShortcut(shortcut)
        return act

    def _build_menus(self) -> None:
        bar = self.menuBar()
        m_file = bar.addMenu("文件")
        m_file.addAction(self._action("备份数据", self.backup_data))
        m_file.addSeparator()
        m_file.addAction(self._action("刷新", self.refresh_all, "F5"))
        m_file.addAction(self._action("退出", self.close, "Ctrl+Q"))

        m_act = bar.addMenu("操作")
        m_act.addAction(self._action("添加记忆", self.add_memory, "Ctrl+N"))
        m_act.addAction(self._action("登记授权文件", self.add_document))
        m_act.addAction(self._action("到期批处理", self.expire_documents))
        m_act.addAction(self._action("读取信号", self.read_signals))

        m_mig = bar.addMenu("迁移")
        m_mig.addAction(self._action("建副本并校验", self.create_replica))
        m_mig.addAction(self._action("迁移到所选载体", self.migrate_to))
        m_mig.addAction(self._action("回滚最近一次迁移", self.rollback_last))
        m_mig.addAction(self._action("连续性测试", self.run_continuity))
        bar.addMenu("帮助").addAction(self._action("关于", self._about))

    def backup_data(self):
        try:
            path = create_backup()
            QMessageBox.information(self, "备份成功", f"数据已安全备份至：\n{path}")
        except Exception as e:
            QMessageBox.critical(self, "备份失败", str(e))

    def _build_toolbar(self) -> None:
        tb = self.addToolBar("主工具栏")
        tb.setMovable(False)
        for text, slot in (
                ("刷新", self.refresh_all),
                ("添加记忆", self.add_memory),
                ("登记授权", self.add_document),
                ("到期批处理", self.expire_documents),
                ("建副本", self.create_replica),
                ("迁移", self.migrate_to),
                ("回滚", self.rollback_last),
                ("连续性", self.run_continuity),
                ("校验链", self.check_chain),
        ):
            tb.addAction(self._action(text, slot))

    def _section_label(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("sectionLabel")
        return label

    def _build_left_rail(self) -> None:
        rail = QWidget()
        rail.setObjectName("rail")
        rail.setFixedWidth(248)
        lay = QVBoxLayout(rail)
        lay.setContentsMargins(14, 14, 14, 12)
        lay.setSpacing(7)

        brand = QLabel("PMM")
        brand.setObjectName("brand")
        sub = QLabel("个人记忆体")
        sub.setObjectName("subtle")
        lay.addWidget(brand)
        lay.addWidget(sub)
        lay.addSpacing(12)

        lay.addWidget(self._section_label("功能"))
        self.nav_list = QListWidget()
        self.nav_list.setObjectName("navList")
        for title in ("记忆", "授权文件", "迁移 / 载体", "审计", "知识库", "能力包", "智能体"):
            QListWidgetItem(title, self.nav_list)
        self.nav_list.currentRowChanged.connect(self._on_nav_changed)
        lay.addWidget(self.nav_list)

        lay.addSpacing(10)
        lay.addWidget(self._section_label("主体"))
        self.person_list = QListWidget()
        self.person_list.setObjectName("personList")
        self.person_list.currentRowChanged.connect(self._on_person_changed)
        lay.addWidget(self.person_list, 1)

        self.identity_label = QLabel("—")
        self.identity_label.setObjectName("identity")
        self.identity_label.setWordWrap(True)
        lay.addWidget(self.identity_label)
        self.left_rail = rail

    def _table(self, headers) -> QTableWidget:
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        t.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        return t

    def _size_columns(self, table: QTableWidget) -> None:
        header = table.horizontalHeader()
        for i in range(max(0, table.columnCount() - 1)):
            header.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        if table.columnCount():
            header.setSectionResizeMode(table.columnCount() - 1, QHeaderView.ResizeMode.Stretch)

    def _build_tabs(self) -> None:
        self.tabs = SectionStack()

        mem = QWidget()
        ml = QVBoxLayout(mem)
        ml.setContentsMargins(16, 16, 16, 16)
        head = QHBoxLayout()
        title = QLabel("记忆")
        title.setObjectName("pageTitle")
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(QPushButton("添加记忆", clicked=self.add_memory))
        head.addWidget(QPushButton("详情 / 媒体…", clicked=self.open_memory_detail))
        head.addWidget(QPushButton("刷新", clicked=self.refresh_memories))
        ml.addLayout(head)
        self.memory_table = self._table(("记忆编号", "类型", "发生时间", "标题", "摘要"))
        self._size_columns(self.memory_table)
        self.memory_table.itemSelectionChanged.connect(self._show_memory_detail)
        self.memory_table.doubleClicked.connect(self.open_memory_detail)
        ml.addWidget(self.memory_table, 1)
        self.memory_detail = QTextEdit()
        self.memory_detail.setReadOnly(True)
        self.memory_detail.setVisible(False)
        self.tabs.addTab(mem, "记忆")

        doc = QWidget()
        dl = QVBoxLayout(doc)
        dl.setContentsMargins(16, 16, 16, 16)
        dhead = QHBoxLayout()
        dtitle = QLabel("授权文件")
        dtitle.setObjectName("pageTitle")
        dhead.addWidget(dtitle)
        dhead.addStretch(1)
        for text, slot in (("登记授权文件", self.add_document), ("校验 SHA256", self.verify_document),
                           ("撤销", self.revoke_document), ("到期批处理", self.expire_documents),
                           ("刷新", self.refresh_documents)):
            dhead.addWidget(QPushButton(text, clicked=slot))
        dl.addLayout(dhead)
        self.doc_table = self._table(("编号", "类型", "状态", "生效日", "到期日", "签署人", "SHA256"))
        self._size_columns(self.doc_table)
        self.doc_table.itemSelectionChanged.connect(self._update_doc_inspector)
        dl.addWidget(self.doc_table, 1)
        self.tabs.addTab(doc, "授权文件")

        mig = QWidget()
        gl = QVBoxLayout(mig)
        gl.setContentsMargins(16, 16, 16, 16)
        mtitle = QLabel("迁移 / 载体")
        mtitle.setObjectName("pageTitle")
        gl.addWidget(mtitle)
        upper = QSplitter(Qt.Orientation.Horizontal)
        self.carrier_table = self._table(("id", "载体编号", "类型", "健康", "位置"))
        self._size_columns(self.carrier_table)
        self.carrier_table.itemSelectionChanged.connect(self._update_carrier_inspector)
        upper.addWidget(self.carrier_table)
        side = QWidget()
        sl = QVBoxLayout(side)
        sl.setContentsMargins(6, 0, 0, 0)
        sl.addWidget(QLabel("目标载体"))
        self.carrier_combo = QComboBox()
        sl.addWidget(self.carrier_combo)
        for text, slot in (("建副本并校验", self.create_replica), ("迁移到该载体", self.migrate_to),
                           ("回滚最近一次迁移", self.rollback_last), ("连续性测试", self.run_continuity),
                           ("刷新", self.refresh_carriers)):
            sl.addWidget(QPushButton(text, clicked=slot))
        sl.addStretch(1)
        side.setMaximumWidth(220)
        upper.addWidget(side)
        upper.setSizes([820, 220])
        gl.addWidget(upper, 2)
        gl.addWidget(QLabel("操作输出"))
        self.mig_log = QTextEdit()
        self.mig_log.setReadOnly(True)
        self.mig_log.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)
        self.mig_log.setFont(QFont("Consolas", 9))
        self.mig_log.setMaximumHeight(170)
        gl.addWidget(self.mig_log, 1)
        self.tabs.addTab(mig, "迁移 / 载体")

        aud = QWidget()
        al = QVBoxLayout(aud)
        al.setContentsMargins(16, 16, 16, 16)
        atitle = QLabel("审计")
        atitle.setObjectName("pageTitle")
        al.addWidget(atitle)
        self.audit_text = QTextEdit()
        self.audit_text.setReadOnly(True)
        self.audit_text.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)
        self.audit_text.setFont(QFont("Consolas", 9))
        al.addWidget(self.audit_text, 1)
        arow = QHBoxLayout()
        arow.addWidget(QPushButton("刷新最近 30 条", clicked=self.refresh_audit))
        arow.addWidget(QPushButton("校验链", clicked=self.check_chain))
        arow.addStretch(1)
        al.addLayout(arow)
        self.tabs.addTab(aud, "审计")

        kn = QWidget()
        kl = QVBoxLayout(kn)
        kl.setContentsMargins(16, 16, 16, 16)
        ktitle = QLabel("知识库")
        ktitle.setObjectName("pageTitle")
        kl.addWidget(ktitle)
        krow = QHBoxLayout()
        self.knowledge_query = QLineEdit()
        self.knowledge_query.setPlaceholderText("检索知识条目，如「老照片 整理」；留空显示全部")
        self.knowledge_query.returnPressed.connect(self.refresh_knowledge)
        krow.addWidget(self.knowledge_query, 1)
        krow.addWidget(QPushButton("检索", clicked=self.refresh_knowledge))
        krow.addWidget(QPushButton("全部", clicked=self.show_all_knowledge))
        krow.addWidget(QPushButton("新增知识…", clicked=self.add_knowledge))
        kl.addLayout(krow)
        self.knowledge_table = self._table(("编号", "类型", "标签", "内容"))
        self._size_columns(self.knowledge_table)
        self.knowledge_table.itemSelectionChanged.connect(self._update_knowledge_inspector)
        kl.addWidget(self.knowledge_table, 1)
        self.tabs.addTab(kn, "知识库")

        pk = QWidget()
        pl = QVBoxLayout(pk)
        pl.setContentsMargins(16, 16, 16, 16)
        ptitle = QLabel("能力包")
        ptitle.setObjectName("pageTitle")
        pl.addWidget(ptitle)
        prow = QHBoxLayout()
        for text, slot in (("打包…", self.pack_create), ("检查…", self.pack_inspect), ("安装…", self.pack_install),
                           ("卸载", self.pack_uninstall), ("标记…", self.pack_mark), ("刷新", self.refresh_packs)):
            prow.addWidget(QPushButton(text, clicked=slot))
        prow.addStretch(1)
        pl.addLayout(prow)
        pl.addWidget(QLabel("永久登记簿"))
        self.pack_table = self._table(("包ID", "版本", "状态", "标签", "安装", "来源"))
        self._size_columns(self.pack_table)
        self.pack_table.itemSelectionChanged.connect(self._update_pack_inspector)
        pl.addWidget(self.pack_table, 2)
        pl.addWidget(QLabel("已安装"))
        self.installed_table = self._table(("APK编号", "包ID", "版本", "来源", "知识数"))
        self._size_columns(self.installed_table)
        pl.addWidget(self.installed_table, 1)
        self.tabs.addTab(pk, "能力包")

        ag = QWidget()
        agl = QVBoxLayout(ag)
        agl.setContentsMargins(16, 16, 16, 16)
        gtitle = QLabel("智能体")
        gtitle.setObjectName("pageTitle")
        agl.addWidget(gtitle)
        grow = QHBoxLayout()
        grow.addWidget(QLabel("目标"))
        self.goal_edit = QLineEdit()
        self.goal_edit.setPlaceholderText("例如：帮我找全家福 / 生成一份家谱 / 看看载体和迁移")
        grow.addWidget(self.goal_edit, 1)
        grow.addWidget(QPushButton("规划", clicked=self.agent_plan))
        grow.addWidget(QPushButton("执行", clicked=self.agent_run))
        grow.addWidget(QPushButton("仿生执行", clicked=self.bio_run))
        grow.addWidget(QPushButton("永生报告", clicked=self.show_eternity))
        grow.addWidget(QPushButton("历史…", clicked=self.open_history))
        agl.addLayout(grow)

        self.agent_log = QTextBrowser()
        self.agent_log.setObjectName("chat")
        self.agent_log.setOpenExternalLinks(False)
        self.agent_log.setFont(QFont("Microsoft YaHei UI", 9))
        self.agent_log.setPlaceholderText("规划 / 执行 / 仿生执行会以对话形式出现在这里")
        agl.addWidget(self.agent_log, 1)
        self.tabs.addTab(ag, "智能体")

        self.inspector = self._build_inspector()
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(self.left_rail)
        split.addWidget(self.tabs)
        split.addWidget(self.inspector)
        split.setStretchFactor(1, 1)
        split.setSizes([248, 780, 330])
        self.setCentralWidget(split)

        self.tabs.changed.connect(self._on_section_changed)
        self.nav_list.setCurrentRow(0)

    def _build_inspector(self) -> QWidget:
        box = QWidget()
        box.setObjectName("inspector")
        box.setMinimumWidth(280)
        box.setMaximumWidth(380)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(14, 14, 14, 12)
        lay.setSpacing(8)

        self.inspector_stack = QStackedWidget()
        detail = QWidget()
        dl = QVBoxLayout(detail)
        dl.setContentsMargins(0, 0, 0, 0)
        self.inspector_title = QLabel("详情")
        self.inspector_title.setObjectName("inspectorTitle")
        self.inspector_text = QTextEdit()
        self.inspector_text.setReadOnly(True)
        self.inspector_text.setPlaceholderText("选中一条记录查看详情")
        dl.addWidget(self.inspector_title)
        dl.addWidget(self.inspector_text, 1)
        self.inspector_stack.addWidget(detail)
        self.inspector_stack.addWidget(self._build_design_panel())
        lay.addWidget(self.inspector_stack)
        return box

    def _build_design_panel(self) -> QWidget:
        panel = QWidget()
        dl = QVBoxLayout(panel)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(7)
        title = QLabel("能力设计")
        title.setObjectName("inspectorTitle")
        dl.addWidget(title)
        hint = QLabel("个人按能力设计 → 唯一性")
        hint.setObjectName("subtle")
        dl.addWidget(hint)
        self.design_name = QLineEdit()
        self.design_name.setPlaceholderText("智能体名称，如「张三的记忆体」")
        dl.addWidget(self.design_name)
        self.ability_boxes: dict[str, QCheckBox] = {}
        for meta in api_ability_catalog():
            cb = QCheckBox(f"{meta['name']} · {meta['desc']}")
            cb.setToolTip("生成工具: " + ", ".join(meta["tools"]))
            self.ability_boxes[meta["key"]] = cb
            dl.addWidget(cb)
        dl.addWidget(QLabel("原则"))
        self.design_principles = QTextEdit()
        self.design_principles.setMaximumHeight(64)
        self.design_principles.setPlaceholderText("设计原则，如：家庭优先 / 输出可追溯")
        dl.addWidget(self.design_principles)
        dl.addWidget(QPushButton("保存设计", clicked=self.save_design))
        self.design_info = QLabel("—")
        self.design_info.setObjectName("subtle")
        self.design_info.setWordWrap(True)
        dl.addWidget(self.design_info)
        dl.addStretch(1)
        return panel

    def _on_nav_changed(self, row: int) -> None:
        if row >= 0 and hasattr(self, "tabs"):
            self.tabs.setCurrentIndex(row)

    def _on_section_changed(self, index: int) -> None:
        if hasattr(self, "nav_list"):
            self.nav_list.blockSignals(True)
            self.nav_list.setCurrentRow(index)
            self.nav_list.blockSignals(False)
        if not hasattr(self, "inspector_stack"):
            return
        if index == 6:
            self.inspector_stack.setCurrentIndex(1)
            self._load_design()
        else:
            self.inspector_stack.setCurrentIndex(0)
            self._update_current_inspector()

    def _set_inspector(self, title: str, text: str) -> None:
        if hasattr(self, "inspector_text"):
            self.inspector_title.setText(title)
            self.inspector_text.setPlainText(text)

    def _update_current_inspector(self) -> None:
        if not hasattr(self, "tabs") or not hasattr(self, "inspector_stack"):
            return
        if self.inspector_stack.currentIndex() != 0:
            return
        index = self.tabs.currentIndex()
        if index == 0:
            self._update_memory_inspector()
        elif index == 1:
            self._update_doc_inspector()
        elif index == 2:
            self._update_carrier_inspector()
        elif index == 3:
            self._update_audit_inspector()
        elif index == 4:
            self._update_knowledge_inspector()
        elif index == 5:
            self._update_pack_inspector()

    def _update_memory_inspector(self) -> None:
        if not hasattr(self, "tabs") or self.tabs.currentIndex() != 0: return
        row = self.memory_table.currentRow()
        if row < 0 or row >= len(self._memories):
            self._set_inspector("记忆详情", "在中间列表选中一条记忆。")
            return
        m = self._memories[row]
        try:
            media = api_list_media(self.conn, m["memory_uid"]) or []
        except Exception:
            media = []
        lines = [m["title"], "—" * 30, f"编号  {m['memory_uid']}", f"类型  {m['memory_type']}",
                 f"时间  {m['event_time'] or '-'}", f"隐私  {m['privacy_level']}", "",
                 m["content_summary"] or "（无摘要）"]
        if media:
            lines += ["", f"媒体 {len(media)} 个"]
            for md in media: lines.append(f"· {md['media_type']:<8} {md['media_uid']}")
        self._set_inspector("记忆详情", "\n".join(lines))

    def _update_doc_inspector(self) -> None:
        if not hasattr(self, "tabs") or self.tabs.currentIndex() != 1: return
        row = self.doc_table.currentRow()
        if row < 0 or row >= len(self._docs):
            self._set_inspector("授权文件", "在中间列表选中一份文件。")
            return
        d = self._docs[row]
        self._set_inspector("授权文件", "\n".join(
            [DOC_TYPE_CN.get(d["doc_type"], d["doc_type"]), "—" * 30, f"编号    {d['doc_uid']}",
             f"状态    {STATUS_CN.get(d['status'], d['status'])}", f"签署人  {d['signed_by'] or '-'}",
             f"生效日  {d['effective_at'] or '-'}", f"到期日  {d['expires_at'] or '-'}",
             f"SHA256  {(d['file_hash'] or '-')[:24]}"]))

    def _update_carrier_inspector(self) -> None:
        if not hasattr(self, "tabs") or self.tabs.currentIndex() != 2: return
        row = self.carrier_table.currentRow()
        if row < 0 or row >= len(self.carriers):
            self._set_inspector("载体", "在中间列表选中一个载体。")
            return
        c = self.carriers[row]
        self._set_inspector("载体详情", "\n".join(
            [f"{c['carrier_uid']}", "—" * 30, f"id      {c['id']}", f"类型    {c['carrier_type']}",
             f"健康    {STATUS_CN.get(c['health_status'], c['health_status'])}", f"位置    {c['location_desc'] or '-'}",
             "", "迁移与连续性操作在中间栏。"]))

    def _update_audit_inspector(self) -> None:
        if not hasattr(self, "tabs") or self.tabs.currentIndex() != 3: return
        chain = verify_chain(self.conn)
        self._set_inspector("审计链", "\n".join([f"完整    {chain.get('ok')}", f"条数    {chain.get('checked')}",
                                                 f"断点    {chain.get('broken_at') or '-'}", "",
                                                 "最近 30 条见中间栏。"]))

    def _update_knowledge_inspector(self) -> None:
        if not hasattr(self, "tabs") or self.tabs.currentIndex() != 4: return
        row = self.knowledge_table.currentRow()
        if row < 0 or row >= len(self._knowledge):
            self._set_inspector("知识条目", "检索或选中一条知识查看全文。")
            return
        e = self._knowledge[row]
        self._set_inspector("知识条目", "\n".join(
            [e["uid"], "—" * 30, f"类型  {e['kind']}", f"标签  {', '.join(e.get('tags') or []) or '-'}", "",
             e.get("text") or ""]))

    def _update_pack_inspector(self) -> None:
        if not hasattr(self, "tabs") or self.tabs.currentIndex() != 5: return
        row = self.pack_table.currentRow()
        if row < 0 or row >= len(self._packs):
            self._set_inspector("能力包", "选中登记簿或已安装包查看详情。")
            return
        r = self._packs[row]
        self._set_inspector("能力包详情", "\n".join(
            [f"{r['package_id']} v{r['version']}", "—" * 30, f"状态    {r['state']}", f"名称    {r.get('name') or '-'}",
             f"来源    {r.get('source_agent') or '-'}", f"标签    {', '.join(r.get('tags') or []) or '-'}",
             f"安装    {r.get('install_count')} 次", f"能力    {', '.join(r.get('abilities') or []) or '-'}", "",
             r.get("note") or ""]))

    def refresh_signals(self) -> None:
        uid = self.current_agent()
        if not uid:
            self._signal_label.setText("信号 -")
            return
        try:
            n = signal_bus.unread_count(self.conn, uid, reader_uid="ui")
        except Exception:
            n = 0
        self._signal_label.setText(f"信号 {n}")

    def read_signals(self) -> None:
        uid = self.current_agent()
        if not uid:
            QMessageBox.information(self, "读取信号", "请先在左侧选择一个主体")
            return
        rows = signal_bus.read(self.conn, uid, reader_uid="ui", limit=50)
        if not rows:
            QMessageBox.information(self, "读取信号", "没有未读信号")
            return
        lines = []
        for r in rows:
            lines.append(f"{r['signal']}  {r['from_uid']} → {r['to_uid'] or '广播'}")
            if r.get("payload"):
                lines.append(f"    {r['payload']}")
        QMessageBox.information(self, f"未读信号 {len(rows)} 条", "\n".join(lines))
        for r in rows:
            try:
                signal_bus.consume(self.conn, r["signal_uid"], actor="ui")
            except Exception:
                pass
        self.refresh_signals()

    def refresh_all(self, *_args) -> None:
        self.refresh_persons()
        self.refresh_carriers()
        self.refresh_audit()
        self.refresh_knowledge()
        self.refresh_packs()
        self.refresh_signals()
        self.statusBar().showMessage("已刷新")

    def current_agent(self) -> Optional[str]:
        item = self.person_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _need_agent(self) -> Optional[str]:
        uid = self.current_agent()
        if not uid: QMessageBox.warning(self, "缺少主体", "请先在左侧选择一个主体")
        return uid

    def _need_carrier(self) -> Optional[int]:
        val = self.carrier_combo.currentText().strip()
        if not val.isdigit():
            QMessageBox.warning(self, "缺少载体", "请先在「迁移 / 载体」里选择一个载体")
            return None
        return int(val)

    def _selected_doc(self) -> Optional[str]:
        row = self.doc_table.currentRow()
        if row < 0 or row >= len(self._docs):
            QMessageBox.warning(self, "未选择", "请先在列表里选中一份授权文件")
            return None
        return self._docs[row]["doc_uid"]

    def _fill(self, table: QTableWidget, rows) -> None:
        table.setRowCount(len(rows))
        for r, values in enumerate(rows):
            for c, v in enumerate(values):
                table.setItem(r, c, QTableWidgetItem(str(v)))

    def refresh_persons(self, *_args) -> None:
        self.persons = list(api_list_persons(self.conn))
        self.person_list.clear()
        for r in self.persons:
            item = QListWidgetItem(f"{r['agent_uid']}  {r['display_name']}")
            item.setData(Qt.ItemDataRole.UserRole, r["agent_uid"])
            self.person_list.addItem(item)
        if self.persons: self.person_list.setCurrentRow(0)
        self._on_person_changed(self.person_list.currentRow())

    def _on_person_changed(self, row: int) -> None:
        self.agent_log.clear()
        self.refresh_memories()
        self.refresh_documents()
        self.refresh_packs()
        self._refresh_identity()
        self._load_design()
        self._update_current_inspector()

    def _refresh_identity(self) -> None:
        uid = self.current_agent()
        if not uid:
            self.identity_label.setText("—")
            return
        inst = api_get_identity_instance(self.conn, uid)
        if not inst:
            self.identity_label.setText("（无本体实例）")
            return
        person = self.conn.execute(
            "SELECT id_status, death_date FROM person_subject WHERE agent_uid=?",
            (uid,)).fetchone()
        id_status = person["id_status"] if person else "-"
        death = f"（{person['death_date']}）" if person and person["death_date"] else ""
        carrier = inst["carrier_id"] if inst["carrier_id"] is not None else "未绑定"
        self.identity_label.setText(
            f"id_status: {STATUS_CN.get(id_status, id_status)}{death}\n"
            f"等级: {inst['run_level']}/{inst['eternal_status']}\n"
            f"实例: {STATUS_CN.get(inst['status'], inst['status'])}  载体: {carrier}")

    def refresh_memories(self, *_args) -> None:
        uid = self.current_agent()
        if not uid:
            self.memory_table.setRowCount(0)
            self._memories = []
            return
        self._memories = list(self._guard(api_list_memories, self.conn, uid, uid) or [])
        self._fill(self.memory_table, [
            (r["memory_uid"], r["memory_type"], r["event_time"] or "-", r["title"], (r["content_summary"] or "")[:40])
            for r in self._memories])
        self.memory_detail.clear()
        if self._memories:
            self.memory_table.selectRow(0)
        else:
            self._update_memory_inspector()

    def _show_memory_detail(self) -> None:
        row = self.memory_table.currentRow()
        if row < 0 or row >= len(self._memories): return
        m = self._memories[row]
        self.memory_detail.setPlainText(
            f"{m['title']}\n{'—' * 48}\n类型: {m['memory_type']}    时间: {m['event_time'] or '-'}    隐私: {m['privacy_level']}\n\n{m['content_summary'] or '（无摘要）'}")
        self._update_memory_inspector()

    def open_memory_detail(self, *_args) -> None:
        row = self.memory_table.currentRow()
        if row < 0 or row >= len(self._memories):
            QMessageBox.warning(self, "未选择", "请先选中一条记忆")
            return
        dlg = MemoryDetailDialog(self, self.conn, self.current_agent(), self._memories[row])
        dlg.exec()
        self.refresh_memories()

    def refresh_documents(self, *_args) -> None:
        uid = self.current_agent()
        if not uid:
            self.doc_table.setRowCount(0)
            self._docs = []
            return
        self._docs = list(self._guard(api_list_authorizations, self.conn, uid) or [])
        self._fill(self.doc_table, [
            (r["doc_uid"], DOC_TYPE_CN.get(r["doc_type"], r["doc_type"]), STATUS_CN.get(r["status"], r["status"]),
             r["effective_at"] or "-", r["expires_at"] or "-", r["signed_by"] or "-",
             (r["file_hash"] or "")[:12] or "-") for r in self._docs])
        if self._docs:
            self.doc_table.selectRow(0)
        else:
            self._update_doc_inspector()

    def refresh_carriers(self, *_args) -> None:
        self.carriers = list(api_list_carriers(self.conn))
        self._fill(self.carrier_table, [
            (r["id"], r["carrier_uid"], r["carrier_type"], STATUS_CN.get(r["health_status"], r["health_status"]),
             r["location_desc"] or "-") for r in self.carriers])
        if self.carriers:
            self.carrier_table.selectRow(0)
        else:
            self._update_carrier_inspector()
        current = self.carrier_combo.currentText()
        self.carrier_combo.clear()
        for r in self.carriers: self.carrier_combo.addItem(str(r["id"]))
        if current: self.carrier_combo.setCurrentText(current)

    def refresh_audit(self, *_args) -> None:
        rows = tail(self.conn, 30)
        lines = [
            f"[{r['action_type']:<10}] {str(r['target_type'] or '-'):<22} {r['result']:<7} {r['current_hash'][:12]}  {r['created_at']}"
            for r in rows]
        self.audit_text.setPlainText("\n".join(lines))
        self._update_audit_inspector()
        self.statusBar().showMessage(f"审计最近 {len(rows)} 条")

    def refresh_knowledge(self, *_args) -> None:
        q = self.knowledge_query.text().strip()
        if q:
            self._knowledge = self._guard(api_knowledge_search, q, 100) or []
        else:
            self._knowledge = self._guard(api_knowledge_list) or []
        self._fill(self.knowledge_table,
                   [(e["uid"], e["kind"], ",".join(e.get("tags") or []), (e.get("text") or "")[:60]) for e in
                    self._knowledge])
        if self._knowledge:
            self.knowledge_table.selectRow(0)
        else:
            self._update_knowledge_inspector()
        self.statusBar().showMessage(f"知识条目 {len(self._knowledge)} 条")

    def show_all_knowledge(self) -> None:
        self.knowledge_query.clear()
        self.refresh_knowledge()

    def add_knowledge(self) -> None:
        uid = self._need_agent()
        if not uid: return
        dlg = KnowledgeDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted: return
        e_uid = dlg.uid_edit.text().strip()
        tags = [t.strip() for t in dlg.tags_edit.text().replace("，", ",").split(",") if t.strip()]
        text = dlg.text_edit.toPlainText().strip()
        try:
            entry = api_knowledge_grow(self.conn, uid, e_uid, tags, text)
        except Exception as exc:
            QMessageBox.warning(self, "知识沉淀失败", str(exc))
            return
        self.refresh_knowledge()
        QMessageBox.information(self, "已沉淀",
                                f"{entry['uid']} 已写入 {entry['path']}\n当前进程立即可检索；其他进程重启后生效。")

    def refresh_packs(self, *_args) -> None:
        uid = self.current_agent()
        self._packs = self._guard(api_agent_pack_registry, self.conn) or []
        self._fill(self.pack_table, [
            (r["package_id"], r["version"], r["state"], ",".join(r.get("tags") or []) or "-", r.get("install_count", 0),
             r.get("source_agent") or "-") for r in self._packs])
        self._installed = (self._guard(api_agent_pack_list, self.conn, uid) if uid else []) or []
        self._fill(self.installed_table, [
            (r["pack_uid"], r["package_id"], r["version"], r.get("source_agent") or "-", len(r.get("knowledge") or []))
            for r in self._installed])
        if self._packs:
            self.pack_table.selectRow(0)
        else:
            self._update_pack_inspector()

    def pack_create(self) -> None:
        uid = self._need_agent()
        if not uid: return
        path, _ = QFileDialog.getSaveFileName(self, "保存能力包", f"{uid}.pmmpack.zip", "PMM 能力包 (*.zip)")
        if not path: return
        try:
            out = api_agent_pack(self.conn, uid, path)
        except Exception as exc:
            QMessageBox.warning(self, "打包失败", str(exc))
            return
        self.refresh_packs()
        QMessageBox.information(self, "已打包", f"能力包已写入：\n{out}")

    def pack_inspect(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "检查能力包", "", "PMM 能力包 (*.zip)")
        if not path: return
        try:
            m = api_agent_pack_inspect(path)
        except Exception as exc:
            QMessageBox.warning(self, "检查失败", str(exc))
            return
        QMessageBox.information(self, "能力包信息",
                                f"{m['package_id']} v{m['version']}\n来源：{m.get('source_agent')}\n能力：{', '.join(m['abilities'])}\n知识：{m['knowledge_count']} 条\n人格：{'含' if m['persona_included'] else '不含'}\n哈希：{m['payload_sha256'][:24]}…")

    def pack_install(self) -> None:
        uid = self._need_agent()
        if not uid: return
        path, _ = QFileDialog.getOpenFileName(self, "安装能力包", "", "PMM 能力包 (*.zip)")
        if not path: return
        try:
            r = api_agent_pack_install(self.conn, uid, path)
        except Exception as exc:
            QMessageBox.warning(self, "安装失败", str(exc))
            return
        self.refresh_packs()
        if r.get("duplicate"):
            QMessageBox.information(self, "已安装", r["message"])
            return
        QMessageBox.information(self, "安装完成",
                                f"新增能力：{', '.join(r['added_abilities']) or '无（已具备）'}\n导入知识：{r['knowledge_imported']} 条\n人格导入：{'是' if r.get('persona_imported') else '否'}")

    def pack_uninstall(self) -> None:
        row = self.installed_table.currentRow()
        if row < 0 or row >= len(self._installed):
            QMessageBox.warning(self, "未选择", "先在「已安装」里选中一个包")
            return
        pack_uid = self._installed[row]["pack_uid"]
        if QMessageBox.question(self, "卸载能力包",
                                f"卸载 {pack_uid}？\n能力保留，仅移除导入知识。") != QMessageBox.StandardButton.Yes: return
        try:
            api_agent_pack_remove(self.conn, pack_uid)
        except Exception as exc:
            QMessageBox.warning(self, "卸载失败", str(exc))
            return
        self.refresh_packs()

    def pack_mark(self) -> None:
        row = self.pack_table.currentRow()
        if row < 0 or row >= len(self._packs):
            QMessageBox.warning(self, "未选择", "先在登记簿里选中一个包")
            return
        r = self._packs[row]
        dlg = PackMarkDialog(self, r["package_id"])
        if dlg.exec() != QDialog.DialogCode.Accepted: return
        tags = [t.strip() for t in dlg.tags_edit.text().replace("，", ",").split(",") if t.strip()]
        try:
            api_agent_pack_mark(self.conn, r["package_id"], tags=tags, note=dlg.note_edit.text().strip())
        except Exception as exc:
            QMessageBox.warning(self, "标记失败", str(exc))
            return
        self.refresh_packs()
        self.statusBar().showMessage("标签已保存")

    def add_memory(self) -> None:
        uid = self._need_agent()
        if not uid: return
        dlg = MemoryDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted: return
        title = dlg.title_edit.text().strip()
        if not title:
            QMessageBox.warning(self, "缺少内容", "标题不能为空")
            return
        if self._guard(api_add_memory, self.conn, uid, uid, title, memory_type=dlg.type_combo.currentText(),
                       event_time=dlg.time_edit.text().strip() or None,
                       content_summary=(dlg.content_edit.toPlainText().strip() or None)) is None: return
        self.refresh_memories()
        self.statusBar().showMessage(f"已加记忆: {title}")

    def add_document(self) -> None:
        uid = self._need_agent()
        if not uid: return
        dlg = DocDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted: return
        try:
            doc = api_add_authorization(self.conn, uid, dlg.type_combo.currentText(),
                                        file_path=dlg.file_edit.text().strip() or None,
                                        signed_by=dlg.signed_edit.text().strip() or None,
                                        effective_at=dlg.effective_edit.text().strip() or None,
                                        expires_at=dlg.expires_edit.text().strip() or None)
        except Exception as e:
            QMessageBox.critical(self, "登记失败", f"{type(e).__name__}: {e}")
            return
        self.refresh_documents()
        self.statusBar().showMessage(f"已登记授权文件: {doc}")

    def verify_document(self) -> None:
        doc = self._selected_doc()
        if not doc: return
        res = self._guard(api_verify_authorization, self.conn, doc)
        if res is None: return
        if res["ok"]:
            QMessageBox.information(self, "校验通过", f"{doc}\nSHA256 一致")
        else:
            QMessageBox.warning(self, "校验失败", f"{doc}\n{res['reason']}")
        self.statusBar().showMessage(f"校验 {doc}: {'通过' if res['ok'] else '失败'}")

    def revoke_document(self) -> None:
        doc = self._selected_doc()
        if not doc: return
        reason, ok = QInputDialog.getText(self, "撤销授权文件", "撤销原因（可空）:")
        if not ok: return
        if self._guard(api_revoke_authorization, self.conn, doc, reason=reason or "") is None: return
        self.refresh_documents()
        self.statusBar().showMessage(f"已撤销: {doc}")

    def expire_documents(self) -> None:
        uid = self.current_agent()
        as_of, ok = QInputDialog.getText(self, "到期批处理", "截止日期 YYYY-MM-DD（默认今天）:",
                                         text=date.today().isoformat())
        if not ok: return
        as_of = as_of.strip() or date.today().isoformat()
        rows = self._guard(api_find_expired_authorizations, self.conn, uid, as_of)
        if rows is None: return
        if not rows:
            QMessageBox.information(self, "到期批处理", f"截至 {as_of} 没有到期的授权文件")
            return
        lines = "\n".join(
            f"{r['doc_uid']}  {DOC_TYPE_CN.get(r['doc_type'], r['doc_type'])}  到期 {r['expires_at']}" for r in rows)
        if QMessageBox.question(self, "确认批处理",
                                f"以下 {len(rows)} 份将置为 expired：\n\n{lines}") != QMessageBox.StandardButton.Yes: return
        self._guard(api_expire_authorizations, self.conn, uid, as_of, apply=True)
        self.refresh_documents()
        self.statusBar().showMessage(f"到期批处理: {len(rows)} 份")

    def create_replica(self) -> None:
        uid = self._need_agent()
        cid = self._need_carrier()
        if not uid or not cid: return
        rid = self._guard(api_create_replica, self.conn, uid, cid)
        if not rid: return
        ok = self._guard(api_verify_replica, self.conn, rid)
        self._log(f"副本 {rid} 建好，完整性校验 {'通过' if ok else '失败'}")
        self.statusBar().showMessage(f"副本 {rid}: {'正常' if ok else '损坏'}")

    def migrate_to(self) -> None:
        uid = self._need_agent()
        cid = self._need_carrier()
        if not uid or not cid: return
        res = self._guard(api_migrate, self.conn, uid, cid)
        if not res: return
        self._log(
            f"迁移 {res['migration_uid']}: {res['status']}  {res.get('from_carrier_id')} → {res.get('to_carrier_id')}  {res.get('detail') or ''}")
        if res.get("continuity"):
            c = res["continuity"]
            self._log("连续性: " + "  ".join(
                f"{k}={'OK' if c.get(k) else 'FAIL'}" for k in ("identity", "memory", "relation", "audit", "level")))
        self.refresh_persons()
        self.statusBar().showMessage(f"迁移 {res['status']}")

    def rollback_last(self) -> None:
        uid = self._need_agent()
        if not uid: return
        mig = self._guard(api_latest_successful_migration, self.conn, uid)
        if not mig:
            QMessageBox.information(self, "回滚", "没有可回滚的成功迁移")
            return
        if QMessageBox.question(self, "确认回滚",
                                f"回滚最近一次成功迁移 {mig}？") != QMessageBox.StandardButton.Yes: return
        carrier = self._guard(api_rollback_migration, self.conn, mig, reason="界面回滚")
        if carrier is None: return
        self._log(f"已回滚 {mig}，carrier_id 回到 {carrier}")
        self.refresh_persons()
        self.statusBar().showMessage(f"已回滚: carrier_id={carrier}")

    def run_continuity(self) -> None:
        uid = self._need_agent()
        if not uid: return
        res = self._guard(api_run_continuity_test, self.conn, uid)
        if not res: return
        text = "  ".join(
            f"{k}={'OK' if res[k] else 'FAIL'}" for k in ("identity", "memory", "relation", "audit", "level"))
        self._log(f"连续性: {text} → {'全部通过' if res['all_pass'] else '未通过'}")
        self.statusBar().showMessage("连续性测试: " + ("通过" if res["all_pass"] else "未通过"))

    def check_chain(self) -> None:
        res = verify_chain(self.conn)
        if res["ok"]:
            QMessageBox.information(self, "审计链", f"完整，共 {res['checked']} 条")
        else:
            QMessageBox.critical(self, "审计链", f"断裂于 {res['broken_at']}\n{res['reason']}")

    def _load_design(self) -> None:
        uid = self.current_agent()
        if not uid: return
        d = self._guard(api_ensure_agent_design, self.conn, uid)
        if not d: return
        self.design_name.setText(d["display_name"] or "")
        self.design_principles.setPlainText(d["principles"] or "")
        for key, cb in self.ability_boxes.items(): cb.setChecked(key in d["abilities"])
        self._show_design_info(d)

    def _show_design_info(self, d) -> None:
        self.design_info.setText(
            f"唯一编号 {d['design_uid']}   v{d['version_no']}\n指纹 {d['fingerprint'][:20]}…\n生成工具 {len(d['tools'])}: {', '.join(d['tools'])}")

    def save_design(self) -> None:
        uid = self._need_agent()
        if not uid: return
        abilities = [k for k, cb in self.ability_boxes.items() if cb.isChecked()]
        if not abilities:
            QMessageBox.warning(self, "设计不完整", "至少选择一种能力")
            return
        d = self._guard(api_design_agent, self.conn, uid, abilities,
                        display_name=self.design_name.text().strip() or None,
                        principles=self.design_principles.toPlainText())
        if not d: return
        self._show_design_info(d)
        self._chat_append("系统", f"设计已保存 v{d['version_no']}：能力={','.join(d['abilities'])}")
        self.statusBar().showMessage("设计已保存")

    def bio_run(self) -> None:
        uid = self._need_agent()
        if not uid: return
        goal = self._goal()
        if not goal: return
        if self._bio_worker and self._bio_worker.isRunning():
            QMessageBox.information(self, "仿生执行", "上一轮还在跑，稍等")
            return
        self._chat_append("你", goal)
        self._chat_append("仿生", "后台器官运行中…")
        self._bio_worker = BionicWorker(uid, goal)
        self._bio_worker.progressed.connect(self._on_bio_progress)
        self._bio_worker.completed.connect(self._on_bio_done)
        self._bio_worker.failed.connect(self._on_bio_failed)
        self._bio_worker.start()
        self.statusBar().showMessage("仿生流水: 运行中（后台）")

    def _on_bio_progress(self, topic: str) -> None:
        self.statusBar().showMessage(f"仿生: {topic}")

    def _on_bio_failed(self, message: str) -> None:
        self._chat_append("错误", message)
        self.statusBar().showMessage("仿生流水: 失败")

    def _on_bio_done(self, res: dict) -> None:
        self._render_bio(res)
        self.statusBar().showMessage("仿生流水: " + ("完成" if res.get("ok") else "有失败"))

    def _format_tool_result(self, tool: str, data) -> str:
        if tool == "creative.run":
            try:
                out_dir = Path("outputs")
                if out_dir.exists():
                    files = sorted(out_dir.glob("*.txt"), key=os.path.getmtime, reverse=True)
                    if files:
                        content = files[0].read_text(encoding="utf-8")
                        content = content.replace("[记忆体创造力模块生成]", "").replace("---", "").replace(
                            "[系统注：本内容由纯本地规则引擎生成，已自动应用风格配置]", "").strip()
                        return "【生成结果】" + chr(10) + content + chr(10) + chr(10) + "(任务已保存)"
            except Exception:
                pass

        if tool == "session.recent" and isinstance(data, list):
            if not data: return "（无历史会话）"
            return chr(10).join(
                f"· {r.get('created_at', '')} [{r.get('mode')}] {r.get('title')} —— {r.get('summary', '')[:50]}" for r
                in data[:5])
        return _brief(data)

    def _render_bio(self, res: dict) -> None:
        d = res.get("design") or {}
        rc = res.get("recall") or {}
        rv = res.get("review") or {}
        lines = [
            f"[海马体] 召回 {len(rc.get('memories') or [])} 条，知识 {len(rc.get('knowledge') or [])} 条，近期会话 {len(rc.get('sessions') or [])} 条，近期警告 {len(rc.get('warnings') or [])} 条",
            f"[大脑] {d.get('design_uid', '-')} v{d.get('version_no', '-')}：" + " → ".join(
                s["tool"] for s in res.get("plan") or [])]
        warn = ("；" + "；".join(rv["warnings"])) if rv.get("warnings") else ""
        lines.append(f"[审查] {'通过' if rv.get('ok') else '阻断'}（约束 {len(rv.get('constraints') or [])} 条）{warn}")
        for r in res.get("results") or []:
            mark = "OK" if r["ok"] else "FAIL"
            detail = r.get("result") if r["ok"] else r.get("error")
            lines.append(
                f"[{mark}] {r['tool']}: " + (self._format_tool_result(r["tool"], detail) if r["ok"] else str(detail)))
        lines.append(f"[执行] 并行读 {res.get('parallel_reads', 0)} 个")
        lines.append(f"[学习] {res.get('experience_uid') or '-'}")
        g = res.get("growth") or {}
        if g: lines.append(
            f"[成长] 经验 {g.get('experience')} 条，成功率 {g.get('success_rate', 0):.1%}，知识 {g.get('knowledge_entries')} 条，设计 v{g.get('design_version')}")
        lines.append("事件: " + " → ".join(res.get("events") or []))
        self._chat_append("仿生", "\n".join(lines))

    def closeEvent(self, event) -> None:
        worker = self._bio_worker
        if worker and worker.isRunning():
            if QMessageBox.question(self, "仿生执行",
                                    "后台器官仍在运行，关闭窗口会等待其结束，继续？") != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            worker.wait(8000)
        super().closeEvent(event)

    def show_eternity(self) -> None:
        uid = self._need_agent()
        if not uid: return
        text = self._guard(api_eternity_report_text, self.conn, uid)
        if not text: return
        EternityReportDialog(self, text).exec()

    def open_history(self) -> None:
        uid = self._need_agent()
        if not uid: return
        dlg = SessionHistoryDialog(self, self.conn, uid)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected: self._load_session(dlg.selected)

    def _load_session(self, session: dict) -> None:
        self.agent_log.clear()
        self.goal_edit.setText(session.get("title") or "")
        for m in session.get("messages") or []: self._chat_append(m.get("role") or "系统", m.get("text") or "")
        self.statusBar().showMessage(f"已载入会话 {session.get('session_uid')}")

    def _chat_append(self, role: str, text: str) -> None:
        is_user = role == "你"
        color = "#AFC3FF" if is_user else "#E6E9EF"
        bg = "#16203A" if is_user else "#10141B"
        safe = html.escape(text).replace("\n", "<br>")
        self.agent_log.append(
            f'<div style="margin:7px 2px; padding:10px 12px; border-radius:8px; background:{bg}; border:1px solid #1F2633;"><span style="color:#6B7587; font-size:10px;">{html.escape(role)}</span><br><span style="color:{color}; font-size:12px;">{safe}</span></div>')
        bar = self.agent_log.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _goal(self) -> Optional[str]:
        goal = self.goal_edit.text().strip()
        if not goal:
            QMessageBox.warning(self, "缺少目标", "先输入一句目标，例如「帮我找全家福」")
            return None
        return goal

    def agent_plan(self) -> None:
        uid = self._need_agent()
        if not uid: return
        goal = self._goal()
        if not goal: return
        self._chat_append("你", goal)
        steps = self._guard(api_agent_plan, self.conn, uid, goal) or []
        self._chat_append("规划", " → ".join(s["tool"] for s in steps) or "（无可用步骤）")
        self.statusBar().showMessage(f"已规划 {len(steps)} 步")

    def agent_run(self) -> None:
        uid = self._need_agent()
        if not uid: return
        goal = self._goal()
        if not goal: return
        self._chat_append("你", goal)
        self._chat_append("智能体", "正在检索记忆与执行三检查，请稍候...")

        self.worker = AsyncWorker(api_agent_run, uid, goal)
        self.worker.finished.connect(self._on_agent_run_done)
        self.worker.error.connect(lambda err: self._chat_append("错误", err))
        self.worker.start()

    def _on_agent_run_done(self, res):
        if not res: return
        d = res.get("design") or {}
        lines = [f"设计 {d.get('design_uid', '-')} v{d.get('version_no', '-')}",
                 "计划 " + " → ".join(s["tool"] for s in res["plan"])]

        for r in res["results"]:
            mark = "OK" if r["ok"] else "需审核"
            detail = r.get("result") if r["ok"] else r.get("error")
            rendered = (self._format_tool_result(r["tool"], detail) if r["ok"] else str(detail))
            lines.append(f"[{mark}] {r['tool']}: {rendered}")
            if not r["ok"] and r["tool"] == "creative.run":
                self._review_violation(detail)

        self._chat_append("智能体", "\n".join(lines))

        # 自动生成并播放语音
        if res.get("results"):
            for r in res["results"]:
                if r["tool"] == "creative.run" and r["ok"] and isinstance(r["result"], dict):
                    path = r["result"].get("path")
                    if path and os.path.exists(path):
                        # 读取纯文本
                        with open(path, "r", encoding="utf-8") as f:
                            content = f.read().replace("[记忆体创造力模块生成]", "").strip()
                        # 生成语音文件
                        audio_path = path.replace(".txt", ".wav")
                        try:
                            generate_voice(content[:200], audio_path, seed=2024) # 限制200字防止太慢
                            self.player.setSource(QUrl.fromLocalFile(os.path.abspath(audio_path)))
                            self.player.play()
                        except Exception as e:
                            print(f"语音生成失败: {e}")

    def _review_violation(self, detail: dict):
        if not isinstance(detail, dict) or "task_uid" not in detail: return
        out_uid = detail.get("output_uid")
        if not out_uid: return
        ans = QMessageBox.question(self, "违规拦截", f"生成的内容触碰了底线被拦截。\n是否强行发布？(需人工承担责任)",
                                   QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if ans == QMessageBox.StandardButton.Yes:
            try:
                from creative_check import publish
                publish(self.conn, out_uid, approver_id=self.current_agent())
                QMessageBox.information(self, "已放行", "内容已强制发布。")
            except Exception as e:
                QMessageBox.warning(self, "发布失败", str(e))

    def _guard(self, fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as e:
            QMessageBox.critical(self, "操作失败", f"{type(e).__name__}: {e}")
            self.statusBar().showMessage(f"失败: {e}")
            return None

    def _log(self, text: str) -> None:
        self.mig_log.append(text)

    def _about(self) -> None:
        QMessageBox.about(self, "关于 PMM",
                          "PMM 个人记忆体\n界面与 CAD 主程序同一套 PySide6 暗色主题\nE2 迁移 / E3 授权文件与死亡标记 已接通")


class EternityReportDialog(QDialog):
    def __init__(self, parent, text: str):
        super().__init__(parent)
        self.setWindowTitle("永生报告")
        self.resize(780, 680)
        lay = QVBoxLayout(self)
        view = QTextEdit()
        view.setReadOnly(True)
        view.setFont(QFont("Consolas", 9))
        view.setPlainText(text)
        lay.addWidget(view, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(QPushButton("关闭", clicked=self.accept))
        lay.addLayout(row)


class MemoryDetailDialog(QDialog):
    def __init__(self, parent, conn, agent_uid: str, memory):
        super().__init__(parent)
        self.setWindowTitle(f"记忆详情 — {memory['title']}")
        self.resize(900, 660)
        self.conn = conn
        self.agent_uid = agent_uid
        self.memory = memory
        self._media: list = []

        lay = QVBoxLayout(self)
        title = QLabel(memory["title"])
        tf = title.font()
        tf.setPointSize(15)
        tf.setBold(True)
        title.setFont(tf)
        lay.addWidget(title)
        head = QLabel(
            f"类型 {memory['memory_type']}    时间 {memory['event_time'] or '-'}    隐私 {memory['privacy_level']}    版本 v{memory['version_no']}")
        lay.addWidget(head)

        lay.addWidget(QLabel("正文（多行文本，编辑后点「保存正文」）"))
        self.body = QTextEdit()
        self.body.setPlainText(memory["content_summary"] or "")
        lay.addWidget(self.body, 2)

        lay.addWidget(QLabel("媒体（图片 / 音频 / 视频 / 文档）"))
        split = QSplitter(Qt.Orientation.Horizontal)
        self.media_list = QListWidget()
        self.media_list.currentRowChanged.connect(self._preview)
        split.addWidget(self.media_list)
        self.preview = QLabel("选择左侧媒体预览；音频/视频点「打开」用系统播放器")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(240)
        self.preview.setStyleSheet("background:#3A3A3A; color:#8B949E;")
        split.addWidget(self.preview)
        split.setSizes([320, 540])
        lay.addWidget(split, 3)

        row = QHBoxLayout()
        row.addWidget(QPushButton("保存正文", clicked=self._save))
        row.addWidget(QPushButton("添加媒体…", clicked=self._add_media))
        row.addWidget(QPushButton("打开", clicked=self._open_media))
        row.addWidget(QPushButton("校验", clicked=self._verify_media))
        row.addWidget(QPushButton("删除媒体", clicked=self._remove_media))
        row.addStretch(1)
        row.addWidget(QPushButton("关闭", clicked=self.accept))
        lay.addLayout(row)
        self._refresh_media()

    def _refresh_media(self) -> None:
        self._media = list(api_list_media(self.conn, self.memory["memory_uid"]))
        self.media_list.clear()
        for m in self._media:
            item = QListWidgetItem(f"[{m['media_type']}] {Path(m['original_uri']).name}")
            item.setData(Qt.ItemDataRole.UserRole, m["media_uid"])
            thumb = m["thumbnail_uri"]
            if thumb and Path(thumb).exists(): item.setIcon(QIcon(thumb))
            self.media_list.addItem(item)
        self.preview.setPixmap(QPixmap())
        self.preview.setText(f"共 {len(self._media)} 个媒体" if self._media else "（没有媒体）")

    def _current_media(self):
        row = self.media_list.currentRow()
        return self._media[row] if 0 <= row < len(self._media) else None

    def _preview(self, _row: int = -1) -> None:
        m = self._current_media()
        if not m: return
        thumb = m["thumbnail_uri"]
        if m["media_type"] == "photo" and thumb and Path(thumb).exists():
            pix = QPixmap(thumb)
            self.preview.setPixmap(
                pix.scaled(540, 300, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        else:
            self.preview.setPixmap(QPixmap())
            self.preview.setText(f"{m['media_type']} · {m['original_uri']}")

    def _save(self) -> None:
        try:
            api_update_memory(self.conn, self.agent_uid, self.agent_uid, self.memory["memory_uid"],
                              content_summary=self.body.toPlainText())
        except Exception as e:
            QMessageBox.critical(self, "保存失败", f"{type(e).__name__}: {e}")
            return
        QMessageBox.information(self, "已保存", "正文已更新（版本号 +1）")

    def _add_media(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择媒体文件", "",
                                              "媒体 (*.jpg *.jpeg *.png *.gif *.webp *.bmp *.mp4 *.mov *.avi *.mkv *.webm *.mp3 *.wav *.m4a *.flac *.ogg *.pdf *.txt)")
        if not path: return
        try:
            mid = api_attach_media(self.conn, self.agent_uid, self.memory["memory_uid"], path)
        except Exception as e:
            QMessageBox.critical(self, "挂载失败", f"{type(e).__name__}: {e}")
            return
        self._refresh_media()
        QMessageBox.information(self, "已挂载", f"媒体: {mid}")

    def _open_media(self) -> None:
        m = self._current_media()
        if m: QDesktopServices.openUrl(QUrl.fromLocalFile(m["original_uri"]))

    def _verify_media(self) -> None:
        m = self._current_media()
        if not m: return
        res = api_verify_media(self.conn, m["media_uid"])
        if res["ok"]:
            QMessageBox.information(self, "校验通过", f"{m['media_uid']}\nSHA256 一致")
        else:
            QMessageBox.warning(self, "校验失败", res["reason"])

    def _remove_media(self) -> None:
        m = self._current_media()
        if not m: return
        if QMessageBox.question(self, "删除媒体",
                                f"删除 {m['media_uid']} 及其文件？") != QMessageBox.StandardButton.Yes: return
        try:
            api_remove_media(self.conn, m["media_uid"], delete_file=True)
        except Exception as e:
            QMessageBox.critical(self, "删除失败", f"{type(e).__name__}: {e}")
            return
        self._refresh_media()


class MemoryDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("添加记忆")
        self.resize(560, 380)
        lay = QVBoxLayout(self)
        self.title_edit = QLineEdit()
        self.type_combo = QComboBox()
        self.type_combo.addItems(MEMORY_TYPES)
        self.time_edit = QLineEdit()
        self.time_edit.setPlaceholderText("YYYY-MM-DD，可空")
        self.content_edit = QTextEdit()
        self.content_edit.setPlaceholderText("内容摘要：人物、地点、当时的细节")
        self.content_edit.setMaximumHeight(120)
        for label, widget in (("标题", self.title_edit), ("类型", self.type_combo), ("发生时间", self.time_edit),
                              ("内容摘要", self.content_edit)):
            lay.addWidget(QLabel(label))
            lay.addWidget(widget)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)


class DocDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("登记授权文件")
        self.resize(520, 260)
        lay = QVBoxLayout(self)
        self.type_combo = QComboBox()
        for key in sorted(VALID_DOC_TYPES):
            self.type_combo.addItem(DOC_TYPE_CN.get(key, key), key)
        file_row = QHBoxLayout()
        self.file_edit = QLineEdit()
        file_row.addWidget(self.file_edit, 1)
        browse = QPushButton("浏览…")
        browse.clicked.connect(self._browse)
        file_row.addWidget(browse)
        self.signed_edit = QLineEdit()
        self.effective_edit = QLineEdit()
        self.effective_edit.setPlaceholderText("YYYY-MM-DD，可空")
        self.expires_edit = QLineEdit()
        self.expires_edit.setPlaceholderText("YYYY-MM-DD，可空（空=永不到期）")
        lay.addWidget(QLabel("类型"))
        lay.addWidget(self.type_combo)
        lay.addWidget(QLabel("文件（可空）"))
        lay.addLayout(file_row)
        lay.addWidget(QLabel("签署人"))
        lay.addWidget(self.signed_edit)
        lay.addWidget(QLabel("生效日"))
        lay.addWidget(self.effective_edit)
        lay.addWidget(QLabel("到期日"))
        lay.addWidget(self.expires_edit)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "选择授权文件")
        if path: self.file_edit.setText(path)


class SessionHistoryDialog(QDialog):
    def __init__(self, parent, conn, agent_uid: str):
        super().__init__(parent)
        self.setWindowTitle("会话历史")
        self.resize(820, 620)
        self.conn = conn
        self.agent_uid = agent_uid
        self.selected: Optional[dict] = None
        self._sessions = api_list_agent_sessions(conn, agent_uid, 100)

        lay = QVBoxLayout(self)
        self.table = QTableWidget(len(self._sessions), 5)
        self.table.setHorizontalHeaderLabels(("时间", "次数", "模式", "状态", "目标"))
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        for i, r in enumerate(self._sessions):
            for j, v in enumerate((r["created_at"], f"×{r['run_count']}", r["mode"], r["status"], r["title"])):
                self.table.setItem(i, j, QTableWidgetItem(str(v)))
        self.table.itemSelectionChanged.connect(self._preview)
        self.table.doubleClicked.connect(lambda *_: self._take())
        lay.addWidget(self.table, 1)

        self.preview = QTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText("选中一条会话查看消息")
        lay.addWidget(self.preview, 1)

        row = QHBoxLayout()
        row.addStretch(1)
        self.load_btn = QPushButton("载入", clicked=self._take)
        self.load_btn.setEnabled(False)
        row.addWidget(self.load_btn)
        row.addWidget(QPushButton("关闭", clicked=self.reject))
        lay.addLayout(row)
        if self._sessions: self.table.selectRow(0)

    def _preview(self) -> None:
        i = self.table.currentRow()
        if i < 0 or i >= len(self._sessions): return
        s = self._sessions[i]
        lines = [f"{s['session_uid']}  [{s['mode']}/{s['status']}]  ×{s['run_count']}", f"创建: {s['created_at']}",
                 f"更新: {s.get('updated_at') or s['created_at']}", ""]
        for m in s["messages"]: lines += [f"[{m['role']}]", m["text"], ""]
        self.preview.setPlainText("\n".join(lines))
        self.load_btn.setEnabled(True)

    def _take(self) -> None:
        i = self.table.currentRow()
        if i < 0 or i >= len(self._sessions): return
        self.selected = self._sessions[i]
        self.accept()


class KnowledgeDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("新增知识")
        self.resize(560, 400)
        lay = QVBoxLayout(self)
        self.uid_edit = QLineEdit()
        self.uid_edit.setPlaceholderText("唯一编号，如 k-photo-archive")
        self.tags_edit = QLineEdit()
        self.tags_edit.setPlaceholderText("逗号分隔，如 记忆整理,照片")
        self.text_edit = QTextEdit()
        self.text_edit.setPlaceholderText("稳定规则正文（不要写个案事实）")
        for label, widget in (("编号", self.uid_edit), ("标签", self.tags_edit), ("正文", self.text_edit)):
            lay.addWidget(QLabel(label))
            lay.addWidget(widget)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)


class PackMarkDialog(QDialog):
    def __init__(self, parent, package_id: str):
        super().__init__(parent)
        self.setWindowTitle(f"标记能力包 {package_id}")
        self.resize(480, 220)
        lay = QVBoxLayout(self)
        self.tags_edit = QLineEdit()
        self.tags_edit.setPlaceholderText("逗号分隔，如 家族,核心")
        self.note_edit = QLineEdit()
        self.note_edit.setPlaceholderText("备注，如 张三能力包 v1，永久保留")
        for label, widget in (("标签", self.tags_edit), ("备注", self.note_edit)):
            lay.addWidget(QLabel(label))
            lay.addWidget(widget)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)


def _load_cjk_fonts() -> None:
    try:
        from PySide6.QtGui import QFontDatabase
    except Exception:
        return
    windir = os.environ.get("WINDIR", r"C:\Windows")
    for name in ("msyh.ttc", "msyhbd.ttc", "simhei.ttf", "simsun.ttc"):
        path = os.path.join(windir, "Fonts", name)
        if os.path.exists(path): QFontDatabase.addApplicationFont(path)


# ============================================================
# 主密码闸门（启动时解锁 / 首次设置）
# ============================================================

class PasswordDialog(QDialog):
    """启动解锁对话框；setup=True 时为首次设置。"""

    def __init__(self, setup: bool = False, parent=None):
        super().__init__(parent)
        self._setup = setup
        self.setWindowTitle("设置主密码" if setup else "PMM 已锁定")
        self.setModal(True)
        self.setMinimumWidth(400)

        lay = QVBoxLayout(self)
        tip = QLabel(
            "首次使用，请设置本地主密码（至少 6 位）。\n"
            "忘记后只能删除 data/pmm_auth.json 重置（记忆库不受影响）。"
            if setup else "请输入主密码以解锁个人记忆体。")
        tip.setWordWrap(True)
        lay.addWidget(tip)

        self.pwd = QLineEdit()
        self.pwd.setEchoMode(QLineEdit.EchoMode.Password)
        self.pwd.setPlaceholderText("主密码")
        lay.addWidget(self.pwd)

        self.pwd2 = None
        if setup:
            self.pwd2 = QLineEdit()
            self.pwd2.setEchoMode(QLineEdit.EchoMode.Password)
            self.pwd2.setPlaceholderText("再输入一次")
            lay.addWidget(self.pwd2)

        self.msg = QLabel("")
        self.msg.setStyleSheet("color:#e06c75;")
        self.msg.setWordWrap(True)
        lay.addWidget(self.msg)

        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("退出")
        ok = QPushButton("确定")
        ok.setDefault(True)
        cancel.clicked.connect(self.reject)
        ok.clicked.connect(self._submit)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay.addLayout(row)
        self.pwd.setFocus()

    def _submit(self) -> None:
        pwd = self.pwd.text()
        if self._setup:
            if len(pwd) < auth_utils.MIN_LENGTH:
                self.msg.setText(f"主密码至少 {auth_utils.MIN_LENGTH} 位")
                return
            if pwd != self.pwd2.text():
                self.msg.setText("两次输入不一致")
                return
            try:
                auth_utils.setup_password(pwd)
            except Exception as e:
                self.msg.setText(str(e))
                return
            self.accept()
            return

        if auth_utils.verify_password(pwd):
            self.accept()
            return
        left = auth_utils.lock_remaining()
        self.msg.setText(f"密码错误，已锁定 {int(left)} 秒" if left > 0 else "密码错误")
        self.pwd.clear()
        self.pwd.setFocus()


def _ensure_unlocked() -> bool:
    """返回 False 表示用户放弃解锁，调用方应退出。"""
    setup = not auth_utils.is_initialized()
    return PasswordDialog(setup=setup).exec() == QDialog.DialogCode.Accepted


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="pmm-ui", description="PMM 主界面（PySide6）")
    ap.add_argument("--selfcheck", action="store_true", help="离屏构建并刷新后退出")
    ap.add_argument("--screenshot", metavar="PNG", help="离屏截图后退出")
    ap.add_argument("--tab", type=int, default=0, help="截图页签序号（0=记忆）")
    ap.add_argument("--goal", default=None, help="截图前先跑一句智能体目标（用于演示）")
    ap.add_argument("--bio", action="store_true", help="配合 --goal：用仿生流水执行而不是普通执行")
    ap.add_argument("--detail", metavar="MEM-UID", default=None, help="截图记忆详细页（指定 memory_uid）")
    ap.add_argument("--report", action="store_true", help="截图永生报告")
    ap.add_argument("--history", action="store_true", help="截图会话历史")
    args = ap.parse_args(argv)

    if args.selfcheck or args.screenshot:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    if os.name == "nt":
        from paths import app_path
        font_dir = app_path("assets", "fonts")
        font_dir.mkdir(parents=True, exist_ok=True)
        os.environ.setdefault("QT_QPA_FONTDIR", str(font_dir))

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    _load_cjk_fonts()
    app.setFont(QFont("Microsoft YaHei UI", 9))

    # 主密码闸门：离屏自检/截图不弹窗，便于自动化验证
    if not (args.selfcheck or args.screenshot):
        if not _ensure_unlocked():
            return 3

    win = PmmMainWindow()
    win.setStyleSheet(DARK_QSS)

    if args.selfcheck:
        print(
            f"✓ Qt 界面自检: 主体 {len(win.persons)} 个, 载体 {len(win.carriers)} 个, 当前主体 {win.current_agent() or '-'}")
        return 0

    if args.screenshot:
        win.tabs.setCurrentIndex(args.tab)
        if win.memory_table.rowCount(): win.memory_table.selectRow(0)
        if args.report:
            text = win._guard(api_eternity_report_text, win.conn, win.current_agent())
            if not text: return 2
            dlg = EternityReportDialog(win, text)
            dlg.show()
            app.processEvents()
            pix = dlg.grab()
            pix.save(args.screenshot)
            print(f"截图已保存: {args.screenshot} ({pix.width()}x{pix.height()})")
            dlg.close()
            return 0
        if args.history:
            dlg = SessionHistoryDialog(win, win.conn, win.current_agent())
            dlg.show()
            app.processEvents()
            pix = dlg.grab()
            pix.save(args.screenshot)
            print(f"截图已保存: {args.screenshot} ({pix.width()}x{pix.height()})")
            dlg.close()
            return 0
        if args.detail:
            mem = next((m for m in win._memories if m["memory_uid"] == args.detail), None)
            if not mem:
                print(f"✗ 找不到记忆: {args.detail}")
                return 2
            dlg = MemoryDetailDialog(win, win.conn, win.current_agent(), mem)
            dlg.show()
            if dlg.media_list.count(): dlg.media_list.setCurrentRow(0)
            app.processEvents()
            pix = dlg.grab()
            pix.save(args.screenshot)
            print(f"截图已保存: {args.screenshot} ({pix.width()}x{pix.height()})")
            dlg.close()
            return 0
        if args.goal and win.current_agent():
            win.goal_edit.setText(args.goal)
            if args.bio:
                res = win._guard(api_bionic_run, win.conn, win.current_agent(), args.goal)
                if res:
                    win._chat_append("你", args.goal)
                    win._render_bio(res)
            else:
                win.agent_run()
        win.show()
        app.processEvents()
        pix = win.grab()
        pix.save(args.screenshot)
        print(f"截图已保存: {args.screenshot} ({pix.width()}x{pix.height()})")
        return 0

    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())