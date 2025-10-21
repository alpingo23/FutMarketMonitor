"""
Database Manager - SQLite tabanlı veri yönetimi
Thread-safe operations ve optimized queries
"""

import sqlite3
import json
import time
from pathlib import Path
from typing import Dict, Any, List, Optional
from contextlib import contextmanager
from threading import Lock
import logging

class DatabaseManager:
    """SQLite database yöneticisi"""
    
    def __init__(self, db_path: str = "fut_market.db"):
        self.db_path = Path(db_path)
        self.lock = Lock()
        self.logger = logging.getLogger('database')
        
        # Initialize database
        self.init_database()
    
    def init_database(self):
        """Database ve tabloları oluştur"""
        with self.get_connection() as conn:
            cursor = conn.cursor()
            
            # Players table
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS players (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT UNIQUE NOT NULL,
                    player_name TEXT NOT NULL,
                    data_json TEXT NOT NULL,
                    last_updated INTEGER NOT NULL,
                    signal TEXT,
                    inline_lowest INTEGER,
                    p1_profit INTEGER,
                    strong_buy_price INTEGER,
                    created_at INTEGER DEFAULT (strftime('%s', 'now'))
                )
            ''')
            
            # Indexes for performance
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_players_url ON players(url)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_players_signal ON players(signal)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_players_updated ON players(last_updated)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_players_inline ON players(inline_lowest)')
            
            # Blacklist table
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS blacklist (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    url TEXT UNIQUE NOT NULL,
                    reason TEXT,
                    created_at INTEGER DEFAULT (strftime('%s', 'now'))
                )
            ''')
            
            # Alerts history table
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS alerts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    player_name TEXT NOT NULL,
                    signal TEXT NOT NULL,
                    inline_lowest INTEGER,
                    p1_profit INTEGER,
                    created_at INTEGER DEFAULT (strftime('%s', 'now'))
                )
            ''')
            
            # Settings table
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at INTEGER DEFAULT (strftime('%s', 'now'))
                )
            ''')
            
            # Investments table
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS investments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    futbin_url TEXT UNIQUE NOT NULL,
                    player_name TEXT NOT NULL,
                    quantity INTEGER NOT NULL,
                    avg_buy_price INTEGER NOT NULL,
                    current_price INTEGER DEFAULT 0,
                    last_updated INTEGER DEFAULT 0,
                    created_at INTEGER DEFAULT (strftime('%s', 'now'))
                )
            ''')
            
            # Indexes for investments
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_investments_url ON investments(futbin_url)')
            cursor.execute('CREATE INDEX IF NOT EXISTS idx_investments_player ON investments(player_name)')
            
            conn.commit()
            
        self.logger.info(f"Database initialized: {self.db_path}")
    
    @contextmanager
    def get_connection(self):
        """Thread-safe database connection"""
        with self.lock:
            conn = sqlite3.connect(
                self.db_path,
                timeout=30,
                check_same_thread=False
            )
            conn.row_factory = sqlite3.Row  # Dict-like access
            try:
                yield conn
            finally:
                conn.close()
    
    def save_player_data(self, player_data: Dict[str, Any]) -> bool:
        """Oyuncu verisini kaydet/güncelle"""
        try:
            url = player_data.get('_url', '')
            if not url:
                self.logger.error("Player data missing URL")
                return False
            
            player_name = player_data.get('player', 'Unknown')
            data_json = json.dumps(player_data, ensure_ascii=False)
            timestamp = int(time.time())
            signal = player_data.get('signal', '')
            inline_lowest = int(player_data.get('inline_lowest', 0))
            p1_profit = int(player_data.get('p1_profit', 0))
            strong_buy_price = int(player_data.get('strong_buy_price', 0))
            
            with self.get_connection() as conn:
                cursor = conn.cursor()
                
                # Upsert operation
                cursor.execute('''
                    INSERT OR REPLACE INTO players 
                    (url, player_name, data_json, last_updated, signal, inline_lowest, p1_profit, strong_buy_price)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ''', (url, player_name, data_json, timestamp, signal, inline_lowest, p1_profit, strong_buy_price))
                
                conn.commit()
                
                # Log alert if strong buy
                if signal == 'STRONG BUY':
                    self.log_alert(player_name, signal, inline_lowest, p1_profit)
                
                return True
                
        except Exception as e:
            self.logger.error(f"Error saving player data: {e}")
            return False
    
    def get_player_data(self, url: str) -> Optional[Dict[str, Any]]:
        """Tek oyuncu verisini al"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    SELECT data_json, last_updated FROM players WHERE url = ?
                ''', (url,))
                
                row = cursor.fetchone()
                if row:
                    data = json.loads(row['data_json'])
                    data['_ts'] = row['last_updated']
                    return data
                    
                return None
                
        except Exception as e:
            self.logger.error(f"Error getting player data for {url}: {e}")
            return None
    
    def get_all_players(self, limit: int = 1000) -> List[Dict[str, Any]]:
        """Tüm oyuncu verilerini al (max 1000 kayıt)"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    SELECT data_json, last_updated FROM players 
                    ORDER BY inline_lowest ASC
                    LIMIT ?
                ''', (limit,))
                
                players = []
                for row in cursor.fetchall():
                    data = json.loads(row['data_json'])
                    data['_ts'] = row['last_updated']
                    players.append(data)
                
                return players
                
        except Exception as e:
            self.logger.error(f"Error getting all players: {e}")
            return []
    
    def get_players_paginated(self, limit: int = 500, offset: int = 0) -> List[Dict[str, Any]]:
        """Oyuncu verilerini sayfalı olarak al"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    SELECT data_json, last_updated FROM players 
                    ORDER BY inline_lowest ASC
                    LIMIT ? OFFSET ?
                ''', (limit, offset))
                
                players = []
                for row in cursor.fetchall():
                    data = json.loads(row['data_json'])
                    data['_ts'] = row['last_updated']
                    players.append(data)
                
                return players
                
        except Exception as e:
            self.logger.error(f"Error getting paginated players: {e}")
            return []
    
    def get_players_updated_since(self, timestamp: int) -> List[Dict[str, Any]]:
        """Belirli bir zamandan sonra güncellenen oyuncuları al"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    SELECT data_json, last_updated FROM players 
                    WHERE last_updated > ?
                    ORDER BY inline_lowest ASC
                ''', (timestamp,))
                
                players = []
                for row in cursor.fetchall():
                    data = json.loads(row['data_json'])
                    data['_ts'] = row['last_updated']
                    players.append(data)
                
                return players
                
        except Exception as e:
            self.logger.error(f"Error getting updated players: {e}")
            return []
    
    def get_expired_urls(self, ttl_seconds: int = 60, force_all: bool = False) -> List[str]:
        """TTL'si geçmiş URL'leri al"""
        try:
            current_time = int(time.time())
            cutoff_time = current_time - ttl_seconds
            
            with self.get_connection() as conn:
                cursor = conn.cursor()
                
                if force_all:
                    cursor.execute('SELECT url FROM players')
                else:
                    cursor.execute('''
                        SELECT url FROM players 
                        WHERE last_updated < ? OR last_updated IS NULL
                    ''', (cutoff_time,))
                
                return [row['url'] for row in cursor.fetchall()]
                
        except Exception as e:
            self.logger.error(f"Error getting expired URLs: {e}")
            return []
    
    def get_summary_stats(self) -> Dict[str, Any]:
        """Özet istatistikler"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                
                # Total players
                cursor.execute('SELECT COUNT(*) as total FROM players')
                total_players = cursor.fetchone()['total']
                
                # Signal counts
                cursor.execute('''
                    SELECT signal, COUNT(*) as count 
                    FROM players 
                    GROUP BY signal
                ''')
                signal_counts = {row['signal']: row['count'] for row in cursor.fetchall()}
                
                # Recent updates
                one_hour_ago = int(time.time()) - 3600
                cursor.execute('''
                    SELECT COUNT(*) as recent 
                    FROM players 
                    WHERE last_updated > ?
                ''', (one_hour_ago,))
                recent_updates = cursor.fetchone()['recent']
                
                return {
                    'total_players': total_players,
                    'strong_buy_count': signal_counts.get('STRONG BUY', 0),
                    'buy_count': signal_counts.get('BUY', 0),
                    'dont_buy_count': signal_counts.get("DON'T BUY", 0),
                    'recent_updates': recent_updates,
                    'signal_distribution': signal_counts
                }
                
        except Exception as e:
            self.logger.error(f"Error getting summary stats: {e}")
            return {}
    
    def get_recent_strong_buys(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Son strong buy'ları al"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    SELECT data_json, last_updated 
                    FROM players 
                    WHERE signal = 'STRONG BUY'
                    ORDER BY last_updated DESC 
                    LIMIT ?
                ''', (limit,))
                
                results = []
                for row in cursor.fetchall():
                    data = json.loads(row['data_json'])
                    data['_ts'] = row['last_updated']
                    results.append(data)
                
                return results
                
        except Exception as e:
            self.logger.error(f"Error getting recent strong buys: {e}")
            return []
    
    def log_alert(self, player_name: str, signal: str, inline_lowest: int, p1_profit: int):
        """Alert'i logla"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    INSERT INTO alerts (player_name, signal, inline_lowest, p1_profit)
                    VALUES (?, ?, ?, ?)
                ''', (player_name, signal, inline_lowest, p1_profit))
                conn.commit()
                
        except Exception as e:
            self.logger.error(f"Error logging alert: {e}")
    
    def get_alert_history(self, hours: int = 24) -> List[Dict[str, Any]]:
        """Alert geçmişi"""
        try:
            cutoff_time = int(time.time()) - (hours * 3600)
            
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    SELECT * FROM alerts 
                    WHERE created_at > ?
                    ORDER BY created_at DESC
                ''', (cutoff_time,))
                
                return [dict(row) for row in cursor.fetchall()]
                
        except Exception as e:
            self.logger.error(f"Error getting alert history: {e}")
            return []
    
    def add_to_blacklist(self, url: str, reason: str = ""):
        """Blacklist'e ekle"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    INSERT OR IGNORE INTO blacklist (url, reason)
                    VALUES (?, ?)
                ''', (url, reason))
                conn.commit()
                
        except Exception as e:
            self.logger.error(f"Error adding to blacklist: {e}")
    
    def is_blacklisted(self, url: str) -> bool:
        """URL blacklist'te mi?"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('SELECT 1 FROM blacklist WHERE url = ?', (url,))
                return cursor.fetchone() is not None
                
        except Exception as e:
            self.logger.error(f"Error checking blacklist: {e}")
            return False
    
    def get_blacklisted_urls(self) -> List[str]:
        """Blacklisted URL'leri al"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('SELECT url FROM blacklist')
                return [row['url'] for row in cursor.fetchall()]
                
        except Exception as e:
            self.logger.error(f"Error getting blacklisted URLs: {e}")
            return []
    
    def remove_from_blacklist(self, url: str):
        """Blacklist'ten kaldır"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('DELETE FROM blacklist WHERE url = ?', (url,))
                conn.commit()
                
        except Exception as e:
            self.logger.error(f"Error removing from blacklist: {e}")
    
    def clear_blacklist(self):
        """Blacklist'i temizle"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('DELETE FROM blacklist')
                conn.commit()
                
        except Exception as e:
            self.logger.error(f"Error clearing blacklist: {e}")
    
    def clear_cache(self):
        """Cache'i temizle"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('DELETE FROM players')
                conn.commit()
                
        except Exception as e:
            self.logger.error(f"Error clearing cache: {e}")
    
    def set_setting(self, key: str, value: Any):
        """Setting kaydet"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    INSERT OR REPLACE INTO settings (key, value, updated_at)
                    VALUES (?, ?, ?)
                ''', (key, json.dumps(value), int(time.time())))
                conn.commit()
                
        except Exception as e:
            self.logger.error(f"Error setting {key}: {e}")
    
    def get_setting(self, key: str, default: Any = None) -> Any:
        """Setting al"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('SELECT value FROM settings WHERE key = ?', (key,))
                row = cursor.fetchone()
                
                if row:
                    return json.loads(row['value'])
                return default
                
        except Exception as e:
            self.logger.error(f"Error getting setting {key}: {e}")
            return default
    
    def optimize_database(self):
        """Database optimizasyonu"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                
                # Remove old alerts (older than 7 days)
                week_ago = int(time.time()) - (7 * 24 * 3600)
                cursor.execute('DELETE FROM alerts WHERE created_at < ?', (week_ago,))
                
                # Vacuum database
                cursor.execute('VACUUM')
                
                conn.commit()
                
            self.logger.info("Database optimized")
            
        except Exception as e:
            self.logger.error(f"Error optimizing database: {e}")
    
    def get_database_size(self) -> int:
        """Database boyutu (bytes)"""
        try:
            return self.db_path.stat().st_size if self.db_path.exists() else 0
        except Exception:
            return 0
    
    def backup_database(self, backup_path: str):
        """Database yedekle"""
        try:
            import shutil
            shutil.copy2(self.db_path, backup_path)
            self.logger.info(f"Database backed up to {backup_path}")
            return True
            
        except Exception as e:
            self.logger.error(f"Error backing up database: {e}")
            return False
    
    def add_investment(self, url: str, quantity: int, avg_buy_price: int, player_name: str = "") -> bool:
        """Yeni yatırım ekle"""
        try:
            # Extract player name from URL if not provided
            if not player_name:
                from utils.web_utils import parse_player_name_from_url
                player_name = parse_player_name_from_url(url)
            
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    INSERT INTO investments (futbin_url, player_name, quantity, avg_buy_price)
                    VALUES (?, ?, ?, ?)
                ''', (url, player_name, quantity, avg_buy_price))
                conn.commit()
                self.logger.info(f"Investment added: {player_name} x{quantity} @ {avg_buy_price:,}")
                return True
                
        except sqlite3.IntegrityError:
            self.logger.warning(f"Investment already exists: {url}")
            return False
        except Exception as e:
            self.logger.error(f"Error adding investment: {e}")
            return False
    
    def get_all_investments(self) -> List[Dict[str, Any]]:
        """Tüm yatırımları al"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    SELECT * FROM investments ORDER BY player_name ASC
                ''')
                
                investments = []
                for row in cursor.fetchall():
                    investment = dict(row)
                    
                    # Calculate profits
                    current_price = investment.get('current_price', 0)
                    avg_buy_price = investment.get('avg_buy_price', 0)
                    quantity = investment.get('quantity', 0)
                    
                    # Profit per card after 5% tax
                    if current_price > 0 and avg_buy_price > 0:
                        price_after_tax = int(current_price * 0.95)
                        profit_per_card = price_after_tax - avg_buy_price
                        total_pat = profit_per_card * quantity
                        total_invested = avg_buy_price * quantity
                        
                        # Total after sale (eline geçecek para)
                        total_after_sale = price_after_tax * quantity
                        
                        # Percent profit
                        if total_invested > 0:
                            percent_profit = (total_pat / total_invested) * 100
                        else:
                            percent_profit = 0.0
                    else:
                        profit_per_card = 0
                        total_pat = 0
                        total_invested = avg_buy_price * quantity
                        total_after_sale = 0
                        percent_profit = 0.0
                    
                    investment['profit_per_card'] = profit_per_card
                    investment['total_pat'] = total_pat
                    investment['total_invested'] = total_invested
                    investment['total_after_sale'] = total_after_sale
                    investment['percent_profit'] = percent_profit
                    
                    investments.append(investment)
                
                return investments
                
        except Exception as e:
            self.logger.error(f"Error getting investments: {e}")
            return []
    
    def update_investment_price(self, url: str, current_price: int) -> bool:
        """Yatırım fiyatını güncelle"""
        try:
            timestamp = int(time.time())
            
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    UPDATE investments 
                    SET current_price = ?, last_updated = ?
                    WHERE futbin_url = ?
                ''', (current_price, timestamp, url))
                conn.commit()
                
                if cursor.rowcount > 0:
                    self.logger.debug(f"Investment price updated: {url} -> {current_price:,}")
                    return True
                else:
                    self.logger.warning(f"Investment not found for update: {url}")
                    return False
                
        except Exception as e:
            self.logger.error(f"Error updating investment price: {e}")
            return False
    
    def update_investment(self, url: str, quantity: int, avg_buy_price: int) -> bool:
        """Yatırımı güncelle"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('''
                    UPDATE investments 
                    SET quantity = ?, avg_buy_price = ?
                    WHERE futbin_url = ?
                ''', (quantity, avg_buy_price, url))
                conn.commit()
                
                if cursor.rowcount > 0:
                    self.logger.info(f"Investment updated: {url} -> qty={quantity}, price={avg_buy_price}")
                    return True
                else:
                    self.logger.warning(f"Investment not found for update: {url}")
                    return False
                
        except Exception as e:
            self.logger.error(f"Error updating investment: {e}")
            return False
    
    def delete_investment(self, url: str) -> bool:
        """Yatırımı sil"""
        try:
            with self.get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute('DELETE FROM investments WHERE futbin_url = ?', (url,))
                conn.commit()
                
                if cursor.rowcount > 0:
                    self.logger.info(f"Investment deleted: {url}")
                    return True
                else:
                    self.logger.warning(f"Investment not found for deletion: {url}")
                    return False
                
        except Exception as e:
            self.logger.error(f"Error deleting investment: {e}")
            return False
    
    def get_investment_totals(self) -> Dict[str, Any]:
        """Yatırım toplamlarını hesapla"""
        try:
            investments = self.get_all_investments()
            
            total_invested = sum(inv['total_invested'] for inv in investments)
            total_pat = sum(inv['total_pat'] for inv in investments)
            total_after_sale = sum(inv['total_after_sale'] for inv in investments)
            
            if total_invested > 0:
                overall_percent = (total_pat / total_invested) * 100
            else:
                overall_percent = 0.0
            
            return {
                'total_invested': total_invested,
                'total_pat': total_pat,
                'total_after_sale': total_after_sale,
                'overall_percent': overall_percent,
                'count': len(investments)
            }
            
        except Exception as e:
            self.logger.error(f"Error calculating investment totals: {e}")
            return {
                'total_invested': 0,
                'total_pat': 0,
                'total_after_sale': 0,
                'overall_percent': 0.0,
                'count': 0
            }
    
    def close(self):
        """Database bağlantısını kapat"""
        # SQLite connections are closed automatically
        self.logger.info("Database manager closed")