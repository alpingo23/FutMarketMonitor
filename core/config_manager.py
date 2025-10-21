# core/config_manager.py
"""Configuration management"""

import json
from pathlib import Path
from typing import Any, Dict

class ConfigManager:
    """Application configuration manager"""
    
    def __init__(self, config_file: str = "config.json"):
        self.config_file = Path(config_file)
        self.config = self.load_default_config()
        self.load_config()
    
    def load_default_config(self) -> Dict[str, Any]:
        """Load default configuration"""
        return {
            "batch_size": 10,
            "max_workers": 5,
            "cache_ttl": 30,
            "cycle_delay": 5,
            "results_per_tick": 50,
            "delays": [0.3, 0.9],
            "blacklist_threshold": 1000000,
            "refresh_interval": 3,
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "links_file": "hero_market_links.txt",
            "alerts_enabled": True,
            "alert_cooldown": 600,  # 10 minutes
            "database_path": "fut_market.db",
            "log_level": "INFO",
            "window_geometry": None,
            "table_columns": None
        }
    
    def load_config(self):
        """Load configuration from file"""
        if self.config_file.exists():
            try:
                with open(self.config_file, 'r', encoding='utf-8') as f:
                    file_config = json.load(f)
                self.config.update(file_config)
            except Exception as e:
                print(f"Error loading config: {e}")
    
    def save_config(self):
        """Save configuration to file"""
        try:
            with open(self.config_file, 'w', encoding='utf-8') as f:
                json.dump(self.config, f, indent=2, ensure_ascii=False)
        except Exception as e:
            print(f"Error saving config: {e}")

    def get(self, key: str, default: Any = None) -> Any:
        """Get a configuration value"""
        return self.config.get(key, default)

    def set(self, key: str, value: Any) -> None:
        """Set a configuration value and save"""
        self.config[key] = value
        self.save_config()
