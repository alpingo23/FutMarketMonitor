"""
Investment Dashboard Window
Track player investments with profit/loss calculations after 5% tax
"""

import sys
import logging
from typing import Dict, Any, List, Optional
from datetime import datetime
from pathlib import Path
import re

from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QTableWidget, QTableWidgetItem, QPushButton, QLabel, QLineEdit,
    QSpinBox, QGroupBox, QHeaderView, QAbstractItemView, QMessageBox,
    QFileDialog, QToolBar, QStatusBar
)
from PyQt6.QtCore import Qt, QTimer, QThread, pyqtSignal
from PyQt6.QtGui import QFont, QColor, QPixmap, QIcon
import requests
import urllib3

from utils.web_utils import WebSession, parse_market_page, parse_player_name_from_url

# Disable SSL warnings
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# Logging setup
logging.basicConfig(level=logging.DEBUG)
logger = logging.getLogger(__name__)


def extract_player_id_from_url(url: str) -> Optional[str]:
    """Extract player ID from Futbin URL"""
    try:
        # URL format: https://www.futbin.com/25/player/243812/rodrygo-silva-de-goes
        match = re.search(r'/player/(\d+)/', url)
        if match:
            return match.group(1)
        return None
    except Exception as e:
        logger.error(f"Failed to extract player ID from URL {url}: {e}")
        return None


def get_player_image_url(player_id: str) -> str:
    """Generate Futbin player image URL"""
    # Format: https://cdn3.futbin.com/content/fifa26/img/players/{player_id}.png?fm=png&ixlib=java-2.1.0&w=162&s={hash}
    # We can use a simplified version without the hash
    return f"https://cdn3.futbin.com/content/fifa26/img/players/{player_id}.png?fm=png&ixlib=java-2.1.0&w=162"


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


class PriceFetchWorker(QThread):
    """Background thread for fetching prices"""
    price_fetched = pyqtSignal(str, int)  # url, price
    error_occurred = pyqtSignal(str, str)  # url, error
    
    def __init__(self, investments: List[Dict[str, Any]], web_session: WebSession):
        super().__init__()
        self.investments = investments
        self.web_session = web_session
        self._running = True
    
    def run(self):
        """Fetch prices for all investments"""
        for investment in self.investments:
            if not self._running:
                break
            
            url = investment.get('futbin_url', '')
            if not url:
                continue
            
            try:
                # Fetch page
                html = self.web_session.fetch_url(url)
                
                # Parse price
                result = parse_market_page(html, url)
                if result:
                    current_price = result.get('inline_lowest', 0)
                    self.price_fetched.emit(url, current_price)
                else:
                    self.error_occurred.emit(url, "Failed to parse page")
                    
            except Exception as e:
                self.error_occurred.emit(url, str(e))
    
    def stop(self):
        """Stop the worker"""
        self._running = False


class InvestmentWindow(QMainWindow):
    """Investment tracking dashboard"""
    
    def __init__(self, database):
        super().__init__()
        self.database = database
        
        # Web session for price fetching
        self.web_session = WebSession(delay_range=(0.5, 1.5))
        
        # Background worker
        self.fetch_worker = None
        
        # UI state
        self._updating_table = False
        
        # Image cache
        self.image_cache = {}  # player_id -> QPixmap
        
        # Store investment URLs for buttons
        self.row_to_url = {}  # row -> futbin_url
        
        # Setup UI
        self.setup_ui()
        
        # Setup auto-refresh timer (1 minute)
        self.auto_refresh_timer = QTimer()
        self.auto_refresh_timer.timeout.connect(self.refresh_prices)
        self.auto_refresh_timer.start(60000)  # 60 seconds
        
        # Initial load
        self.refresh_display()
        
        logger.info("Investment window initialized")
    
    def setup_ui(self):
        """UI kurulumu"""
        self.setWindowTitle("Investment Dashboard")
        self.setMinimumSize(1000, 600)
        self.resize(1200, 700)
        
        # Central widget
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        
        # Create components
        self.create_toolbar()
        self.create_add_player_panel(main_layout)
        self.create_investments_table(main_layout)
        self.create_totals_panel(main_layout)
        self.create_status_bar()
        
        # Apply dark theme
        self.apply_dark_theme()
    
    def create_toolbar(self):
        """Toolbar oluştur"""
        toolbar = QToolBar()
        self.addToolBar(toolbar)
        
        # Refresh button
        refresh_btn = QPushButton("🔄 Manual Refresh")
        refresh_btn.clicked.connect(self.refresh_prices)
        refresh_btn.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #3498db, stop:1 #2980b9);
                color: white;
                border: none;
                padding: 8px 16px;
                font-weight: bold;
                border-radius: 4px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #5dade2, stop:1 #3498db);
            }
        """)
        toolbar.addWidget(refresh_btn)
        
        toolbar.addSeparator()
        
        # Delete button
        delete_btn = QPushButton("🗑 Delete Selected")
        delete_btn.clicked.connect(self.delete_selected)
        delete_btn.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #e74c3c, stop:1 #c0392b);
                color: white;
                border: none;
                padding: 8px 16px;
                font-weight: bold;
                border-radius: 4px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #ec7063, stop:1 #e74c3c);
            }
        """)
        toolbar.addWidget(delete_btn)
        
        toolbar.addSeparator()
        
        # Export button
        export_btn = QPushButton("📊 Export CSV")
        export_btn.clicked.connect(self.export_to_csv)
        toolbar.addWidget(export_btn)
        
        toolbar.addSeparator()
        
        # Status label
        self.status_label = QLabel("Ready")
        toolbar.addWidget(self.status_label)
    
    def create_add_player_panel(self, parent_layout):
        """Add player formu"""
        group = QGroupBox("➕ Add Player Investment")
        parent_layout.addWidget(group)
        
        layout = QHBoxLayout(group)
        
        # URL input
        layout.addWidget(QLabel("Futbin URL:"))
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("https://www.futbin.com/25/player/...")
        self.url_input.setMinimumWidth(400)
        layout.addWidget(self.url_input)
        
        # Quantity input
        layout.addWidget(QLabel("Quantity:"))
        self.quantity_input = QSpinBox()
        self.quantity_input.setRange(1, 9999)
        self.quantity_input.setValue(1)
        self.quantity_input.setMinimumWidth(80)
        layout.addWidget(self.quantity_input)
        
        # Avg buy price input
        layout.addWidget(QLabel("Avg Buy Price:"))
        self.price_input = QSpinBox()
        self.price_input.setRange(0, 10_000_000)
        self.price_input.setValue(0)
        self.price_input.setSuffix(" coins")
        self.price_input.setMinimumWidth(120)
        layout.addWidget(self.price_input)
        
        # Add button
        add_btn = QPushButton("Add Investment")
        add_btn.clicked.connect(self.add_investment)
        add_btn.setStyleSheet("""
            QPushButton {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #27ae60, stop:1 #229954);
                color: white;
                border: none;
                padding: 10px 24px;
                font-weight: bold;
                border-radius: 4px;
            }
            QPushButton:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #2ecc71, stop:1 #27ae60);
            }
        """)
        layout.addWidget(add_btn)
        
        layout.addStretch()
    
    def create_investments_table(self, parent_layout):
        """Investments tablosu"""
        # Header
        header_layout = QHBoxLayout()
        title = QLabel("📈 MY INVESTMENTS")
        title.setFont(QFont("Segoe UI", 12, QFont.Weight.Bold))
        title.setStyleSheet("color: #3498db; padding: 5px;")
        header_layout.addWidget(title)
        header_layout.addStretch()
        
        self.table_stats = QLabel("0 investments")
        self.table_stats.setStyleSheet("color: #95a5a6; font-size: 11px;")
        header_layout.addWidget(self.table_stats)
        
        parent_layout.addLayout(header_layout)
        
        # Table
        self.table = QTableWidget()
        parent_layout.addWidget(self.table)
        
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setSortingEnabled(True)
        
        columns = [
            "Image", "Player", "Quantity", "Avg Buy Price", "Current Price",
            "Total Invested", "Profit/Loss Per Card", "Total PAT",
            "Total After Sale", "Percent Profit", "Last Update", "Edit", "Delete"
        ]
        self.table.setColumnCount(len(columns))
        self.table.setHorizontalHeaderLabels(columns)
        
        # Column widths
        header = self.table.horizontalHeader()
        header.setStretchLastSection(False)
        column_widths = [80, 150, 80, 120, 120, 120, 150, 120, 130, 120, 140, 70, 70]
        for i, w in enumerate(column_widths):
            self.table.setColumnWidth(i, w)
        
        # Set row height for images
        self.table.verticalHeader().setDefaultSectionSize(70)
    
    def create_totals_panel(self, parent_layout):
        """Totals paneli"""
        group = QGroupBox("💰 TOTALS")
        parent_layout.addWidget(group)
        
        layout = QGridLayout(group)
        
        # Total Invested
        layout.addWidget(QLabel("Total Invested:"), 0, 0)
        self.total_invested_label = QLabel("0 coins")
        self.total_invested_label.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        self.total_invested_label.setStyleSheet("color: #3498db;")
        layout.addWidget(self.total_invested_label, 0, 1)
        
        # Total PAT
        layout.addWidget(QLabel("Total PAT:"), 0, 2)
        self.total_pat_label = QLabel("0 coins")
        self.total_pat_label.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        layout.addWidget(self.total_pat_label, 0, 3)
        
        # Total After Sale
        layout.addWidget(QLabel("Total After Sale:"), 0, 4)
        self.total_after_sale_label = QLabel("0 coins")
        self.total_after_sale_label.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        self.total_after_sale_label.setStyleSheet("color: #2ecc71;")
        layout.addWidget(self.total_after_sale_label, 0, 5)
        
        # Overall Percent
        layout.addWidget(QLabel("Overall Profit:"), 0, 6)
        self.overall_percent_label = QLabel("0.00%")
        self.overall_percent_label.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        layout.addWidget(self.overall_percent_label, 0, 7)
    
    def create_status_bar(self):
        """Status bar"""
        self.statusBar = QStatusBar()
        self.setStatusBar(self.statusBar)
        self.status_message = QLabel("Ready")
        self.statusBar.addWidget(self.status_message)
        self.statusBar.addPermanentWidget(QLabel("Investment Dashboard v1.0"))
    
    def apply_dark_theme(self):
        """Dark theme uygula"""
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
        QHeaderView::section {
            background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                stop:0 #34495e, stop:1 #2c3e50);
            padding: 10px;
            border: none;
            border-right: 1px solid #1a252f;
            border-bottom: 2px solid #3498db;
            font-weight: bold;
            font-size: 10px;
            color: #ecf0f1;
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
            font-size: 11px;
        }
        QPushButton {
            background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                stop:0 #34495e, stop:1 #2c3e50);
            border: 1px solid #2c3e50;
            padding: 8px 16px;
            border-radius: 4px;
            color: #ecf0f1;
            font-weight: 600;
        }
        QPushButton:hover {
            background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                stop:0 #3d566e, stop:1 #34495e);
            border: 1px solid #3498db;
        }
        QSpinBox, QLineEdit {
            background-color: rgba(44, 62, 80, 0.8);
            border: 1px solid #34495e;
            padding: 6px;
            border-radius: 4px;
            color: #ecf0f1;
        }
        QSpinBox:focus, QLineEdit:focus {
            border: 1px solid #3498db;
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
        """
        self.setStyleSheet(dark_style)
    
    def add_investment(self):
        """Yeni yatırım ekle"""
        url = self.url_input.text().strip()
        quantity = self.quantity_input.value()
        avg_price = self.price_input.value()
        
        # Validation
        if not url:
            QMessageBox.warning(self, "Warning", "Please enter a Futbin URL")
            return
        
        if avg_price <= 0:
            QMessageBox.warning(self, "Warning", "Please enter a valid buy price")
            return
        
        # Force platform=pc
        url = self.web_session.force_platform_pc(url)
        
        # Add to database
        success = self.database.add_investment(url, quantity, avg_price)
        
        if success:
            self.status_message.setText(f"Investment added: {parse_player_name_from_url(url)}")
            # Clear inputs
            self.url_input.clear()
            self.quantity_input.setValue(1)
            self.price_input.setValue(0)
            
            # Refresh display
            self.refresh_display()
            
            # Fetch price for new investment
            QTimer.singleShot(500, self.refresh_prices)
        else:
            QMessageBox.warning(self, "Error", "Failed to add investment. URL might already exist.")
    
    def delete_selected(self):
        """Seçili yatırımı sil"""
        selected_rows = self.table.selectionModel().selectedRows()
        if not selected_rows:
            QMessageBox.warning(self, "Warning", "Please select an investment to delete")
            return
        
        row = selected_rows[0].row()
        url_item = self.table.item(row, 1)  # Player name column is now index 1
        if not url_item:
            return
        
        url = url_item.data(Qt.ItemDataRole.UserRole)
        player_name = url_item.text()
        
        reply = QMessageBox.question(
            self, "Confirm Delete",
            f"Are you sure you want to delete investment for {player_name}?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        
        if reply == QMessageBox.StandardButton.Yes:
            if self.database.delete_investment(url):
                self.status_message.setText(f"Deleted: {player_name}")
                self.refresh_display()
            else:
                QMessageBox.critical(self, "Error", "Failed to delete investment")
    
    def edit_investment_by_row(self, row: int):
        """Satır numarasına göre yatırımı düzenle"""
        try:
            url = self.row_to_url.get(row)
            if not url:
                logger.error(f"No URL found for row {row}")
                return
            
            # Get current values
            qty_item = self.table.item(row, 2)
            price_item = self.table.item(row, 3)
            player_item = self.table.item(row, 1)
            
            if not (qty_item and price_item and player_item):
                return
            
            current_qty = int(qty_item.text())
            current_price = int(price_item.text().replace(',', ''))
            player_name = player_item.text()
            
            # Create edit dialog
            from PyQt6.QtWidgets import QDialog, QDialogButtonBox
            
            dialog = QDialog(self)
            dialog.setWindowTitle(f"Edit Investment - {player_name}")
            dialog.setMinimumWidth(400)
            
            layout = QVBoxLayout(dialog)
            
            # Quantity input
            layout.addWidget(QLabel(f"Player: {player_name}"))
            layout.addWidget(QLabel("Quantity:"))
            qty_spin = QSpinBox()
            qty_spin.setRange(1, 9999)
            qty_spin.setValue(current_qty)
            layout.addWidget(qty_spin)
            
            # Avg buy price input
            layout.addWidget(QLabel("Average Buy Price:"))
            price_spin = QSpinBox()
            price_spin.setRange(0, 10_000_000)
            price_spin.setValue(current_price)
            price_spin.setSuffix(" coins")
            layout.addWidget(price_spin)
            
            # Buttons
            button_box = QDialogButtonBox(
                QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
            )
            button_box.accepted.connect(dialog.accept)
            button_box.rejected.connect(dialog.reject)
            layout.addWidget(button_box)
            
            # Apply dark theme to dialog
            dialog.setStyleSheet(self.styleSheet())
            
            if dialog.exec() == QDialog.DialogCode.Accepted:
                new_qty = qty_spin.value()
                new_price = price_spin.value()
                
                # Update database
                if self.database.update_investment(url, new_qty, new_price):
                    self.status_message.setText(f"Updated: {player_name}")
                    self.refresh_display()
                else:
                    QMessageBox.critical(self, "Error", "Failed to update investment")
                    
        except Exception as e:
            logger.error(f"Error editing investment: {e}")
            QMessageBox.critical(self, "Error", f"Failed to edit: {str(e)}")
    
    def delete_investment_by_row(self, row: int):
        """Satır numarasına göre yatırımı sil"""
        try:
            url = self.row_to_url.get(row)
            if not url:
                logger.error(f"No URL found for row {row}")
                return
            
            # Get player name for confirmation
            player_item = self.table.item(row, 1)
            player_name = player_item.text() if player_item else "Unknown"
            
            reply = QMessageBox.question(
                self, "Confirm Delete",
                f"Are you sure you want to delete investment for {player_name}?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
            )
            
            if reply == QMessageBox.StandardButton.Yes:
                if self.database.delete_investment(url):
                    self.status_message.setText(f"Deleted: {player_name}")
                    self.refresh_display()
                else:
                    QMessageBox.critical(self, "Error", "Failed to delete investment")
        except Exception as e:
            logger.error(f"Error deleting investment: {e}")
            QMessageBox.critical(self, "Error", f"Failed to delete: {str(e)}")
    
    def refresh_display(self):
        """Display'i yenile"""
        if self._updating_table:
            return
        
        self._updating_table = True
        try:
            # Get investments from database
            investments = self.database.get_all_investments()
            
            # Update table
            self.populate_table(investments)
            
            # Update totals
            self.update_totals()
            
            # Update stats
            self.table_stats.setText(f"{len(investments)} investments")
            
        except Exception as e:
            logger.error(f"Error refreshing display: {e}")
        finally:
            self._updating_table = False
    
    def populate_table(self, investments: List[Dict[str, Any]]):
        """Tabloyu doldur"""
        try:
            self.table.setUpdatesEnabled(False)
            self.table.setSortingEnabled(False)
            
            self.table.setRowCount(len(investments))
            
            # Clear row to URL mapping
            self.row_to_url.clear()
            
            for row, inv in enumerate(investments):
                futbin_url = inv.get('futbin_url', '')
                self.row_to_url[row] = futbin_url
                
                # Player image
                player_id = extract_player_id_from_url(futbin_url)
                
                if player_id:
                    if player_id in self.image_cache:
                        # Use cached image
                        image_item = QTableWidgetItem()
                        image_item.setData(Qt.ItemDataRole.DecorationRole, QIcon(self.image_cache[player_id]))
                        self.table.setItem(row, 0, image_item)
                    else:
                        # Load image asynchronously
                        placeholder_item = QTableWidgetItem()
                        self.table.setItem(row, 0, placeholder_item)
                        self.load_player_image(player_id, row)
                else:
                    # No player ID, empty cell
                    self.table.setItem(row, 0, QTableWidgetItem())
                
                # Player name
                player_item = QTableWidgetItem(inv.get('player_name', 'Unknown'))
                player_item.setData(Qt.ItemDataRole.UserRole, futbin_url)
                self.table.setItem(row, 1, player_item)
                
                # Quantity
                qty = inv.get('quantity', 0)
                qty_item = NumericTableWidgetItem(f"{qty}", qty)
                self.table.setItem(row, 2, qty_item)
                
                # Avg Buy Price
                avg_price = inv.get('avg_buy_price', 0)
                avg_item = NumericTableWidgetItem(self.format_price(avg_price), avg_price)
                self.table.setItem(row, 3, avg_item)
                
                # Current Price
                current_price = inv.get('current_price', 0)
                current_item = NumericTableWidgetItem(self.format_price(current_price), current_price)
                if current_price == 0:
                    current_item.setForeground(QColor(158, 158, 158))
                self.table.setItem(row, 4, current_item)
                
                # Total Invested
                total_invested = inv.get('total_invested', 0)
                invested_item = NumericTableWidgetItem(self.format_price(total_invested), total_invested)
                invested_item.setForeground(QColor(52, 152, 219))
                self.table.setItem(row, 5, invested_item)
                
                # Profit per card
                profit_per_card = inv.get('profit_per_card', 0)
                profit_item = NumericTableWidgetItem(self.format_profit(profit_per_card), profit_per_card)
                if profit_per_card > 0:
                    profit_item.setForeground(QColor(76, 175, 80))
                    profit_item.setBackground(QColor(27, 94, 32))
                elif profit_per_card < 0:
                    profit_item.setForeground(QColor(244, 67, 54))
                    profit_item.setBackground(QColor(183, 28, 28))
                else:
                    profit_item.setForeground(QColor(158, 158, 158))
                self.table.setItem(row, 6, profit_item)
                
                # Total PAT
                total_pat = inv.get('total_pat', 0)
                pat_item = NumericTableWidgetItem(self.format_profit(total_pat), total_pat)
                if total_pat > 0:
                    pat_item.setForeground(QColor(76, 175, 80))
                    pat_item.setBackground(QColor(27, 94, 32))
                elif total_pat < 0:
                    pat_item.setForeground(QColor(244, 67, 54))
                    pat_item.setBackground(QColor(183, 28, 28))
                else:
                    pat_item.setForeground(QColor(158, 158, 158))
                self.table.setItem(row, 7, pat_item)
                
                # Total After Sale (eline geçecek para)
                total_after_sale = inv.get('total_after_sale', 0)
                after_sale_item = NumericTableWidgetItem(self.format_price(total_after_sale), total_after_sale)
                after_sale_item.setForeground(QColor(46, 204, 113))  # Yeşil ton
                after_sale_item.setBackground(QColor(22, 160, 133, 50))
                self.table.setItem(row, 8, after_sale_item)
                
                # Percent Profit
                percent = inv.get('percent_profit', 0.0)
                percent_item = NumericTableWidgetItem(f"{percent:.2f}%", percent)
                if percent > 0:
                    percent_item.setForeground(QColor(76, 175, 80))
                elif percent < 0:
                    percent_item.setForeground(QColor(244, 67, 54))
                else:
                    percent_item.setForeground(QColor(158, 158, 158))
                self.table.setItem(row, 9, percent_item)
                
                # Last Update
                last_updated = inv.get('last_updated', 0)
                if last_updated > 0:
                    update_time = datetime.fromtimestamp(last_updated).strftime('%Y-%m-%d %H:%M:%S')
                    time_item = QTableWidgetItem(update_time)
                    
                    # Color based on age
                    current_time = datetime.now().timestamp()
                    age_minutes = (current_time - last_updated) / 60
                    if age_minutes < 5:
                        time_item.setForeground(QColor(76, 175, 80))
                    elif age_minutes < 15:
                        time_item.setForeground(QColor(255, 193, 7))
                    else:
                        time_item.setForeground(QColor(255, 152, 0))
                else:
                    time_item = QTableWidgetItem("Never")
                    time_item.setForeground(QColor(158, 158, 158))
                
                self.table.setItem(row, 10, time_item)
                
                # Edit button
                edit_btn = QPushButton("✏️")
                edit_btn.setToolTip("Edit this investment")
                edit_btn.setStyleSheet("""
                    QPushButton {
                        background-color: rgba(52, 152, 219, 0.8);
                        color: white;
                        border: none;
                        padding: 5px;
                        border-radius: 4px;
                        font-size: 14px;
                    }
                    QPushButton:hover {
                        background-color: rgba(41, 128, 185, 1.0);
                    }
                    QPushButton:pressed {
                        background-color: rgba(31, 97, 141, 1.0);
                    }
                """)
                edit_btn.clicked.connect(lambda checked, r=row: self.edit_investment_by_row(r))
                
                # Create widget container for edit button
                edit_widget = QWidget()
                edit_layout = QHBoxLayout(edit_widget)
                edit_layout.addWidget(edit_btn)
                edit_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
                edit_layout.setContentsMargins(5, 5, 5, 5)
                
                self.table.setCellWidget(row, 11, edit_widget)
                
                # Delete button
                delete_btn = QPushButton("🗑")
                delete_btn.setToolTip("Delete this investment")
                delete_btn.setStyleSheet("""
                    QPushButton {
                        background-color: rgba(231, 76, 60, 0.8);
                        color: white;
                        border: none;
                        padding: 5px;
                        border-radius: 4px;
                        font-size: 14px;
                    }
                    QPushButton:hover {
                        background-color: rgba(192, 57, 43, 1.0);
                    }
                    QPushButton:pressed {
                        background-color: rgba(169, 50, 38, 1.0);
                    }
                """)
                delete_btn.clicked.connect(lambda checked, r=row: self.delete_investment_by_row(r))
                
                # Create widget container for delete button
                delete_widget = QWidget()
                delete_layout = QHBoxLayout(delete_widget)
                delete_layout.addWidget(delete_btn)
                delete_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
                delete_layout.setContentsMargins(5, 5, 5, 5)
                
                self.table.setCellWidget(row, 12, delete_widget)
            
        finally:
            self.table.setSortingEnabled(True)
            self.table.setUpdatesEnabled(True)
    
    def update_totals(self):
        """Totals güncelle"""
        try:
            totals = self.database.get_investment_totals()
            
            total_invested = totals.get('total_invested', 0)
            total_pat = totals.get('total_pat', 0)
            total_after_sale = totals.get('total_after_sale', 0)
            overall_percent = totals.get('overall_percent', 0.0)
            
            # Update labels
            self.total_invested_label.setText(self.format_price(total_invested))
            self.total_pat_label.setText(self.format_profit(total_pat))
            self.total_after_sale_label.setText(self.format_price(total_after_sale))
            self.overall_percent_label.setText(f"{overall_percent:.2f}%")
            
            # Color for PAT
            if total_pat > 0:
                self.total_pat_label.setStyleSheet("color: #2ecc71; font-weight: bold;")
                self.overall_percent_label.setStyleSheet("color: #2ecc71; font-weight: bold;")
            elif total_pat < 0:
                self.total_pat_label.setStyleSheet("color: #e74c3c; font-weight: bold;")
                self.overall_percent_label.setStyleSheet("color: #e74c3c; font-weight: bold;")
            else:
                self.total_pat_label.setStyleSheet("color: #95a5a6; font-weight: bold;")
                self.overall_percent_label.setStyleSheet("color: #95a5a6; font-weight: bold;")
                
        except Exception as e:
            logger.error(f"Error updating totals: {e}")
    
    def refresh_prices(self):
        """Fiyatları yenile"""
        if self.fetch_worker and self.fetch_worker.isRunning():
            logger.debug("Price fetch already in progress")
            return
        
        investments = self.database.get_all_investments()
        if not investments:
            self.status_message.setText("No investments to refresh")
            return
        
        self.status_message.setText("Refreshing prices...")
        self.status_label.setText("⏳ Fetching prices...")
        
        # Start background worker
        self.fetch_worker = PriceFetchWorker(investments, self.web_session)
        self.fetch_worker.price_fetched.connect(self.on_price_fetched)
        self.fetch_worker.error_occurred.connect(self.on_price_error)
        self.fetch_worker.finished.connect(self.on_fetch_complete)
        self.fetch_worker.start()
    
    def on_price_fetched(self, url: str, price: int):
        """Fiyat alındığında"""
        self.database.update_investment_price(url, price)
    
    def on_price_error(self, url: str, error: str):
        """Fiyat alma hatası"""
        logger.error(f"Failed to fetch price for {url}: {error}")
    
    def on_fetch_complete(self):
        """Fiyat alma tamamlandığında"""
        self.status_message.setText("Prices updated")
        self.status_label.setText("✅ Ready")
        
        # Refresh display
        self.refresh_display()
        
        # Cleanup
        if self.fetch_worker:
            self.fetch_worker.deleteLater()
            self.fetch_worker = None
    
    def load_player_image(self, player_id: str, row: int):
        """Load player image using requests"""
        try:
            image_url = get_player_image_url(player_id)
            logger.debug(f"Loading image for player {player_id} from {image_url}")
            
            # Download image using requests with full browser headers
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
                'Accept': 'image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8',
                'Accept-Language': 'en-US,en;q=0.9',
                'Accept-Encoding': 'gzip, deflate, br',
                'Referer': 'https://www.futbin.com/',
                'Origin': 'https://www.futbin.com',
                'Sec-Fetch-Dest': 'image',
                'Sec-Fetch-Mode': 'no-cors',
                'Sec-Fetch-Site': 'same-site',
                'Sec-Ch-Ua': '"Not_A Brand";v="8", "Chromium";v="120", "Google Chrome";v="120"',
                'Sec-Ch-Ua-Mobile': '?0',
                'Sec-Ch-Ua-Platform': '"Windows"'
            }
            
            # Use session for better compatibility
            session = requests.Session()
            response = session.get(image_url, headers=headers, timeout=10, verify=False)
            
            if response.status_code == 200:
                # Load image data into QPixmap
                pixmap = QPixmap()
                if pixmap.loadFromData(response.content):
                    # Scale image to fit cell
                    scaled_pixmap = pixmap.scaled(60, 60, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                    
                    # Cache the image
                    self.image_cache[player_id] = scaled_pixmap
                    
                    logger.debug(f"Image cached and scaled for player {player_id}")
                    
                    # Update table cell
                    if row < self.table.rowCount():
                        image_item = QTableWidgetItem()
                        image_item.setData(Qt.ItemDataRole.DecorationRole, QIcon(scaled_pixmap))
                        self.table.setItem(row, 0, image_item)
                        logger.debug(f"Image displayed in row {row}")
                else:
                    logger.warning(f"Failed to load image data for player {player_id}")
            else:
                logger.error(f"Failed to download image for player {player_id}: HTTP {response.status_code}")
                logger.debug(f"Response headers: {response.headers}")
                
        except Exception as e:
            logger.error(f"Failed to load image for player {player_id}: {e}")
    
    def export_to_csv(self):
        """CSV'ye aktar"""
        investments = self.database.get_all_investments()
        if not investments:
            QMessageBox.warning(self, "Warning", "No investments to export")
            return
        
        filename, _ = QFileDialog.getSaveFileName(
            self, "Export to CSV",
            f"investments_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv",
            "CSV files (*.csv)"
        )
        
        if filename:
            try:
                import csv
                with open(filename, 'w', newline='', encoding='utf-8') as f:
                    writer = csv.writer(f)
                    
                    # Header
                    writer.writerow([
                        'Player', 'Quantity', 'Avg Buy Price', 'Current Price',
                        'Total Invested', 'Profit Per Card', 'Total PAT', 'Percent Profit'
                    ])
                    
                    # Data
                    for inv in investments:
                        writer.writerow([
                            inv.get('player_name', ''),
                            inv.get('quantity', 0),
                            inv.get('avg_buy_price', 0),
                            inv.get('current_price', 0),
                            inv.get('total_invested', 0),
                            inv.get('profit_per_card', 0),
                            inv.get('total_pat', 0),
                            f"{inv.get('percent_profit', 0.0):.2f}"
                        ])
                
                QMessageBox.information(self, "Success", f"Exported to {filename}")
                
            except Exception as e:
                QMessageBox.critical(self, "Error", f"Failed to export: {str(e)}")
    
    def format_price(self, price):
        """Format fiyat"""
        try:
            if not price or price == 0:
                return "—"
            return f"{int(float(price)):,}"
        except (ValueError, TypeError):
            return "—"
    
    def format_profit(self, profit):
        """Format kâr"""
        try:
            if not profit or profit == 0:
                return "—"
            profit_val = float(profit)
            return f"+{int(profit_val):,}" if profit_val > 0 else f"{int(profit_val):,}"
        except (ValueError, TypeError):
            return "—"
    
    def closeEvent(self, event):
        """Window kapatılırken"""
        # Stop worker if running
        if self.fetch_worker and self.fetch_worker.isRunning():
            self.fetch_worker.stop()
            self.fetch_worker.wait(2000)
        
        # Stop timer
        if hasattr(self, 'auto_refresh_timer'):
            self.auto_refresh_timer.stop()
        
        event.accept()

