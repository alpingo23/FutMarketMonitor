"""
Scraping Engine - Fixed version
İlk başlatmada tüm URL'leri scrape etmek için düzeltildi
"""

import time
import random
import hashlib
from typing import List, Dict, Any, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Thread, Event, Lock
from queue import Queue, Empty
from urllib.parse import urlparse, parse_qsl, urlencode, urlunparse

from PyQt6.QtCore import QObject, pyqtSignal, QTimer
from bs4 import BeautifulSoup
import requests
import cloudscraper

from utils.web_utils import WebSession, parse_market_page
from utils.data_utils import calculate_profit_signals
from core.blacklist_manager import BlacklistManager

class ScraperEngine(QObject):
    """Ana scraping motoru - Fixed version"""
    
    # Signals
    data_updated = pyqtSignal(dict)
    player_updated = pyqtSignal(dict)
    batch_completed = pyqtSignal(int, dict)
    error_occurred = pyqtSignal(str)
    status_changed = pyqtSignal(bool, str)
    
    def __init__(self, config, database):
        super().__init__()
        
        self.config = config
        self.database = database
        self.logger = self._setup_logger()
        
        # Scraping state
        self._running = False
        self._stop_event = Event()
        self._scraper_thread = None
        self._lock = Lock()
        
        # Store initial URLs
        self._initial_urls = []
        self._first_run = True
        
        # Queues
        self._url_queue = Queue()
        self._result_queue = Queue()
        
        # Web session
        self.web_session = WebSession(
            user_agent=self.config.get('user_agent'),
            delay_range=self.config.get('delays', (0.3, 0.9))
        )
        
        # Blacklist manager
        self.blacklist = BlacklistManager(
            database=database,
            threshold=self.config.get('blacklist_threshold', 1500000)
        )
        
        # Statistics
        self.stats = {
            'total_processed': 0,
            'successful_scrapes': 0,
            'failed_scrapes': 0,
            'blacklisted': 0,
            'strong_buy_count': 0,
            'active_players': 0,
            'last_update': None
        }
        
        # Result processing timer - daha yavaş interval donmayı azaltır
        self.result_timer = QTimer()
        self.result_timer.timeout.connect(self._process_results)
        # Limit results processed per tick to avoid blocking UI thread
        try:
            # ConfigManager provides get(); allow both list/tuple or int for safety
            self._results_per_tick = int(getattr(self.config, 'get', lambda k, d=None: d)('results_per_tick', 10))
        except Exception:
            self._results_per_tick = 10  # Daha az veri, daha az UI donması
    
    def _setup_logger(self):
        """Logger kurulumu"""
        import logging
        logger = logging.getLogger('scraper_engine')
        return logger
    
    def start_scraping(self, urls: List[str]):
        """Scraping başlat"""
        if self._running:
            self.logger.warning("Scraper zaten çalışıyor")
            return
        
        with self._lock:
            self._running = True
            self._stop_event.clear()
        
        # Store URLs for initial run
        clean_urls = self._prepare_urls(urls)
        self._initial_urls = clean_urls
        
        # İlk çalıştırmada tüm URL'leri queue'ya ekle
        if self._first_run:
            for url in clean_urls:
                self._url_queue.put(url)
            self.logger.info(f"İlk çalıştırma - {len(clean_urls)} URL queue'ya eklendi")
        
        # Scraper thread başlat
        self._scraper_thread = Thread(target=self._scraper_worker, daemon=True)
        self._scraper_thread.start()

        # Result processing başlat - incremental update ile daha sık işleme mümkün
        self.result_timer.start(3000)  # 3 saniye aralıkla işle - incremental update ile hızlı
        
        self.status_changed.emit(True, f"Scraping başlatıldı - {len(clean_urls)} URL")
        self.logger.info(f"Scraping başlatıldı - {len(clean_urls)} URL")
    
    def stop_scraping(self):
        """Scraping durdur"""
        if not self._running:
            return
        
        with self._lock:
            self._running = False
            self._stop_event.set()
        
        # Result timer durdur
        self.result_timer.stop()
        
        # Thread'in bitmesini bekle
        if self._scraper_thread and self._scraper_thread.is_alive():
            self._scraper_thread.join(timeout=5.0)
        
        self.status_changed.emit(False, "Scraping durduruldu")
        self.logger.info("Scraping durduruldu")
    
    def is_running(self) -> bool:
        """Scraper çalışıyor mu?"""
        return self._running
    
    def force_refresh(self):
        """Mevcut cache'i bypass ederek refresh zorla"""
        if not self._running:
            return
        
        # Tüm URL'leri queue'ya ekle
        for url in self._initial_urls:
            if not self.blacklist.is_blacklisted(url):
                self._url_queue.put(url)
        
        self.logger.info(f"Force refresh - {len(self._initial_urls)} URL queue'ya eklendi")
    
    def scrape_once(self, urls: List[str]):
        """Tek seferlik scrape (non-continuous)"""
        if self._running:
            self.logger.warning("Sürekli scraping çalışırken tek seferlik scrape yapılamaz")
            return
        
        clean_urls = self._prepare_urls(urls)
        
        # Sync scraping
        results = []
        batch_size = min(10, len(clean_urls))
        max_workers = min(4, self.config.get('max_workers', 8))
        
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            # Submit jobs
            future_to_url = {}
            for i, url in enumerate(clean_urls[:batch_size]):
                if not self.blacklist.is_blacklisted(url):
                    future = executor.submit(self._scrape_single_url, url)
                    future_to_url[future] = url
            
            # Collect results
            for future in as_completed(future_to_url):
                url = future_to_url[future]
                try:
                    result = future.result()
                    if result:
                        results.append(result)
                        self._process_single_result(result)
                except Exception as e:
                    self.logger.error(f"Single scrape failed for {url}: {e}")
        
        self.logger.info(f"Tek seferlik scrape tamamlandı - {len(results)} sonuç")
    
    def update_config(self, new_config):
        """Config güncelle"""
        self.config = new_config
        
        # Web session güncelle
        self.web_session.update_config(
            delay_range=new_config.get('delays', (0.3, 0.9))
        )
        
        # Blacklist threshold güncelle
        self.blacklist.update_threshold(
            new_config.get('blacklist_threshold', 1500000)
        )
        
        self.logger.info("Config güncellendi")
    
    def _prepare_urls(self, urls: List[str]) -> List[str]:
        """URLs'leri hazırla ve temizle"""
        clean_urls = []
        
        for url in urls:
            clean_url = self._force_platform_pc(url.strip())
            if clean_url and not self.blacklist.is_blacklisted(clean_url):
                clean_urls.append(clean_url)
        
        self.logger.info(f"URLs hazırlandı: {len(urls)} -> {len(clean_urls)}")
        return clean_urls
    
    def _force_platform_pc(self, url: str) -> str:
        """URL'de platform=pc zorla"""
        try:
            parsed = urlparse(url)
            query_params = dict(parse_qsl(parsed.query))
            query_params['platform'] = 'pc'
            
            new_query = urlencode(query_params)
            return urlunparse((
                parsed.scheme, parsed.netloc, parsed.path,
                parsed.params, new_query, parsed.fragment
            ))
        except Exception:
            return url
    
    def _scraper_worker(self):
        """Ana scraper worker thread - Fixed version"""
        batch_size = self.config.get('batch_size', 20)
        max_workers = self.config.get('max_workers', 8)
        cache_ttl = self.config.get('cache_ttl', 60)
        
        # İlk çalıştırmada daha küçük batch size kullan - UI donmasını önler
        first_run_batch_size = 10
        
        batch_count = 0
        
        while self._running and not self._stop_event.is_set():
            try:
                urls_to_process = []
                
                # İlk çalıştırmada queue'dan URL al
                if self._first_run:
                    # İlk çalıştırmada daha küçük batch size
                    current_batch_size = first_run_batch_size
                    
                    # Queue'dan mevcut URL'leri al
                    while not self._url_queue.empty() and len(urls_to_process) < current_batch_size:
                        try:
                            url = self._url_queue.get_nowait()
                            urls_to_process.append(url)
                        except Empty:
                            break
                    
                    # İlk batch'i işle
                    if urls_to_process:
                        batch_count += 1
                        self._process_batch(urls_to_process, batch_count, 1, 1)
                        
                        # Queue boşsa first run tamamlandı
                        if self._url_queue.empty():
                            self._first_run = False
                            self.logger.info("İlk tarama tamamlandı, normal cycle'a geçiliyor")
                        else:
                            # İlk çalıştırmada batch'ler arası daha uzun bekle
                            self._stop_event.wait(10)
                    
                    # Queue boşsa ve first run'sa, kısa bekle
                    if not urls_to_process:
                        self._stop_event.wait(5)
                        continue
                
                else:
                    # Normal operation - expired URLs'leri kontrol et
                    expired_urls = self.database.get_expired_urls(cache_ttl)
                    
                    # Blacklist filtresi
                    expired_urls = [url for url in expired_urls 
                                  if not self.blacklist.is_blacklisted(url)]
                    
                    if not expired_urls:
                        self.logger.debug("Expired URL yok, 30s bekleniyor...")
                        self._stop_event.wait(30)
                        continue
                    
                    # Batch'leri işle
                    total_batches = (len(expired_urls) + batch_size - 1) // batch_size
                    
                    for batch_idx in range(total_batches):
                        if self._stop_event.is_set():
                            break
                        
                        start_idx = batch_idx * batch_size
                        end_idx = min(start_idx + batch_size, len(expired_urls))
                        batch_urls = expired_urls[start_idx:end_idx]
                        
                        batch_count += 1
                        self._process_batch(batch_urls, batch_count, batch_idx + 1, total_batches)
                        
                        # Inter-batch delay
                        if batch_idx < total_batches - 1:
                            self._stop_event.wait(5)
                    
                    # Cycle completed
                    self.logger.info(f"Scraping cycle tamamlandı - {len(expired_urls)} URL işlendi")
                    
                    # Next cycle delay
                    cycle_delay = self.config.get('cycle_delay', 60)
                    self._stop_event.wait(cycle_delay)
                
            except Exception as e:
                self.logger.error(f"Scraper worker hatası: {e}")
                self.error_occurred.emit(f"CRITICAL: {str(e)}")
                self._stop_event.wait(10)  # Error recovery delay
    
    def _process_batch(self, urls: List[str], batch_num: int, batch_idx: int, total_batches: int):
        """Batch'i işle"""
        start_time = time.time()
        max_workers = min(len(urls), self.config.get('max_workers', 8))
        
        self.logger.info(f"BATCH #{batch_num} START: {len(urls)} URLs ({batch_idx}/{total_batches})")
        
        results = []
        
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            # Submit all URLs
            future_to_url = {}
            for url in urls:
                future = executor.submit(self._scrape_single_url, url)
                future_to_url[future] = url
            
            # Collect results
            completed = 0
            for future in as_completed(future_to_url):
                if self._stop_event.is_set():
                    break
                
                url = future_to_url[future]
                try:
                    result = future.result()
                    completed += 1
                    
                    if result:
                        results.append(result)
                        # Queue'ya result ekle
                        self._result_queue.put(result)
                    
                except Exception as e:
                    self.stats['failed_scrapes'] += 1
                    self.logger.error(f"Batch scrape failed for {url}: {e}")
        
        batch_time = time.time() - start_time
        self.stats['total_processed'] += len(urls)
        
        batch_stats = {
            'batch_number': batch_num,
            'urls_processed': len(urls),
            'successful': len(results),
            'failed': len(urls) - len(results),
            'duration': batch_time
        }
        
        self.batch_completed.emit(batch_num, batch_stats)
        self.logger.info(f"BATCH #{batch_num} COMPLETE: {len(results)}/{len(urls)} başarılı, {batch_time:.1f}s")
    
    def _scrape_single_url(self, url: str) -> Optional[Dict[str, Any]]:
        """Tek URL'yi scrape et"""
        try:
            # Web request
            html_content = self.web_session.fetch_url(url)
            
            # Parse HTML
            result = parse_market_page(html_content, url)
            
            if result:
                # Profit calculations
                result = calculate_profit_signals(result)
                
                # Blacklist check
                inline_lowest = result.get('inline_lowest', 0)
                if inline_lowest >= self.blacklist.threshold:
                    self.blacklist.add_to_blacklist(url, f"High price: {inline_lowest:,}")
                    self.stats['blacklisted'] += 1
                    return None
                
                # Add timestamp
                result['_ts'] = int(time.time())
                result['_url'] = url
                
                self.stats['successful_scrapes'] += 1
                return result
            
            return None
            
        except Exception as e:
            self.stats['failed_scrapes'] += 1
            raise e
    
    def _process_results(self):
        """Result queue'dan sonuçları işle - throttled"""
        processed_count = 0
        strong_buy_alerts = []

        # Process up to N results per tick to keep UI responsive
        max_to_process = max(1, int(getattr(self, '_results_per_tick', 50)))

        while processed_count < max_to_process:
            try:
                result = self._result_queue.get_nowait()
                # Database'e kaydet
                self.database.save_player_data(result)

                # Strong buy alert kontrolü
                if result.get('signal') == 'STRONG BUY':
                    strong_buy_alerts.append(result)

                # Single player update signal KALDIRILDI - UI donmasına neden oluyor
                # self.player_updated.emit(result)

                processed_count += 1
            except Empty:
                break

        if processed_count > 0:
            # Stats güncelle
            self._update_stats()

            # Data updated signal - sadece bu kullanılacak
            self.data_updated.emit(self.stats.copy())

            self.logger.debug(
                f"Processed {processed_count} results this tick (limit {max_to_process}), alerts={len(strong_buy_alerts)}"
            )
    
    def _process_single_result(self, result: Dict[str, Any]):
        """Tek sonuç için işlem (scrape_once için)"""
        # Database'e kaydet
        self.database.save_player_data(result)
        
        # Signal emit
        self.player_updated.emit(result)
        
        self.logger.debug(f"Single result processed: {result.get('player', 'Unknown')}")
    
    def _update_stats(self):
        """İstatistikleri güncelle"""
        # Database'den güncel stats al
        db_stats = self.database.get_summary_stats()
        
        # Mevcut stats ile merge et
        self.stats.update({
            'active_players': db_stats.get('total_players', 0),
            'strong_buy_count': db_stats.get('strong_buy_count', 0),
            'last_update': int(time.time())
        })
    
    def get_stats(self) -> Dict[str, Any]:
        """Güncel istatistikler"""
        return self.stats.copy()
    
    def get_recent_alerts(self) -> List[Dict[str, Any]]:
        """Son alert'ler"""
        return self.database.get_recent_strong_buys(limit=10)