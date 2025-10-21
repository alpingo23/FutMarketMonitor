"""
Notification System - Desktop bildirim sistemi
Native notifications ve ses uyarıları ile alert yönetimi
"""

import time
import logging
from typing import Dict, Any, Optional
from threading import Lock
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QSystemTrayIcon

class NotificationSystem(QObject):
    """Desktop notification yöneticisi"""
    
    # Signals
    alert_shown = pyqtSignal(str)  # player_name
    notification_clicked = pyqtSignal(dict)  # player_data
    
    def __init__(self, config=None):
        super().__init__()
        
        self.config = config or {}
        self.logger = logging.getLogger('notification_system')
        self.lock = Lock()
        
        # Alert cooldown tracking
        self._alert_cooldowns = {}
        
        # Notification settings
        self.enabled = self.config.get('enable_notifications', True)
        self.sound_enabled = self.config.get('sound_enabled', True)
        self.cooldown_seconds = self.config.get('notification_cooldown', 300)  # 5 minutes
        
        # Sound setup
        self._setup_sound_system()
        
        self.logger.info(f"NotificationSystem initialized - Enabled: {self.enabled}")
    
    def _setup_sound_system(self):
        """Ses sistemi kurulumu"""
        try:
            # Try to import sound libraries
            self._sound_available = False
            
            # Try pygame first
            try:
                import pygame
                pygame.mixer.init()
                self._sound_library = 'pygame'
                self._sound_available = True
                self.logger.info("Sound system: pygame")
            except ImportError:
                pass
            
            # Try playsound as fallback
            if not self._sound_available:
                try:
                    import playsound
                    self._sound_library = 'playsound'
                    self._sound_available = True
                    self.logger.info("Sound system: playsound")
                except ImportError:
                    pass
            
            # Try winsound for Windows
            if not self._sound_available:
                try:
                    import winsound
                    self._sound_library = 'winsound'
                    self._sound_available = True
                    self.logger.info("Sound system: winsound")
                except ImportError:
                    pass
            
            if not self._sound_available:
                self.logger.warning("No sound library available")
                
        except Exception as e:
            self.logger.error(f"Sound system setup error: {e}")
            self._sound_available = False
    
    def show_notification(self, title: str, message: str, player_data: Optional[Dict[str, Any]] = None):
        """Desktop bildirim göster"""
        if not self.enabled:
            return
        
        try:
            # Play sound if enabled
            if self.sound_enabled and self._sound_available:
                self._play_notification_sound()
            
            # Show native notification
            self._show_native_notification(title, message)
            
            # Emit signal
            if player_data:
                player_name = player_data.get('player', 'Unknown')
                self.alert_shown.emit(player_name)
                
                # Update cooldown
                with self.lock:
                    self._alert_cooldowns[player_name] = time.time()
            
            self.logger.info(f"Notification shown: {title}")
            
        except Exception as e:
            self.logger.error(f"Error showing notification: {e}")
    
    def _show_native_notification(self, title: str, message: str):
        """Native sistem bildirimi göster"""
        try:
            # Windows
            import platform
            if platform.system() == "Windows":
                try:
                    from win10toast import ToastNotifier
                    toaster = ToastNotifier()
                    toaster.show_toast(
                        title=title,
                        msg=message,
                        duration=10,
                        threaded=True
                    )
                except ImportError:
                    # Fallback to plyer
                    try:
                        from plyer import notification
                        notification.notify(
                            title=title,
                            message=message,
                            app_name="FUT Market Monitor",
                            timeout=10
                        )
                    except ImportError:
                        self.logger.warning("No notification library available")
            
            # Linux/Mac
            else:
                try:
                    from plyer import notification
                    notification.notify(
                        title=title,
                        message=message,
                        app_name="FUT Market Monitor",
                        timeout=10
                    )
                except ImportError:
                    self.logger.warning("plyer not available for notifications")
                    
        except Exception as e:
            self.logger.error(f"Native notification error: {e}")
    
    def _play_notification_sound(self):
        """Bildirim sesi çal"""
        if not self._sound_available:
            return
        
        try:
            sound_file = Path("assets/notification.wav")
            
            if self._sound_library == 'pygame':
                import pygame
                if sound_file.exists():
                    pygame.mixer.music.load(str(sound_file))
                    pygame.mixer.music.play()
                else:
                    # System beep
                    pygame.mixer.init(frequency=22050, size=-16, channels=2, buffer=512)
                    pygame.mixer.beep()
            
            elif self._sound_library == 'playsound':
                if sound_file.exists():
                    from playsound import playsound
                    playsound(str(sound_file), block=False)
                else:
                    # System beep
                    print("\a")  # Terminal beep
            
            elif self._sound_library == 'winsound':
                import winsound
                if sound_file.exists():
                    winsound.PlaySound(str(sound_file), winsound.SND_FILENAME | winsound.SND_ASYNC)
                else:
                    winsound.Beep(800, 300)  # 800Hz for 300ms
                    
        except Exception as e:
            self.logger.error(f"Sound playback error: {e}")
    
    def can_send_alert(self, player_name: str) -> bool:
        """Alert cooldown kontrolü"""
        with self.lock:
            last_alert_time = self._alert_cooldowns.get(player_name, 0)
            current_time = time.time()
            
            if current_time - last_alert_time >= self.cooldown_seconds:
                return True
            
            return False
    
    def get_remaining_cooldown(self, player_name: str) -> int:
        """Kalan cooldown süresi (saniye)"""
        with self.lock:
            last_alert_time = self._alert_cooldowns.get(player_name, 0)
            current_time = time.time()
            elapsed = current_time - last_alert_time
            remaining = max(0, self.cooldown_seconds - elapsed)
            return int(remaining)
    
    def clear_cooldowns(self):
        """Tüm alert cooldown'larını temizle"""
        with self.lock:
            self._alert_cooldowns.clear()
        
        self.logger.info("Alert cooldowns cleared")
    
    def set_enabled(self, enabled: bool):
        """Bildirimleri etkinleştir/devre dışı bırak"""
        self.enabled = enabled
        self.logger.info(f"Notifications {'enabled' if enabled else 'disabled'}")
    
    def set_sound_enabled(self, enabled: bool):
        """Ses uyarılarını etkinleştir/devre dışı bırak"""
        self.sound_enabled = enabled
        self.logger.info(f"Notification sounds {'enabled' if enabled else 'disabled'}")
    
    def set_cooldown(self, seconds: int):
        """Alert cooldown süresini ayarla"""
        self.cooldown_seconds = max(30, seconds)  # Minimum 30 saniye
        self.logger.info(f"Alert cooldown set to {self.cooldown_seconds} seconds")
    
    def test_notification(self):
        """Test bildirimi gönder"""
        test_data = {
            'player': 'Test Player',
            'inline_lowest': 50000,
            'p1_profit': 8000
        }
        
        self.show_notification(
            "Test Notification",
            "Bu bir test bildirimidir",
            test_data
        )
    
    def get_stats(self) -> Dict[str, Any]:
        """Bildirim istatistikleri"""
        with self.lock:
            active_cooldowns = len([
                name for name, last_time in self._alert_cooldowns.items()
                if time.time() - last_time < self.cooldown_seconds
            ])
        
        return {
            'enabled': self.enabled,
            'sound_enabled': self.sound_enabled,
            'sound_available': self._sound_available,
            'cooldown_seconds': self.cooldown_seconds,
            'active_cooldowns': active_cooldowns,
            'total_players_tracked': len(self._alert_cooldowns)
        }
    
    def update_config(self, config: Dict[str, Any]):
        """Konfigürasyonu güncelle"""
        self.config.update(config)
        
        # Apply new settings
        self.enabled = config.get('enable_notifications', self.enabled)
        self.sound_enabled = config.get('sound_enabled', self.sound_enabled)
        self.cooldown_seconds = config.get('notification_cooldown', self.cooldown_seconds)
        
        self.logger.info("Notification config updated")