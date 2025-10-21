"""
Main Window UI - Enhanced with Sortable Columns & Color Coding
Numeric sorting, profit coloring, ve signal priority sorting
CRASH FIX: Thread safety, memory management, exception handling
"""

import sys
from pathlib import Path
from typing import Dict, Any, List, Optional
from datetime import datetime
from collections import defaultdict
import traceback
import logging

from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QTableWidget, QTableWidgetItem, QPushButton, QLabel, QLineEdit,
    QComboBox, QSlider, QSpinBox, QTextEdit, QTabWidget, QGroupBox,
    QSplitter, QHeaderView, QAbstractItemView, QProgressBar,
    QStatusBar, QMenuBar, QToolBar, QMessageBox, QFileDialog,
    QApplication
)
from PyQt6.QtCore import Qt, pyqtSignal, QTimer, QThread, pyqtSlot, QMutex, QMutexLocker
from PyQt6.QtGui import QFont, QPixmap, QIcon, QAction, QColor

# Logging setup for debugging
logging.basicConfig(level=logging.DEBUG)
logger = logging.getLogger(__name__)

class NumericTableWidgetItem(QTableWidgetItem):
    """Numeric sorting için özel QTableWidgetItem"""
    def __init__(self, text, numeric_value=0):
        super().__init__(text)
        self.numeric_value = numeric_value
    
    def __lt__(self, other):
        try:
            if isinstance(other, NumericTableWidgetItem):
                return self.numeric_value < other.numeric_value
            return super().__lt__(other)
        except Exception:
            return False

class SignalTableWidgetItem(QTableWidgetItem):
    """Signal priority sorting için özel item"""
    SIGNAL_PRIORITY = {
        'STRONG BUY': 0,
        'BUY': 1,
        'NEUTRAL': 2,
        'WAIT': 3,
        "DON'T BUY": 4,
        'NO DATA': 5
    }
    
    def __init__(self, text, signal):
        super().__init__(text)
        self.signal = signal
        self.priority = self.SIGNAL_PRIORITY.get(signal, 6)
    
    def __lt__(self, other):
        try:
            if isinstance(other, SignalTableWidgetItem):
                return self.priority < other.priority
            return super().__lt__(other)
        except Exception:
            return False

class TimestampTableWidgetItem(QTableWidgetItem):
    """Timestamp sorting için özel item"""
    def __init__(self, text, timestamp=0):
        super().__init__(text)
        self.timestamp = timestamp
    
    def __lt__(self, other):
        try:
            if isinstance(other, TimestampTableWidgetItem):
                return self.timestamp < other.timestamp
            return super().__lt__(other)
        except Exception:
            return False

class DataRefreshWorker(QThread):
    """Background thread for database queries to prevent UI blocking"""
    # Signals
    data_ready = pyqtSignal(list)
    error_occurred = pyqtSignal(str)
    
    def __init__(self, database, limit=1000):
        super().__init__()
        self.database = database
        self.limit = limit
        self._running = True
    
    def run(self):
        """Run database query in background"""
        try:
            if not self._running:
                return
            
            # Query database in background thread
            all_data = self.database.get_all_players(limit=self.limit) or []
            
            if self._running:
                # Send results to UI thread
                self.data_ready.emit(all_data)
                
        except Exception as e:
            logger.error(f"DataRefreshWorker error: {e}")
            self.error_occurred.emit(str(e))
    
    def stop(self):
        """Stop the worker"""
        self._running = False

class EnhancedMainWindow(QMainWindow):
    """Enhanced ana pencere - sortable columns ve color coding ile"""
    # Signals
    scraper_control_requested = pyqtSignal()
    config_changed = pyqtSignal(str, object)
    manual_refresh_requested = pyqtSignal()
    export_requested = pyqtSignal(str)
    investment_dashboard_requested = pyqtSignal()

    def __init__(self, config, database):
        super().__init__()
        self.config = config
        self.database = database

        # Thread safety
        self.data_mutex = QMutex()
        self.ui_mutex = QMutex()
        
        # UI state - thread safe
        self._current_data = []
        self._filtered_data = []
        self._displayed_data = []
        self.sort_column = 0
        self.sort_order = Qt.SortOrder.AscendingOrder
        self._last_sorted_section = None
        
        # Flags for preventing race conditions
        self._updating_table = False
        self._refresh_in_progress = False
        self._closing = False

        # Performance settings
        self.batch_size = 100
        self.update_pending = False
        self.last_filter_time = 0

        # Data deduplication cache
        self.url_to_data = {}
        self._last_fingerprint = None
        
        # Incremental table update cache
        self.url_to_row = {}  # Map URL to table row index
        self._last_displayed_urls = set()  # Track what's currently in table

        # Error handling
        self.error_count = 0
        self.max_errors = 5
        
        # Background worker for database queries
        self.refresh_worker = None

        try:
            # Setup UI
            self.setup_ui()
            self.setup_timers()
            self.setup_signals()

            # Load initial data
            QTimer.singleShot(100, self.safe_refresh_display)
            
        except Exception as e:
            logger.error(f"Init error: {e}")
            self.handle_critical_error("Initialization failed", e)

    # ---------------- Properties for thread safety ----------------
    @property
    def current_data(self):
        with QMutexLocker(self.data_mutex):
            return self._current_data.copy()
    
    @current_data.setter
    def current_data(self, value):
        with QMutexLocker(self.data_mutex):
            self._current_data = value.copy() if value else []
    
    @property
    def filtered_data(self):
        with QMutexLocker(self.data_mutex):
            return self._filtered_data.copy()
    
    @filtered_data.setter
    def filtered_data(self, value):
        with QMutexLocker(self.data_mutex):
            self._filtered_data = value.copy() if value else []
    
    @property
    def displayed_data(self):
        with QMutexLocker(self.data_mutex):
            return self._displayed_data.copy()
    
    @displayed_data.setter
    def displayed_data(self, value):
        with QMutexLocker(self.data_mutex):
            self._displayed_data = value.copy() if value else []

    # ---------------- Error handling ----------------
    def handle_critical_error(self, message, exception=None):
        """Critical error handler"""
        self.error_count += 1
        error_msg = f"{message}"
        if exception:
            error_msg += f": {str(exception)}"
        
        logger.error(f"Critical error {self.error_count}: {error_msg}")
        if exception:
            logger.error(traceback.format_exc())
        
        try:
            self.status_message.setText(f"HATA: {error_msg}")
        except:
            pass
        
        if self.error_count >= self.max_errors:
            try:
                QMessageBox.critical(
                    self, "Kritik Hata",
                    f"Çok fazla hata oluştu. Uygulama kapatılacak.\n\nSon hata: {error_msg}"
                )
                self.close()
            except:
                sys.exit(1)

    def safe_call(self, func, *args, **kwargs):
        """Güvenli fonksiyon çağrısı"""
        try:
            if self._closing:
                return None
            return func(*args, **kwargs)
        except Exception as e:
            logger.error(f"Safe call failed for {func.__name__}: {e}")
            return None

    # ---------------- UI ----------------
    def setup_ui(self):
        """UI kurulumu"""
        try:
            self.setWindowTitle("FUT Market Monitor - Enhanced")
            self.setMinimumSize(1200, 800)
            self.resize(1400, 900)

            central_widget = QWidget()
            self.setCentralWidget(central_widget)

            main_layout = QVBoxLayout(central_widget)

            self.create_menu_bar()
            self.create_toolbar()
            self.create_main_content(main_layout)
            self.create_status_bar()
            self.apply_dark_theme()
            
        except Exception as e:
            self.handle_critical_error("UI setup failed", e)

    def create_menu_bar(self):
        try:
            menubar = self.menuBar()

            file_menu = menubar.addMenu('Dosya')
            export_action = QAction('CSV Dışa Aktar', self)
            export_action.triggered.connect(lambda: self.safe_call(self.export_data, 'csv'))
            file_menu.addAction(export_action)
            file_menu.addSeparator()
            exit_action = QAction('Çıkış', self)
            exit_action.triggered.connect(self.safe_close)
            file_menu.addAction(exit_action)

            tools_menu = menubar.addMenu('Araçlar')
            refresh_action = QAction('Manuel Yenile', self)
            refresh_action.triggered.connect(lambda: self.safe_call(self.manual_refresh_requested.emit))
            tools_menu.addAction(refresh_action)
            clear_cache_action = QAction('Cache Temizle', self)
            clear_cache_action.triggered.connect(lambda: self.safe_call(self.clear_cache))
            tools_menu.addAction(clear_cache_action)
            tools_menu.addSeparator()
            investment_action = QAction('Investment Dashboard', self)
            investment_action.triggered.connect(lambda: self.safe_call(self.open_investment_dashboard))
            tools_menu.addAction(investment_action)

            view_menu = menubar.addMenu('Görünüm')
            limit_action = QAction('Sadece İlk 100 Kayıt', self)
            limit_action.setCheckable(True)
            limit_action.setChecked(True)
            limit_action.toggled.connect(lambda checked: self.safe_call(self.toggle_limit_view, checked))
            view_menu.addAction(limit_action)

            help_menu = menubar.addMenu('Yardım')
            about_action = QAction('Hakkında', self)
            about_action.triggered.connect(lambda: self.safe_call(self.show_about))
            help_menu.addAction(about_action)
            
        except Exception as e:
            logger.error(f"Menu bar creation failed: {e}")

    def create_toolbar(self):
        try:
            toolbar = QToolBar()
            self.addToolBar(toolbar)

            self.scraper_btn = QPushButton("▶ Scraper Başlat")
            self.scraper_btn.clicked.connect(lambda: self.safe_call(self.scraper_control_requested.emit))
            self.scraper_btn.setStyleSheet("""
                QPushButton {
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                        stop:0 #27ae60, stop:1 #229954);
                    color: white;
                    border: none;
                    padding: 10px 24px;
                    font-weight: bold;
                    border-radius: 6px;
                    font-size: 12px;
                }
                QPushButton:hover {
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                        stop:0 #2ecc71, stop:1 #27ae60);
                    border: 1px solid #2ecc71;
                }
                QPushButton:pressed {
                    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                        stop:0 #229954, stop:1 #1e8449);
                }
            """)
            toolbar.addWidget(self.scraper_btn)

            toolbar.addSeparator()
            self.perf_label = QLabel("0 gösterilen / 0 toplam")
            toolbar.addWidget(self.perf_label)
            toolbar.addSeparator()

            refresh_btn = QPushButton("Yenile")
            refresh_btn.clicked.connect(lambda: self.safe_call(self.manual_refresh_requested.emit))
            toolbar.addWidget(refresh_btn)

            export_btn = QPushButton("CSV Dışa Aktar")
            export_btn.clicked.connect(lambda: self.safe_call(self.export_data, 'csv'))
            toolbar.addWidget(export_btn)
            
        except Exception as e:
            logger.error(f"Toolbar creation failed: {e}")

    def create_main_content(self, main_layout):
        try:
            splitter = QSplitter(Qt.Orientation.Horizontal)
            main_layout.addWidget(splitter)
            self.create_left_panel(splitter)
            self.create_right_panel(splitter)
            splitter.setSizes([300, 1100])
        except Exception as e:
            self.handle_critical_error("Main content creation failed", e)

    def create_left_panel(self, parent):
        try:
            left_widget = QWidget()
            parent.addWidget(left_widget)
            layout = QVBoxLayout(left_widget)

            status_group = QGroupBox("📡 Sistem Durumu")
            layout.addWidget(status_group)
            status_layout = QGridLayout(status_group)
            self.status_scraper = QLabel("⏹ Durduruldu")
            self.status_scraper.setStyleSheet("color: #95a5a6; font-weight: bold;")
            self.status_players = QLabel("0")
            self.status_players.setStyleSheet("color: #3498db; font-weight: bold; font-size: 13px;")
            self.status_strong_buy = QLabel("0")
            self.status_strong_buy.setStyleSheet("color: #2ecc71; font-weight: bold; font-size: 13px;")
            self.status_last_update = QLabel("Hiç")
            self.status_last_update.setStyleSheet("color: #95a5a6; font-size: 10px;")

            scraper_label = QLabel("Scraper:")
            scraper_label.setStyleSheet("color: #95a5a6; font-size: 10px;")
            players_label = QLabel("Toplam Oyuncu:")
            players_label.setStyleSheet("color: #95a5a6; font-size: 10px;")
            sb_label = QLabel("Strong Buy:")
            sb_label.setStyleSheet("color: #95a5a6; font-size: 10px;")
            update_label = QLabel("Son Güncelleme:")
            update_label.setStyleSheet("color: #95a5a6; font-size: 10px;")

            status_layout.addWidget(scraper_label, 0, 0)
            status_layout.addWidget(self.status_scraper, 0, 1)
            status_layout.addWidget(players_label, 1, 0)
            status_layout.addWidget(self.status_players, 1, 1)
            status_layout.addWidget(sb_label, 2, 0)
            status_layout.addWidget(self.status_strong_buy, 2, 1)
            status_layout.addWidget(update_label, 3, 0)
            status_layout.addWidget(self.status_last_update, 3, 1)

            perf_group = QGroupBox("⚡ Performans")
            layout.addWidget(perf_group)
            perf_layout = QGridLayout(perf_group)
            self.perf_duplicates = QLabel("0")
            self.perf_duplicates.setStyleSheet("color: #e67e22; font-weight: bold;")
            self.perf_filtered = QLabel("0")
            self.perf_filtered.setStyleSheet("color: #3498db; font-weight: bold;")
            self.perf_displayed = QLabel("0")
            self.perf_displayed.setStyleSheet("color: #2ecc71; font-weight: bold;")

            dup_label = QLabel("Duplicate:")
            dup_label.setStyleSheet("color: #95a5a6; font-size: 10px;")
            filt_label = QLabel("Filtreli:")
            filt_label.setStyleSheet("color: #95a5a6; font-size: 10px;")
            disp_label = QLabel("Gösterilen:")
            disp_label.setStyleSheet("color: #95a5a6; font-size: 10px;")

            perf_layout.addWidget(dup_label, 0, 0)
            perf_layout.addWidget(self.perf_duplicates, 0, 1)
            perf_layout.addWidget(filt_label, 1, 0)
            perf_layout.addWidget(self.perf_filtered, 1, 1)
            perf_layout.addWidget(disp_label, 2, 0)
            perf_layout.addWidget(self.perf_displayed, 2, 1)

            filter_group = QGroupBox("🔍 Filtreler")
            layout.addWidget(filter_group)
            filter_layout = QVBoxLayout(filter_group)

            filter_layout.addWidget(QLabel("Fiyat Aralığı:"))
            price_layout = QHBoxLayout()
            self.price_min = QSpinBox(); self.price_min.setRange(0, 1_000_000); self.price_min.setValue(0)
            self.price_min.valueChanged.connect(lambda: self.safe_call(self.schedule_filter_update))
            self.price_max = QSpinBox(); self.price_max.setRange(0, 2_000_000); self.price_max.setValue(100_000)
            self.price_max.valueChanged.connect(lambda: self.safe_call(self.schedule_filter_update))
            price_layout.addWidget(self.price_min); price_layout.addWidget(QLabel("-")); price_layout.addWidget(self.price_max)
            filter_layout.addLayout(price_layout)

            filter_layout.addWidget(QLabel("Sinyal:"))
            self.signal_filter = QComboBox()
            self.signal_filter.addItems(["Tümü", "STRONG BUY", "BUY", "NEUTRAL", "WAIT", "DON'T BUY"])
            self.signal_filter.currentTextChanged.connect(lambda: self.safe_call(self.schedule_filter_update))
            filter_layout.addWidget(self.signal_filter)

            filter_layout.addWidget(QLabel("Minimum Kâr:"))
            self.min_profit = QSpinBox()
            self.min_profit.setRange(-500_000, 500_000); self.min_profit.setValue(-50_000)
            self.min_profit.setSuffix(" coins")
            self.min_profit.valueChanged.connect(lambda: self.safe_call(self.schedule_filter_update))
            filter_layout.addWidget(self.min_profit)

            self.remove_duplicates = QPushButton("Duplicate Temizle")
            self.remove_duplicates.clicked.connect(lambda: self.safe_call(self.remove_duplicate_data))
            filter_layout.addWidget(self.remove_duplicates)

            settings_group = QGroupBox("⚙️ Ayarlar")
            layout.addWidget(settings_group)
            settings_layout = QVBoxLayout(settings_group)

            settings_layout.addWidget(QLabel("Maksimum Gösterim:"))
            self.display_limit = QSpinBox()
            self.display_limit.setRange(10, 1000); self.display_limit.setValue(100)
            self.display_limit.valueChanged.connect(lambda: self.safe_call(self.apply_filters))
            settings_layout.addWidget(self.display_limit)

            settings_layout.addWidget(QLabel("Yenileme Süresi (saniye):"))
            self.refresh_interval = QSpinBox()
            self.refresh_interval.setRange(5, 300); self.refresh_interval.setValue(30)
            self.refresh_interval.valueChanged.connect(lambda v: self.safe_call(self._apply_refresh_interval, v))
            settings_layout.addWidget(self.refresh_interval)

            layout.addStretch()
            
        except Exception as e:
            self.handle_critical_error("Left panel creation failed", e)

    def create_right_panel(self, parent):
        try:
            right_widget = QWidget()
            parent.addWidget(right_widget)
            layout = QVBoxLayout(right_widget)

            header_layout = QHBoxLayout()
            self.table_title = QLabel("📊 MARKET VERİLERİ")
            self.table_title.setFont(QFont("Segoe UI", 14, QFont.Weight.Bold))
            self.table_title.setStyleSheet("""
                color: #3498db;
                padding: 10px;
                letter-spacing: 1px;
            """)
            header_layout.addWidget(self.table_title)
            header_layout.addStretch()
            self.table_stats = QLabel("0 oyuncu")
            self.table_stats.setStyleSheet("""
                color: #95a5a6;
                font-size: 11px;
                padding: 5px 10px;
                background-color: rgba(52, 152, 219, 0.1);
                border-radius: 5px;
            """)
            header_layout.addWidget(self.table_stats)
            layout.addLayout(header_layout)

            self.create_data_table(layout)

            self.progress_bar = QProgressBar(); self.progress_bar.setVisible(False)
            layout.addWidget(self.progress_bar)
            
        except Exception as e:
            self.handle_critical_error("Right panel creation failed", e)

    def create_data_table(self, layout):
        """Custom sorting (Qt internal sorting kapalı)"""
        try:
            self.table = QTableWidget()
            layout.addWidget(self.table)

            self.table.setAlternatingRowColors(True)
            self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            self.table.setSortingEnabled(False)
            self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)

            self.table.verticalHeader().setVisible(False)
            self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerItem)
            self.table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)

            columns = [
                "Sinyal", "Oyuncu", "En Düşük", "Vergi Sonrası",
                "P1 Kâr", "Sonraki #1", "P2 Kâr", "Sonraki #2",
                "P3 Kâr", "Sonraki #3", "P4 Kâr", "Sonraki #4",
                "Avg Kâr", "Min Satış", "Avg Satış", "Max Satış",
                "Strong Buy Fiyat", "Son Güncelleme"
            ]
            self.table.setColumnCount(len(columns))
            self.table.setHorizontalHeaderLabels(columns)

            header = self.table.horizontalHeader()
            header.setStretchLastSection(True)
            column_widths = [80, 150, 90, 90, 80, 90, 80, 90, 80, 90, 80, 90, 80, 80, 80, 80, 100, 120]
            for i, w in enumerate(column_widths):
                self.table.setColumnWidth(i, w)

            self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.table.customContextMenuRequested.connect(lambda pos: self.safe_call(self.show_table_context_menu, pos))
            self.table.itemDoubleClicked.connect(lambda: self.safe_call(self.open_player_url))

            header.sectionClicked.connect(lambda section: self.safe_call(self.on_header_clicked, section))
            header.setSortIndicatorShown(True)
            
        except Exception as e:
            self.handle_critical_error("Table creation failed", e)

    def create_status_bar(self):
        try:
            self.statusBar = QStatusBar()
            self.setStatusBar(self.statusBar)
            self.status_message = QLabel("Hazır")
            self.statusBar.addWidget(self.status_message)
            self.statusBar.addPermanentWidget(QLabel("FUT Market Monitor v1.0 (Enhanced)"))
        except Exception as e:
            logger.error(f"Status bar creation failed: {e}")

    def apply_dark_theme(self):
        try:
            # Modern, elite dark theme with gradients and shadows
            dark_style = """
            QMainWindow {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 #1a1a2e, stop:0.5 #16213e, stop:1 #0f3460);
                color: #eaeaea;
            }
            QWidget {
                background-color: transparent;
                color: #eaeaea;
                font-family: 'Segoe UI', Arial;
            }
            QTableWidget {
                background-color: rgba(28, 28, 46, 0.95);
                alternate-background-color: rgba(35, 35, 58, 0.95);
                gridline-color: #2c3e50;
                border: 1px solid #34495e;
                border-radius: 8px;
                selection-background-color: rgba(52, 152, 219, 0.3);
            }
            QTableWidget::item {
                padding: 8px;
                border: none;
            }
            QTableWidget::item:selected {
                background-color: rgba(52, 152, 219, 0.2);
            }
            QTableWidget::item:focus { background-color: transparent; }
            QHeaderView::section {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #34495e, stop:1 #2c3e50);
                padding: 10px;
                border: none;
                border-right: 1px solid #1a252f;
                border-bottom: 2px solid #3498db;
                font-weight: bold;
                font-size: 11px;
                color: #ecf0f1;
                text-transform: uppercase;
                letter-spacing: 0.5px;
            }
            QHeaderView::section:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #3d566e, stop:1 #34495e);
            }
            QGroupBox {
                font-weight: bold;
                border: 2px solid #34495e;
                border-radius: 10px;
                margin-top: 12px;
                padding-top: 15px;
                background: rgba(28, 28, 46, 0.6);
                color: #3498db;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 15px;
                padding: 0 8px;
                color: #3498db;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #34495e, stop:1 #2c3e50);
                border: 1px solid #2c3e50;
                padding: 10px 20px;
                border-radius: 6px;
                color: #ecf0f1;
                font-weight: 600;
                font-size: 11px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #3d566e, stop:1 #34495e);
                border: 1px solid #3498db;
            }
            QPushButton:pressed {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #2c3e50, stop:1 #1a252f);
            }
            QComboBox, QSpinBox, QLineEdit {
                background-color: rgba(44, 62, 80, 0.8);
                border: 1px solid #34495e;
                padding: 6px;
                border-radius: 5px;
                color: #ecf0f1;
            }
            QComboBox:focus, QSpinBox:focus, QLineEdit:focus {
                border: 1px solid #3498db;
            }
            QComboBox::drop-down {
                border: none;
                padding-right: 5px;
            }
            QComboBox::down-arrow {
                image: none;
                border-left: 5px solid transparent;
                border-right: 5px solid transparent;
                border-top: 5px solid #3498db;
            }
            QMenuBar {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #2c3e50, stop:1 #1a252f);
                border-bottom: 1px solid #34495e;
            }
            QMenuBar::item {
                padding: 10px 18px;
                color: #ecf0f1;
            }
            QMenuBar::item:selected {
                background-color: #3498db;
                border-radius: 4px;
            }
            QMenu {
                background-color: #2c3e50;
                border: 1px solid #34495e;
                border-radius: 6px;
                padding: 5px;
            }
            QMenu::item {
                padding: 10px 30px;
                color: #ecf0f1;
                border-radius: 4px;
            }
            QMenu::item:selected {
                background-color: #3498db;
            }
            QToolBar {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #2c3e50, stop:1 #1a252f);
                border: none;
                padding: 8px;
                spacing: 10px;
            }
            QStatusBar {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #1a252f, stop:1 #0f1419);
                border-top: 1px solid #34495e;
                color: #95a5a6;
            }
            QProgressBar {
                border: 1px solid #34495e;
                border-radius: 5px;
                background-color: rgba(44, 62, 80, 0.5);
                text-align: center;
                color: #ecf0f1;
            }
            QProgressBar::chunk {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #3498db, stop:1 #2ecc71);
                border-radius: 4px;
            }
            QScrollBar:vertical {
                background: rgba(28, 28, 46, 0.3);
                width: 12px;
                border-radius: 6px;
            }
            QScrollBar::handle:vertical {
                background: #34495e;
                border-radius: 6px;
                min-height: 20px;
            }
            QScrollBar::handle:vertical:hover {
                background: #3498db;
            }
            QScrollBar:horizontal {
                background: rgba(28, 28, 46, 0.3);
                height: 12px;
                border-radius: 6px;
            }
            QScrollBar::handle:horizontal {
                background: #34495e;
                border-radius: 6px;
                min-width: 20px;
            }
            QScrollBar::handle:horizontal:hover {
                background: #3498db;
            }
            """
            self.setStyleSheet(dark_style)
        except Exception as e:
            logger.error(f"Theme application failed: {e}")

    # --------------- Timers / Signals ---------------
    def setup_timers(self):
        try:
            self.ui_timer = QTimer()
            self.ui_timer.timeout.connect(lambda: self.safe_call(self.safe_refresh_display))
            # Daha az donma için minimum 60 saniye
            interval = max(60, self.refresh_interval.value())
            self.ui_timer.start(interval * 1000)

            self.filter_timer = QTimer()
            self.filter_timer.timeout.connect(lambda: self.safe_call(self.apply_filters))
            self.filter_timer.setSingleShot(True)

            # Throttling timer for UI updates - daha uzun gecikme
            self.throttle_timer = QTimer()
            self.throttle_timer.setSingleShot(True)
            self.throttle_timer.timeout.connect(lambda: self.safe_call(self._throttled_refresh))
            self._throttle_pending = False

            # Batch update counter to skip frequent updates - daha agresif
            self._update_counter = 0
            self._update_skip_threshold = 20  # Her 20 güncellemeden 1'ini uygula

        except Exception as e:
            self.handle_critical_error("Timer setup failed", e)

    def setup_signals(self):
        pass

    # --------------- Throttled updates ---------------
    def request_throttled_update(self):
        """Throttled UI update isteği - Aggressive batching"""
        if self._closing:
            return

        # Her N güncellemeden sadece 1'ini uygula
        self._update_counter += 1
        if self._update_counter < self._update_skip_threshold:
            return

        self._update_counter = 0
        self._throttle_pending = True
        if not self.throttle_timer.isActive():
            self.throttle_timer.start(5000)  # 5 saniyede max 1 güncelleme - donmayı azaltır

    def _throttled_refresh(self):
        """Throttled refresh handler"""
        if self._throttle_pending and not self._closing:
            self._throttle_pending = False
            self.safe_refresh_display()

    # --------------- Thread-safe refresh ---------------
    @pyqtSlot()
    def safe_refresh_display(self):
        """Thread-safe display refresh"""
        if self._refresh_in_progress or self._closing:
            return
            
        self._refresh_in_progress = True
        try:
            self.refresh_display()
        except Exception as e:
            logger.error(f"Safe refresh failed: {e}")
            self.handle_critical_error("Display refresh failed", e)
        finally:
            self._refresh_in_progress = False

    # --------------- Sorting helpers ---------------
    def _get_sort_key(self, player, col):
        try:
            if not isinstance(player, dict):
                return 0
                
            if col == 0:   return self._get_signal_priority(player.get('signal', ''))
            if col == 1:   return str(player.get('player', '')).lower()
            if col == 2:   return float(player.get('inline_lowest', 0))
            if col == 3:   return float(player.get('after_tax_inline', 0))
            if col == 4:   return float(player.get('p1_profit', 0))
            if col == 5:   return float(player.get('next1', 0))
            if col == 6:   return float(player.get('p2_profit', 0))
            if col == 7:   return float(player.get('next2', 0))
            if col == 8:   return float(player.get('p3_profit', 0))
            if col == 9:   return float(player.get('next3', 0))
            if col == 10:  return float(player.get('p4_profit', 0))
            if col == 11:  return float(player.get('next4', 0))
            if col == 12:  return float(player.get('avg_profit_after_tax', 0))
            if col == 13:  return float(player.get('sales_min', 0))
            if col == 14:  return float(player.get('sales_avg', 0))
            if col == 15:  return float(player.get('sales_max', 0))
            if col == 16:  return float(player.get('strong_buy_price', 0))
            if col == 17:  return float(player.get('_ts', 0))
            return 0
        except (ValueError, TypeError, AttributeError):
            return 0

    def _sort_list_in_place(self, rows):
        try:
            if not rows:
                return
            reverse = (self.sort_order == Qt.SortOrder.DescendingOrder)
            rows.sort(key=lambda x: self._get_sort_key(x, self.sort_column), reverse=reverse)
        except Exception as e:
            logger.error(f"Sort failed: {e}")

    def _pause_auto_refresh(self, seconds=3):
        try:
            if hasattr(self, "ui_timer") and self.ui_timer.isActive():
                self.ui_timer.stop()
                QTimer.singleShot(int(seconds*1000), 
                    lambda: self.ui_timer.start(self.refresh_interval.value() * 1000) if hasattr(self, 'ui_timer') else None)
        except Exception as e:
            logger.error(f"Pause auto refresh failed: {e}")

    def _apply_refresh_interval(self, v):
        try:
            if hasattr(self, "ui_timer") and self.ui_timer:
                # Minimum 30 saniye zorla
                interval = max(30, int(v))
                self.ui_timer.setInterval(interval * 1000)
        except Exception as e:
            logger.error(f"Apply refresh interval failed: {e}")

    def _fingerprint(self, rows):
        try:
            if not rows:
                return ()
            return tuple(sorted((r.get('_url',''), r.get('_ts',0)) for r in rows if isinstance(r, dict)))
        except Exception:
            return ()

    # --------------- Header click ---------------
    def on_header_clicked(self, logical_index):
        try:
            # Yeni kolona ilk tıkta Ascending; aynı kolon ise toggle
            if self._last_sorted_section != logical_index:
                self.sort_order = Qt.SortOrder.AscendingOrder
                self._last_sorted_section = logical_index
            else:
                self.sort_order = (
                    Qt.SortOrder.DescendingOrder
                    if self.sort_order == Qt.SortOrder.AscendingOrder
                    else Qt.SortOrder.AscendingOrder
                )
            self.sort_column = logical_index
            self.apply_custom_sorting()
            self._pause_auto_refresh(3)
        except Exception as e:
            logger.error(f"Header click failed: {e}")

    def apply_custom_sorting(self):
        try:
            data = self.displayed_data
            if not data:
                return
            
            with QMutexLocker(self.data_mutex):
                self._sort_list_in_place(self._displayed_data)
            
            self.safe_populate_table()
            
            try:
                hdr = self.table.horizontalHeader()
                hdr.setSortIndicator(self.sort_column, self.sort_order)
                hdr.setSortIndicatorShown(True)
            except:
                pass
                
        except Exception as e:
            logger.error(f"Custom sorting failed: {e}")

    # --------------- Filtering / Refresh ---------------
    def schedule_filter_update(self):
        try:
            if hasattr(self, 'filter_timer'):
                self.filter_timer.stop()
                self.filter_timer.start(500)
        except Exception as e:
            logger.error(f"Filter scheduling failed: {e}")

    def remove_duplicate_data(self):
        try:
            current = self.current_data
            if not current:
                return
                
            original_count = len(current)
            unique_data = {}
            
            for player in current:
                if not isinstance(player, dict):
                    continue
                url = player.get('_url', '')
                if url:
                    existing = unique_data.get(url)
                    if not existing or player.get('_ts', 0) > existing.get('_ts', 0):
                        unique_data[url] = player
            
            new_data = list(unique_data.values())
            self.current_data = new_data
            self.url_to_data = unique_data
            
            duplicates_removed = original_count - len(new_data)
            
            try:
                self.perf_duplicates.setText(str(duplicates_removed))
                self.status_message.setText(f"{duplicates_removed} duplicate silindi")
            except:
                pass
                
            self.apply_filters()
            
        except Exception as e:
            logger.error(f"Remove duplicates failed: {e}")

    def update_data_display(self):
        """Legacy method for compatibility"""
        self.safe_refresh_display()

    def refresh_display(self):
        """Ekranı yenile - Non-blocking with background thread"""
        try:
            if self._closing:
                return

            # Eğer güncelleme zaten çalışıyorsa, skip et
            if self._refresh_in_progress:
                logger.debug("Refresh already in progress, skipping")
                return
            
            # Eğer worker zaten çalışıyorsa, skip et
            if self.refresh_worker and self.refresh_worker.isRunning():
                logger.debug("Background worker already running, skipping")
                return
            
            # Set flag
            self._refresh_in_progress = True
            
            # Create and start background worker
            self.refresh_worker = DataRefreshWorker(self.database, limit=1000)
            self.refresh_worker.data_ready.connect(self._on_data_ready)
            self.refresh_worker.error_occurred.connect(self._on_refresh_error)
            self.refresh_worker.finished.connect(self._on_worker_finished)
            self.refresh_worker.start()
            
        except Exception as e:
            logger.error(f"Refresh display failed: {e}")
            self._refresh_in_progress = False
            self.handle_critical_error("Display refresh failed", e)
    
    def _on_data_ready(self, all_data):
        """Handle data received from background worker - runs in UI thread"""
        try:
            if self._closing:
                return
            
            if not isinstance(all_data, list):
                all_data = []

            # Dedup
            unique_data = {}
            for player in all_data:
                if not isinstance(player, dict):
                    continue
                url = player.get('_url', '')
                if url:
                    existing = unique_data.get(url)
                    if not existing or player.get('_ts', 0) > existing.get('_ts', 0):
                        unique_data[url] = player

            new_list = list(unique_data.values())

            # Değişmediyse boşuna yenileme yapma
            new_fingerprint = self._fingerprint(new_list)
            if new_fingerprint == self._last_fingerprint:
                logger.debug("Data unchanged, skipping refresh")
                return

            self._last_fingerprint = new_fingerprint
            self.current_data = new_list
            self.url_to_data = unique_data

            duplicates = len(all_data) - len(new_list)
            try:
                self.perf_duplicates.setText(str(duplicates))
            except:
                pass

            self.apply_filters()
            self.safe_update_status()

        except Exception as e:
            logger.error(f"Data processing failed: {e}")
            self.handle_critical_error("Data processing failed", e)
    
    def _on_refresh_error(self, error_msg):
        """Handle error from background worker"""
        logger.error(f"Background refresh error: {error_msg}")
        self._refresh_in_progress = False
    
    def _on_worker_finished(self):
        """Worker finished, clean up"""
        self._refresh_in_progress = False
        if self.refresh_worker:
            self.refresh_worker.deleteLater()
            self.refresh_worker = None

    def apply_filters(self):
        try:
            if self._closing:
                return
                
            current = self.current_data
            if not current:
                self.filtered_data = []
                self.displayed_data = []
                self.safe_populate_table()
                return

            try:
                price_min = self.price_min.value()
                price_max = self.price_max.value()
                signal_filter = self.signal_filter.currentText()
                min_profit = self.min_profit.value()
                display_limit = self.display_limit.value()
            except:
                # Fallback values if UI not ready
                price_min, price_max = 0, 100000
                signal_filter = "Tümü"
                min_profit = -50000
                display_limit = 100

            filtered = []
            for player in current:
                if not isinstance(player, dict):
                    continue
                    
                try:
                    inline_price = float(player.get('inline_lowest', 0))
                    if not (price_min <= inline_price <= price_max):
                        continue
                    if signal_filter != "Tümü" and player.get('signal') != signal_filter:
                        continue
                    if float(player.get('p1_profit', 0)) < min_profit:
                        continue
                    filtered.append(player)
                except (ValueError, TypeError):
                    continue

            self.filtered_data = filtered

            # Her zaman mevcut kolon/yön ile sırala → kullanıcı seçimi korunur
            with QMutexLocker(self.data_mutex):
                self._sort_list_in_place(self._filtered_data)
                # Limit
                self._displayed_data = self._filtered_data[:display_limit]

            # Stats
            try:
                self.perf_filtered.setText(str(len(filtered)))
                self.perf_displayed.setText(str(len(self.displayed_data)))
            except:
                pass

            self.safe_populate_table()

            try:
                total_shown = len(self.displayed_data)
                total_filtered = len(filtered)
                total_all = len(current)
                self.table_stats.setText(f"{total_shown} gösterilen / {total_filtered} filtreli / {total_all} toplam")
                self.perf_label.setText(f"{total_shown} gösterilen / {total_all} toplam")
            except:
                pass

        except Exception as e:
            logger.error(f"Apply filters failed: {e}")

    def _get_signal_priority(self, signal):
        priorities = {
            'STRONG BUY': 0,
            'BUY': 1,
            'NEUTRAL': 2,
            'WAIT': 3,
            "DON'T BUY": 4,
            'NO DATA': 5
        }
        return priorities.get(signal, 6)

    # --------------- Table populate ---------------
    def safe_populate_table(self):
        """Thread-safe table population"""
        if self._updating_table or self._closing:
            return
            
        self._updating_table = True
        try:
            self.populate_table()
        except Exception as e:
            logger.error(f"Safe populate table failed: {e}")
        finally:
            self._updating_table = False

    def populate_table(self):
        """Populate table with incremental updates - only update changed rows"""
        try:
            if self._closing or not hasattr(self, 'table'):
                return
                
            data_to_show = self.displayed_data
            
            # Get current URLs in displayed data
            current_urls = set(player.get('_url', '') for player in data_to_show if isinstance(player, dict))
            
            # Check if we need full rebuild (major changes)
            need_rebuild = False
            if len(current_urls - self._last_displayed_urls) > len(data_to_show) * 0.5:
                # More than 50% new data - full rebuild is faster
                need_rebuild = True
            elif len(self._last_displayed_urls - current_urls) > len(self._last_displayed_urls) * 0.5:
                # More than 50% removed - full rebuild is faster  
                need_rebuild = True
            elif len(data_to_show) != self.table.rowCount():
                # Row count mismatch - rebuild
                need_rebuild = True
            
            if need_rebuild or not self._last_displayed_urls:
                # Full table rebuild
                self._populate_table_full(data_to_show)
                self._last_displayed_urls = current_urls
            else:
                # Incremental update
                self._populate_table_incremental(data_to_show, current_urls)
                self._last_displayed_urls = current_urls
                
        except Exception as e:
            logger.error(f"Populate table failed: {e}")
            # Fallback to full rebuild
            try:
                self._populate_table_full(self.displayed_data)
            except:
                pass
    
    def _populate_table_full(self, data_to_show):
        """Full table rebuild - used for major changes"""
        try:
            # Scroll pozisyonunu koru
            vbar = None
            old_pos = 0
            try:
                vbar = self.table.verticalScrollBar()
                old_pos = vbar.value() if vbar else 0
            except:
                pass

            self.table.setUpdatesEnabled(False)
            try:
                # Clear row cache
                self.url_to_row.clear()
                
                self.table.setRowCount(len(data_to_show))
                
                for row, player in enumerate(data_to_show):
                    if not isinstance(player, dict):
                        continue
                    
                    # Update row cache
                    url = player.get('_url', '')
                    if url:
                        self.url_to_row[url] = row
                        
                    try:
                        # Sinyal
                        signal = player.get('signal', '')
                        signal_item = SignalTableWidgetItem(self.format_signal(signal), signal)
                        signal_item.setData(Qt.ItemDataRole.UserRole, player)
                        signal_item.setData(Qt.ItemDataRole.UserRole + 1, player.get('_url', ''))

                        if signal == 'STRONG BUY':
                            signal_item.setBackground(QColor(46, 125, 50))
                        elif signal == 'BUY':
                            signal_item.setBackground(QColor(255, 193, 7))                    
                        elif signal == "DON'T BUY":
                            signal_item.setBackground(QColor(183, 28, 28))
                        elif signal == 'NEUTRAL':
                            signal_item.setBackground(QColor(255, 152, 0))                         
                        elif signal == 'WAIT':
                            signal_item.setBackground(QColor(63, 81, 181))

                        self.table.setItem(row, 0, signal_item)

                        # Oyuncu
                        player_name = str(player.get('player', ''))
                        player_item = QTableWidgetItem(player_name)
                        player_item.setData(Qt.ItemDataRole.UserRole, player)
                        self.table.setItem(row, 1, player_item)

                        # Numeric columns
                        numeric_columns = [
                            ('inline_lowest', 2),
                            ('after_tax_inline', 3),
                            ('p1_profit', 4),
                            ('next1', 5),
                            ('p2_profit', 6),
                            ('next2', 7),
                            ('p3_profit', 8),
                            ('next3', 9),
                            ('p4_profit', 10),
                            ('next4', 11),
                            ('avg_profit_after_tax', 12),
                            ('sales_min', 13),
                            ('sales_avg', 14),
                            ('sales_max', 15),
                            ('strong_buy_price', 16)
                        ]

                        for field, col in numeric_columns:
                            try:
                                value = float(player.get(field, 0))
                                if 'profit' in field:
                                    text = self.format_profit(value)
                                    item = NumericTableWidgetItem(text, value)
                                    item.setData(Qt.ItemDataRole.UserRole, player)
                                    if value > 0:
                                        item.setForeground(QColor(76, 175, 80))
                                        item.setBackground(QColor(27, 94, 32))
                                    elif value < 0:
                                        item.setForeground(QColor(244, 67, 54))
                                        item.setBackground(QColor(183, 28, 28))
                                    else:
                                        item.setForeground(QColor(158, 158, 158))
                                else:
                                    text = self.format_price(value)
                                    item = NumericTableWidgetItem(text, value)
                                    item.setData(Qt.ItemDataRole.UserRole, player)
                                    if value > 100000:
                                        item.setForeground(QColor(255, 255, 255))
                                    elif value > 50000:
                                        item.setForeground(QColor(255, 255, 255))
                                    else:
                                        item.setForeground(QColor(255, 255, 255))
                                self.table.setItem(row, col, item)
                            except (ValueError, TypeError):
                                # Create empty item for invalid data
                                item = NumericTableWidgetItem("—", 0)
                                item.setData(Qt.ItemDataRole.UserRole, player)
                                self.table.setItem(row, col, item)

                        # Timestamp
                        try:
                            timestamp = float(player.get('_ts', 0))
                            update_time = datetime.fromtimestamp(timestamp).strftime('%H:%M:%S') if timestamp else 'Bilinmiyor'
                            timestamp_item = TimestampTableWidgetItem(update_time, timestamp)
                            timestamp_item.setData(Qt.ItemDataRole.UserRole, player)

                            if timestamp:
                                current_time = datetime.now().timestamp()
                                age_minutes = (current_time - timestamp) / 60
                                if age_minutes < 5:
                                    timestamp_item.setForeground(QColor(76, 175, 80))
                                elif age_minutes < 15:
                                    timestamp_item.setForeground(QColor(255, 193, 7))
                                    timestamp_item.setBackground(QColor(255, 193, 7, 30))
                                elif age_minutes < 60:
                                    timestamp_item.setForeground(QColor(255, 152, 0))
                                else:
                                    timestamp_item.setForeground(QColor(244, 67, 54))

                            self.table.setItem(row, 17, timestamp_item)
                        except (ValueError, TypeError):
                            timestamp_item = TimestampTableWidgetItem("Hata", 0)
                            timestamp_item.setData(Qt.ItemDataRole.UserRole, player)
                            self.table.setItem(row, 17, timestamp_item)
                            
                    except Exception as e:
                        logger.error(f"Row {row} population failed: {e}")
                        continue

            finally:
                self.table.setUpdatesEnabled(True)
                try:
                    self.table.clearSelection()
                    # Sort göstergesi
                    hdr = self.table.horizontalHeader()
                    hdr.setSortIndicator(self.sort_column, self.sort_order)
                    hdr.setSortIndicatorShown(True)
                    # Scroll konumunu geri yükle
                    if vbar:
                        vbar.setValue(old_pos)
                except:
                    pass

        except Exception as e:
            logger.error(f"Populate table failed: {e}")
    
    def _populate_table_incremental(self, data_to_show, current_urls):
        """Incremental table update - only update changed rows"""
        try:
            self.table.setUpdatesEnabled(False)
            
            # Track which rows have been updated
            updated_rows = set()
            
            for row, player in enumerate(data_to_show):
                if not isinstance(player, dict):
                    continue
                
                url = player.get('_url', '')
                if not url:
                    continue
                
                # Check if this row needs update
                needs_update = False
                
                # Check if data changed
                if url in self.url_to_data:
                    old_data = self.url_to_data[url]
                    # Compare key fields
                    if (old_data.get('signal') != player.get('signal') or
                        old_data.get('inline_lowest') != player.get('inline_lowest') or
                        old_data.get('p1_profit') != player.get('p1_profit') or
                        old_data.get('_ts') != player.get('_ts')):
                        needs_update = True
                else:
                    # New data
                    needs_update = True
                
                if needs_update:
                    # Update this row
                    self._update_table_row(row, player)
                    updated_rows.add(row)
                
                # Update row cache
                self.url_to_row[url] = row
            
            # Log incremental update stats
            logger.debug(f"Incremental update: {len(updated_rows)} rows updated out of {len(data_to_show)}")
            
        except Exception as e:
            logger.error(f"Incremental populate failed: {e}")
        finally:
            self.table.setUpdatesEnabled(True)
    
    def _update_table_row(self, row, player):
        """Update a single table row with new data"""
        try:
            # Signal column
            signal = player.get('signal', '')
            signal_item = SignalTableWidgetItem(self.format_signal(signal), signal)
            signal_item.setData(Qt.ItemDataRole.UserRole, player)
            signal_item.setData(Qt.ItemDataRole.UserRole + 1, player.get('_url', ''))
            
            if signal == 'STRONG BUY':
                signal_item.setBackground(QColor(46, 125, 50))
            elif signal == 'BUY':
                signal_item.setBackground(QColor(255, 193, 7))
            elif signal == "DON'T BUY":
                signal_item.setBackground(QColor(183, 28, 28))
            elif signal == 'NEUTRAL':
                signal_item.setBackground(QColor(255, 152, 0))
            elif signal == 'WAIT':
                signal_item.setBackground(QColor(63, 81, 181))
            
            self.table.setItem(row, 0, signal_item)
            
            # Player name column
            player_name = str(player.get('player', ''))
            player_item = QTableWidgetItem(player_name)
            player_item.setData(Qt.ItemDataRole.UserRole, player)
            self.table.setItem(row, 1, player_item)
            
            # Numeric columns
            numeric_columns = [
                ('inline_lowest', 2),
                ('after_tax_inline', 3),
                ('p1_profit', 4),
                ('next1', 5),
                ('p2_profit', 6),
                ('next2', 7),
                ('p3_profit', 8),
                ('next3', 9),
                ('p4_profit', 10),
                ('next4', 11),
                ('avg_profit_after_tax', 12),
                ('sales_min', 13),
                ('sales_avg', 14),
                ('sales_max', 15),
                ('strong_buy_price', 16)
            ]
            
            for field, col in numeric_columns:
                try:
                    value = float(player.get(field, 0))
                    if 'profit' in field:
                        text = self.format_profit(value)
                        item = NumericTableWidgetItem(text, value)
                        item.setData(Qt.ItemDataRole.UserRole, player)
                        if value > 0:
                            item.setForeground(QColor(76, 175, 80))
                            item.setBackground(QColor(27, 94, 32))
                        elif value < 0:
                            item.setForeground(QColor(244, 67, 54))
                            item.setBackground(QColor(183, 28, 28))
                        else:
                            item.setForeground(QColor(158, 158, 158))
                    else:
                        text = self.format_price(value)
                        item = NumericTableWidgetItem(text, value)
                        item.setData(Qt.ItemDataRole.UserRole, player)
                        if value > 100000:
                            item.setForeground(QColor(255, 255, 255))
                        elif value > 50000:
                            item.setForeground(QColor(255, 255, 255))
                        else:
                            item.setForeground(QColor(255, 255, 255))
                    self.table.setItem(row, col, item)
                except (ValueError, TypeError):
                    item = NumericTableWidgetItem("—", 0)
                    item.setData(Qt.ItemDataRole.UserRole, player)
                    self.table.setItem(row, col, item)
            
            # Timestamp column
            try:
                timestamp = float(player.get('_ts', 0))
                update_time = datetime.fromtimestamp(timestamp).strftime('%H:%M:%S') if timestamp else 'Bilinmiyor'
                timestamp_item = TimestampTableWidgetItem(update_time, timestamp)
                timestamp_item.setData(Qt.ItemDataRole.UserRole, player)
                
                if timestamp:
                    current_time = datetime.now().timestamp()
                    age_minutes = (current_time - timestamp) / 60
                    if age_minutes < 5:
                        timestamp_item.setForeground(QColor(76, 175, 80))
                    elif age_minutes < 15:
                        timestamp_item.setForeground(QColor(255, 193, 7))
                        timestamp_item.setBackground(QColor(255, 193, 7, 30))
                    elif age_minutes < 60:
                        timestamp_item.setForeground(QColor(255, 152, 0))
                    else:
                        timestamp_item.setForeground(QColor(244, 67, 54))
                
                self.table.setItem(row, 17, timestamp_item)
            except (ValueError, TypeError):
                timestamp_item = TimestampTableWidgetItem("Hata", 0)
                timestamp_item.setData(Qt.ItemDataRole.UserRole, player)
                self.table.setItem(row, 17, timestamp_item)
                
        except Exception as e:
            logger.error(f"Update row {row} failed: {e}")

    # --------------- Formatters / Status ---------------
    def format_signal(self, signal):
        signal_emojis = {
            "STRONG BUY": "🟢 STRONG BUY",
            "BUY": "🟡 BUY",
            "NEUTRAL": "🟠 NEUTRAL",
            "WAIT": "🔵 WAIT",
            "DON'T BUY": "🔴 DON'T BUY",
            "NO DATA": "⚪ NO DATA"
        }
        return signal_emojis.get(str(signal), str(signal))

    def format_price(self, price):
        try:
            if not price or price == 0:
                return "—"
            return f"{int(float(price)):,}"
        except (ValueError, TypeError):
            return "—"

    def format_profit(self, profit):
        try:
            if not profit or profit == 0:
                return "—"
            profit_val = float(profit)
            return f"+{int(profit_val):,}" if profit_val > 0 else f"{int(profit_val):,}"
        except (ValueError, TypeError):
            return "—"

    def safe_update_status(self):
        """Thread-safe status update"""
        try:
            self.update_status()
        except Exception as e:
            logger.error(f"Safe status update failed: {e}")

    def update_status(self):
        try:
            current = self.current_data
            if current:
                total = len(current)
                strong_buy = len([p for p in current if isinstance(p, dict) and p.get('signal') == 'STRONG BUY'])
                
                try:
                    self.status_players.setText(str(total))
                    self.status_strong_buy.setText(str(strong_buy))
                    
                    latest_ts = max((float(p.get('_ts', 0)) for p in current if isinstance(p, dict)), default=0)
                    if latest_ts:
                        last_update = datetime.fromtimestamp(latest_ts).strftime('%H:%M:%S')
                        self.status_last_update.setText(last_update)
                except:
                    pass
                    
        except Exception as e:
            logger.error(f"Status update failed: {e}")

    # --------------- Misc ---------------
    def update_scraper_status(self, is_running):
        try:
            if is_running:
                self.status_scraper.setText("🟢 Çalışıyor")
                self.status_scraper.setStyleSheet("color: #2ecc71; font-weight: bold;")
                self.scraper_btn.setText("⏸ Scraper Durdur")
                self.scraper_btn.setStyleSheet("""
                    QPushButton {
                        background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                            stop:0 #e74c3c, stop:1 #c0392b);
                        color: white;
                        border: none;
                        padding: 10px 24px;
                        font-weight: bold;
                        border-radius: 6px;
                        font-size: 12px;
                    }
                    QPushButton:hover {
                        background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                            stop:0 #ec7063, stop:1 #e74c3c);
                        border: 1px solid #ec7063;
                    }
                    QPushButton:pressed {
                        background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                            stop:0 #c0392b, stop:1 #a93226);
                    }
                """)
            else:
                self.status_scraper.setText("⏹ Durduruldu")
                self.status_scraper.setStyleSheet("color: #95a5a6; font-weight: bold;")
                self.scraper_btn.setText("▶ Scraper Başlat")
                self.scraper_btn.setStyleSheet("""
                    QPushButton {
                        background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                            stop:0 #27ae60, stop:1 #229954);
                        color: white;
                        border: none;
                        padding: 10px 24px;
                        font-weight: bold;
                        border-radius: 6px;
                        font-size: 12px;
                    }
                    QPushButton:hover {
                        background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                            stop:0 #2ecc71, stop:1 #27ae60);
                        border: 1px solid #2ecc71;
                    }
                    QPushButton:pressed {
                        background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                            stop:0 #229954, stop:1 #1e8449);
                    }
                """)
        except Exception as e:
            logger.error(f"Scraper status update failed: {e}")

    def toggle_limit_view(self, enabled):
        try:
            self.display_limit.setValue(100 if enabled else 1000)
            self.apply_filters()
        except Exception as e:
            logger.error(f"Toggle limit view failed: {e}")

    def show_table_context_menu(self, position):
        try:
            if self.table.itemAt(position) is None:
                return
            from PyQt6.QtWidgets import QMenu
            menu = QMenu()
            open_url_action = menu.addAction("Futbin'de Aç")
            copy_player_action = menu.addAction("Oyuncu Adını Kopyala")
            copy_price_action = menu.addAction("Fiyatı Kopyala")
            action = menu.exec(self.table.mapToGlobal(position))
            if action == open_url_action:
                self.open_player_url()
            elif action == copy_player_action:
                self.copy_player_name()
            elif action == copy_price_action:
                self.copy_price()
        except Exception as e:
            logger.error(f"Context menu failed: {e}")

    def open_player_url(self):
        """Oyuncu URL'sini aç (UserRole'den güvenli)"""
        try:
            row = self.table.currentRow()
            if row >= 0:
                it = self.table.item(row, 0)
                if it is not None:
                    url = it.data(Qt.ItemDataRole.UserRole + 1)
                    if not url:
                        player = it.data(Qt.ItemDataRole.UserRole) or {}
                        url = (player or {}).get('_url', '') if isinstance(player, dict) else ''
                    if url:
                        import webbrowser
                        webbrowser.open(str(url))
        except Exception as e:
            logger.error(f"Open player URL failed: {e}")

    def copy_player_name(self):
        try:
            row = self.table.currentRow()
            if row >= 0:
                it = self.table.item(row, 1)
                if it:
                    name = it.text()
                    if name:
                        QApplication.clipboard().setText(str(name))
                        self.status_message.setText(f"Oyuncu adı kopyalandı: {name}")
        except Exception as e:
            logger.error(f"Copy player name failed: {e}")

    def copy_price(self):
        try:
            current_item = self.table.currentItem()
            if current_item:
                QApplication.clipboard().setText(str(current_item.text()))
                self.status_message.setText(f"Değer kopyalandı: {current_item.text()}")
        except Exception as e:
            logger.error(f"Copy price failed: {e}")

    def export_data(self, format_type):
        try:
            filtered = self.filtered_data
            if not filtered:
                QMessageBox.warning(self, "Uyarı", "Dışa aktarılacak veri yok")
                return
            filename, _ = QFileDialog.getSaveFileName(
                self, "CSV Dışa Aktar",
                f"fut_market_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
                "CSV files (*.csv)"
            )
            if filename:
                self.export_requested.emit(str(filename))
        except Exception as e:
            logger.error(f"Export data failed: {e}")

    def clear_cache(self):
        try:
            reply = QMessageBox.question(
                self, "Cache Temizle",
                "Tüm cache verilerini temizlemek istediğinizden emin misiniz?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            )
            if reply == QMessageBox.StandardButton.Yes:
                try:
                    self.database.clear_cache()
                    self.safe_refresh_display()
                    QMessageBox.information(self, "Bilgi", "Cache temizlendi")
                except Exception as e:
                    QMessageBox.critical(self, "Hata", f"Cache temizlenemedi: {str(e)}")
        except Exception as e:
            logger.error(f"Clear cache failed: {e}")

    def open_investment_dashboard(self):
        """Investment dashboard'ı aç"""
        try:
            self.investment_dashboard_requested.emit()
        except Exception as e:
            logger.error(f"Open investment dashboard failed: {e}")
    
    def show_about(self):
        try:
            QMessageBox.about(
                self, "FUT Market Monitor Hakkında",
                """
                <h3>FUT Market Monitor v1.0 (Enhanced)</h3>
                <p>FIFA Ultimate Team market takibi için geliştirilmiş masaüstü uygulaması.</p>
                <p>Özellikler:</p>
                <ul>
                    <li>Otomatik market tarama</li>
                    <li>Strong Buy alertleri</li>
                    <li>Sortable columns (numeric & alphabetic)</li>
                    <li>Color-coded profits & signals</li>
                    <li>Performance optimizations</li>
                    <li>Duplicate removal</li>
                    <li>CSV dışa aktarma</li>
                    <li>Investment tracking dashboard</li>
                </ul>
                <p><b>Renk Kodları:</b></p>
                <ul>
                    <li>🟢 Yeşil: Pozitif kâr / Strong Buy</li>
                    <li>🔴 Kırmızı: Negatif kâr / Don't Buy</li>
                    <li>🟡 Sarı: BUY sinyali</li>
                    <li>🟠 Turuncu: NEUTRAL sinyali</li>
                </ul>
                """
            )
        except Exception as e:
            logger.error(f"Show about failed: {e}")

    def safe_close(self):
        """Safe close method"""
        self._closing = True
        try:
            # Stop timers
            if hasattr(self, 'ui_timer') and self.ui_timer:
                self.ui_timer.stop()
            if hasattr(self, 'filter_timer') and self.filter_timer:
                self.filter_timer.stop()
            
            self.close()
        except Exception as e:
            logger.error(f"Safe close failed: {e}")
            sys.exit(0)

    def closeEvent(self, event):
        try:
            self._closing = True
            
            # Stop background worker
            if self.refresh_worker and self.refresh_worker.isRunning():
                self.refresh_worker.stop()
                self.refresh_worker.wait(2000)  # Wait up to 2 seconds
                self.refresh_worker.deleteLater()
                self.refresh_worker = None
            
            # Stop all timers
            if hasattr(self, 'ui_timer') and self.ui_timer:
                self.ui_timer.stop()
                self.ui_timer.deleteLater()
            if hasattr(self, 'filter_timer') and self.filter_timer:
                self.filter_timer.stop()
                self.filter_timer.deleteLater()
            
            # Minimize to tray instead of closing
            event.ignore()
            self.hide()
            
            try:
                from PyQt6.QtWidgets import QSystemTrayIcon
                if hasattr(self.parent(), 'tray_icon'):
                    self.parent().tray_icon.showMessage(
                        "FUT Market Monitor",
                        "Uygulama system tray'de çalışmaya devam ediyor",
                        QSystemTrayIcon.MessageIcon.Information,
                        2000
                    )
            except:
                pass
                
        except Exception as e:
            logger.error(f"Close event failed: {e}")
            super().closeEvent(event)

# For backward compatibility
MainWindow = EnhancedMainWindow