"""
Blacklist Manager - High-price player filtering
Automatically blacklists players with prices above threshold
"""

import time
import logging
from typing import Dict, Any, List, Set
from threading import Lock

class BlacklistManager:
    """Yüksek fiyatlı oyuncuları yöneten blacklist sistemi"""
    
    def __init__(self, database, threshold: int = 700000):
        self.database = database
        self.threshold = threshold
        self.lock = Lock()
        self.logger = logging.getLogger('blacklist_manager')
        
        # Memory cache for faster lookups
        self._cache = set()
        self._cache_loaded = False
        
        self.logger.info(f"BlacklistManager initialized with threshold: {threshold:,}")
    
    def is_blacklisted(self, url: str) -> bool:
        """URL blacklist'te mi kontrol et"""
        with self.lock:
            # Load cache if not loaded
            if not self._cache_loaded:
                self._load_cache()
            
            return url in self._cache
    
    def add_to_blacklist(self, url: str, reason: str = ""):
        """URL'yi blacklist'e ekle"""
        try:
            with self.lock:
                # Database'e ekle
                self.database.add_to_blacklist(url, reason)
                
                # Cache'e ekle
                self._cache.add(url)
                
                self.logger.info(f"Blacklisted: {url} - {reason}")
                
        except Exception as e:
            self.logger.error(f"Error adding to blacklist {url}: {e}")
    
    def remove_from_blacklist(self, url: str):
        """URL'yi blacklist'ten çıkar"""
        try:
            with self.lock:
                # Database'den çıkar
                self.database.remove_from_blacklist(url)
                
                # Cache'den çıkar
                self._cache.discard(url)
                
                self.logger.info(f"Removed from blacklist: {url}")
                
        except Exception as e:
            self.logger.error(f"Error removing from blacklist {url}: {e}")
    
    def clear_blacklist(self):
        """Tüm blacklist'i temizle"""
        try:
            with self.lock:
                # Database'i temizle
                self.database.clear_blacklist()
                
                # Cache'i temizle
                self._cache.clear()
                
                self.logger.info("Blacklist cleared")
                
        except Exception as e:
            self.logger.error(f"Error clearing blacklist: {e}")
    
    def get_blacklisted_urls(self) -> List[str]:
        """Blacklisted URL'leri al"""
        try:
            return self.database.get_blacklisted_urls()
        except Exception as e:
            self.logger.error(f"Error getting blacklisted URLs: {e}")
            return []
    
    def update_threshold(self, new_threshold: int):
        """Threshold güncelle"""
        self.threshold = new_threshold
        self.logger.info(f"Threshold updated to: {new_threshold:,}")
    
    def get_stats(self) -> Dict[str, Any]:
        """Blacklist istatistikleri"""
        try:
            blacklisted_urls = self.get_blacklisted_urls()
            return {
                'total_blacklisted': len(blacklisted_urls),
                'current_threshold': self.threshold,
                'cache_size': len(self._cache)
            }
        except Exception as e:
            self.logger.error(f"Error getting blacklist stats: {e}")
            return {}
    
    def _load_cache(self):
        """Cache'i database'den yükle"""
        try:
            blacklisted_urls = self.database.get_blacklisted_urls()
            self._cache = set(blacklisted_urls)
            self._cache_loaded = True
            
            self.logger.debug(f"Blacklist cache loaded: {len(self._cache)} URLs")
            
        except Exception as e:
            self.logger.error(f"Error loading blacklist cache: {e}")
            self._cache = set()
            self._cache_loaded = True
    
    def refresh_cache(self):
        """Cache'i yeniden yükle"""
        with self.lock:
            self._cache_loaded = False
            self._load_cache()