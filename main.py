#!/usr/bin/env python3
"""
FUT Heroes Market Monitor - Desktop Application
Ana giriş noktası ve GUI controller - Fixed version
"""

import sys
import os
import json
from pathlib import Path
from PyQt6.QtWidgets import QApplication, QSystemTrayIcon, QMenu, QMessageBox
from PyQt6.QtCore import QTimer, pyqtSignal, QObject
from PyQt6.QtGui import QIcon, QAction, QPixmap

# Local imports
from ui.main_window import MainWindow
from ui.investment_window import InvestmentWindow
from core.scraper_engine import ScraperEngine
from core.database import DatabaseManager
from core.config_manager import ConfigManager
from core.notification_system import NotificationSystem
from utils.logging_setup import setup_logging

class FutMarketApp(QObject):
    """Ana uygulama kontrolcüsü - Fixed version"""
    
    # Signals
    data_updated = pyqtSignal(dict)
    alert_triggered = pyqtSignal(str, dict)
    
    def __init__(self):
        super().__init__()
        
        # Setup logging
        self.logger = setup_logging()
        self.logger.info("FUT Market Monitor başlatılıyor...")
        
        # Initialize managers
        self.config = ConfigManager()
        self.db = DatabaseManager()
        self.notifications = NotificationSystem()
        
        # Initialize scraper engine
        self.scraper = ScraperEngine(
            config=self.config,
            database=self.db
        )
        
        # Initialize GUI
        self.main_window = MainWindow(
            config=self.config,
            database=self.db
        )
        
        # Initialize investment window (keep reference)
        self.investment_window = None
        
        # Setup system tray
        self.setup_system_tray()
        
        # Connect signals
        self.connect_signals()
        
        # Setup timers
        self.setup_timers()
        
        self.logger.info("Uygulama başarıyla başlatıldı")
    
    def setup_system_tray(self):
        """System tray icon ve menu kurulumu - Fixed version"""
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.logger.warning("System tray mevcut değil")
            return
        
        # Create a simple icon programmatically
        pixmap = QPixmap(16, 16)
        pixmap.fill()  # Fill with default color
        default_icon = QIcon(pixmap)
        
        # Try to load custom icon, fall back to default
        icon_path = Path("assets/icon.ico")
        if icon_path.exists():
            self.tray_icon = QSystemTrayIcon(QIcon(str(icon_path)))
            self.logger.info(f"Custom icon loaded: {icon_path}")
        else:
            self.tray_icon = QSystemTrayIcon(default_icon)
            self.logger.info("Using default icon for system tray")
        
        # Menu
        tray_menu = QMenu()
        
        # Ana pencereyi göster
        show_action = QAction("Ana Pencereyi Göster", self)
        show_action.triggered.connect(self.show_main_window)
        tray_menu.addAction(show_action)
        
        tray_menu.addSeparator()
        
        # Scraper durumu
        self.scraper_status_action = QAction("Scraper: Durduruldu", self)
        self.scraper_status_action.triggered.connect(self.toggle_scraper)
        tray_menu.addAction(self.scraper_status_action)
        
        # Manual refresh
        refresh_action = QAction("Manuel Yenile", self)
        refresh_action.triggered.connect(self.manual_refresh)
        tray_menu.addAction(refresh_action)
        
        tray_menu.addSeparator()
        
        # Çıkış
        quit_action = QAction("Çıkış", self)
        quit_action.triggered.connect(self.quit_application)
        tray_menu.addAction(quit_action)
        
        self.tray_icon.setContextMenu(tray_menu)
        self.tray_icon.setToolTip("FUT Market Monitor")
        
        # Tray icon click events
        self.tray_icon.activated.connect(self.on_tray_activated)
        
        # Show tray icon
        self.tray_icon.show()
        self.logger.info("System tray icon set up successfully")
    
    def connect_signals(self):
        """Sinyal bağlantıları"""
        # Scraper signals
        self.scraper.data_updated.connect(self.on_data_updated)
        # player_updated sinyalini BAĞLAMA - UI donmasına neden oluyor
        # self.scraper.player_updated.connect(self.on_player_updated_throttled)
        self.scraper.error_occurred.connect(self.on_scraper_error)
        self.scraper.status_changed.connect(self.on_scraper_status_changed)

        # Main window signals
        self.main_window.scraper_control_requested.connect(self.toggle_scraper)
        self.main_window.config_changed.connect(self.on_config_changed)
        self.main_window.manual_refresh_requested.connect(self.manual_refresh)
        self.main_window.investment_dashboard_requested.connect(self.open_investment_dashboard)

        # Notification signals
        self.notifications.alert_shown.connect(self.on_alert_shown)
    
    def setup_timers(self):
        """Timer kurulumları"""
        # UI refresh timer - incremental update ile daha sık refresh mümkün
        self.ui_refresh_timer = QTimer()
        self.ui_refresh_timer.timeout.connect(self.refresh_ui)
        self.ui_refresh_timer.start(10000)  # 10 saniyede bir UI güncelle - incremental update ile hızlı

        # Coalesced UI refresh to avoid frequent refreshes on rapid data updates
        self.ui_coalesce_timer = QTimer()
        self.ui_coalesce_timer.setSingleShot(True)
        self.ui_coalesce_timer.timeout.connect(self.refresh_ui)

        # Status check timer
        self.status_timer = QTimer()
        self.status_timer.timeout.connect(self.check_system_status)
        self.status_timer.start(60000)  # 60 saniyede bir sistem durumu kontrol et
    
    def start_scraper(self):
        """Scraper'ı başlat"""
        try:
            links = self.load_market_links()
            if not links:
                self.logger.error("Market linkleri yüklenemedi")
                return False
                
            self.scraper.start_scraping(links)
            self.logger.info(f"Scraper başlatıldı - {len(links)} link")
            return True
            
        except Exception as e:
            self.logger.error(f"Scraper başlatma hatası: {e}")
            return False
    
    def stop_scraper(self):
        """Scraper'ı durdur"""
        self.scraper.stop_scraping()
        self.logger.info("Scraper durduruldu")
    
    def toggle_scraper(self):
        """Scraper durumunu değiştir"""
        if self.scraper.is_running():
            self.stop_scraper()
        else:
            self.start_scraper()
    
    def load_market_links(self):
        """Market linklerini yükle"""
        links_file = Path(self.config.get('links_file', 'hero_market_links.txt'))
        
        if not links_file.exists():
            self.logger.error(f"Link dosyası bulunamadı: {links_file}")
            return []
        
        try:
            with open(links_file, 'r', encoding='utf-8') as f:
                links = []
                for line_num, line in enumerate(f, 1):
                    line = line.strip()
                    if line and not line.startswith('#'):  # Skip comments and empty lines
                        links.append(line)
            
            self.logger.info(f"{len(links)} market linki yüklendi")
            return links
            
        except Exception as e:
            self.logger.error(f"Link dosyası okuma hatası: {e}")
            return []
    
    def show_main_window(self):
        """Ana pencereyi göster"""
        self.main_window.show()
        self.main_window.raise_()
        self.main_window.activateWindow()
    
    def on_tray_activated(self, reason):
        """Tray icon aktivasyonu"""
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.show_main_window()
    
    def on_data_updated(self, stats):
        """Data güncellendiğinde"""
        self.logger.debug(f"Data güncellendi: {stats}")

        # UI refresh'ü koalese et - incremental update ile hızlı güncelleme
        if not self.ui_coalesce_timer.isActive():
            self.ui_coalesce_timer.start(3000)  # 3s içinde bir kez yenile - incremental update ile hızlı

        # Tray tooltip güncelle - hafif işlem, sorun çıkarmaz
        tooltip = f"FUT Market Monitor\nAktif: {stats.get('active_players', 0)}\nStrong Buy: {stats.get('strong_buy_count', 0)}"
        if hasattr(self, 'tray_icon'):
            self.tray_icon.setToolTip(tooltip)
    
    def on_player_updated_throttled(self, player_data):
        """Oyuncu verisi güncellendiğinde - Throttled"""
        # Alert kontrolü (bu anında çalışmalı)
        if self.should_trigger_alert(player_data):
            self.trigger_alert(player_data)

        # UI güncelleme throttled
        if hasattr(self.main_window, 'request_throttled_update'):
            self.main_window.request_throttled_update()

    def on_player_updated(self, player_data):
        """Oyuncu verisi güncellendiğinde"""
        # Alert kontrolü
        if self.should_trigger_alert(player_data):
            self.trigger_alert(player_data)
    
    def should_trigger_alert(self, player_data):
        """Alert tetiklenip tetiklenmeyeceğini kontrol et"""
        signal = player_data.get('signal', '')
        if signal != 'STRONG BUY':
            return False
        
        # Alert cooldown kontrolü
        player_name = player_data.get('player', '')
        return self.notifications.can_send_alert(player_name)
    
    def trigger_alert(self, player_data):
        """Alert tetikle"""
        player_name = player_data.get('player', 'Unknown')
        inline_price = player_data.get('inline_lowest', 0)
        p1_profit = player_data.get('p1_profit', 0)
        
        # Native notification
        title = f"STRONG BUY: {player_name}"
        message = f"Fiyat: {inline_price:,} | Kâr: +{p1_profit:,}"
        
        self.notifications.show_notification(title, message, player_data)
        
        # Tray icon message
        if hasattr(self, 'tray_icon'):
            self.tray_icon.showMessage(
                title,
                message,
                QSystemTrayIcon.MessageIcon.Information,
                5000  # 5 seconds
            )
        
        self.logger.info(f"ALERT: {player_name} - {inline_price:,}")
    
    def on_scraper_error(self, error_msg):
        """Scraper hata durumu"""
        self.logger.error(f"Scraper hatası: {error_msg}")
        
        # Critical hatalarda bildirim göster
        if "CRITICAL" in error_msg.upper() and hasattr(self, 'tray_icon'):
            self.tray_icon.showMessage(
                "Scraper Hatası",
                error_msg,
                QSystemTrayIcon.MessageIcon.Warning,
                10000
            )
    
    def on_scraper_status_changed(self, is_running, status_msg):
        """Scraper durum değişikliği"""
        status_text = "Scraper: Çalışıyor" if is_running else "Scraper: Durduruldu"
        if hasattr(self, 'scraper_status_action'):
            self.scraper_status_action.setText(status_text)
        
        # Main window'u güncelle
        self.main_window.update_scraper_status(is_running)
        
        self.logger.info(f"Scraper durumu: {status_msg}")
    
    def on_config_changed(self, config_key, value):
        """Config değişikliği"""
        self.config.set(config_key, value)
        self.logger.debug(f"Config güncellendi: {config_key} = {value}")
        
        # Scraper config değişiklikleri
        if config_key in ['batch_size', 'max_workers', 'delays']:
            self.scraper.update_config(self.config)
    
    def manual_refresh(self):
        """Manuel refresh"""
        if self.scraper.is_running():
            self.scraper.force_refresh()
        else:
            # Tek seferlik scrape
            links = self.load_market_links()
            if links:
                self.scraper.scrape_once(links[:10])  # İlk 10 link
    
    def open_investment_dashboard(self):
        """Investment dashboard'ı aç"""
        try:
            if self.investment_window is None or not self.investment_window.isVisible():
                # Create new instance if doesn't exist or was closed
                self.investment_window = InvestmentWindow(database=self.db)
                self.investment_window.show()
                self.logger.info("Investment dashboard opened")
            else:
                # Bring to front if already open
                self.investment_window.raise_()
                self.investment_window.activateWindow()
        except Exception as e:
            self.logger.error(f"Failed to open investment dashboard: {e}")
            QMessageBox.critical(
                self.main_window,
                "Error",
                f"Failed to open investment dashboard: {str(e)}"
            )
    
    def refresh_ui(self):
        """UI periodik güncelleme"""
        if self.main_window.isVisible():
            self.main_window.refresh_display()
    
    def check_system_status(self):
        """Sistem durumu kontrolü"""
        # Memory usage check
        # Database health check
        # Network connectivity check
        pass
    
    def on_alert_shown(self, player_name):
        """Alert gösterildiğinde"""
        self.logger.debug(f"Alert gösterildi: {player_name}")
    
    def quit_application(self):
        """Uygulamadan çık"""
        self.logger.info("Uygulama kapatılıyor...")
        
        # Scraper'ı durdur
        self.stop_scraper()
        
        # Database bağlantısını kapat
        self.db.close()
        
        # Config kaydet
        self.config.save()
        
        # Quit
        QApplication.quit()

def main():
    """Ana giriş noktası"""
    # Tek instance kontrolü
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)  # System tray'de çalışmaya devam et
    
    # Uygulama bilgileri
    app.setApplicationName("FUT Market Monitor")
    app.setApplicationVersion("1.0.0")
    app.setOrganizationName("FUT Tools")
    
    # System tray kontrolü
    if not QSystemTrayIcon.isSystemTrayAvailable():
        QMessageBox.critical(
            None,
            "System Tray",
            "System tray bu sistemde mevcut değil."
        )
        sys.exit(1)
    
    # Ana uygulama
    fut_app = FutMarketApp()
    
    # Ana pencereyi başlangıçta göster
    fut_app.show_main_window()
    
    # Event loop başlat
    return app.exec()

if __name__ == "__main__":
    sys.exit(main())