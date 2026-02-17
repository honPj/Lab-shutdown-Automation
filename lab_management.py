import subprocess
import logging
import json
import time
import sys
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Tuple, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from enum import Enum

__version__ = "1.0.0"
CONFIG_FILE = "lab_config.json"
MAX_WORKERS = 10


class ShutdownMethod(Enum):
    VEYON = "veyon"
    WMI = "wmi"


@dataclass
class ShutdownResult:
    ip_address: str
    success: bool
    method: str
    error_message: Optional[str] = None


class LogManager:
    
    @staticmethod
    def setup_logging(log_dir: Path = Path("logs")) -> None:
        log_dir.mkdir(exist_ok=True)
        log_file = log_dir / f"shutdown_{datetime.now():%Y%m%d}.log"
        
        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s | %(levelname)-8s | %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S',
            handlers=[
                logging.FileHandler(log_file, encoding='utf-8'),
                logging.StreamHandler(sys.stdout)
            ]
        )


class ConfigManager:
    
    DEFAULT_CONFIG = {
    "veyon_cli_path": "C:\\Program Files\\Veyon\\veyon-cli.exe",
    "shutdown_method": "veyon",
    "warning_message": "This computer will shutdown in {time} seconds. Please save your work!",
    "warning_intervals": [300, 180, 60, 30],
    "final_shutdown_delay": 30,
    "max_concurrent_operations": 10,
    "operation_timeout": 30,
    "labs": {
        "Lab1": ["192.168.1.101", "192.168.1.102", "192.168.1.103", "192.168.1.104", "192.168.1.105"],
        "Lab2": ["192.168.1.201", "192.168.1.202", "192.168.1.203", "192.168.1.204", "192.168.1.205"],
        "Lab3": ["192.168.1.301", "192.168.1.302", "192.168.1.303"],
        "Lab4": ["192.168.1.401", "192.168.1.402", "192.168.1.403"],
        "Lab5": ["192.168.1.501", "192.168.1.502", "192.168.1.503"]
    }
}
    
    @classmethod
    def load(cls, config_file: str) -> Dict:
        config_path = Path(config_file)
        
        if not config_path.exists():
            logging.warning(f"Config file not found. Creating default: {config_file}")
            cls._create_default(config_path)
        
        try:
            with open(config_path, 'r', encoding='utf-8') as f:
                config = json.load(f)
            logging.info(f"Configuration loaded from {config_file}")
            return config
        except json.JSONDecodeError as e:
            logging.error(f"Invalid JSON in config file: {e}")
            raise
        except Exception as e:
            logging.error(f"Failed to load configuration: {e}")
            raise
    
    @classmethod
    def _create_default(cls, config_path: Path) -> None:
        with open(config_path, 'w', encoding='utf-8') as f:
            json.dump(cls.DEFAULT_CONFIG, f, indent=4)
        logging.info(f"Default configuration created: {config_path}")


class ShutdownExecutor:
    
    def __init__(self, config: Dict, dry_run: bool = False):
        self.config = config
        self.dry_run = dry_run
        self.veyon_cli = Path(config.get("veyon_cli_path", ""))
        self.timeout = config.get("operation_timeout", 30)
        self._validate_config()
    
    def _validate_config(self) -> None:
        method = self.config.get("shutdown_method", "veyon")
        if method == "veyon" and not self.veyon_cli.exists():
            logging.warning(f"Veyon CLI not found at: {self.veyon_cli}")
    
    def send_message(self, ip_address: str, message: str) -> bool:
        if self.dry_run:
            logging.info(f"[DRY RUN] Message to {ip_address}: {message}")
            return True
        
        try:
            result = subprocess.run(
                [str(self.veyon_cli), "textmessage", message, ip_address],
                capture_output=True,
                text=True,
                timeout=self.timeout,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
            )
            
            if result.returncode == 0:
                logging.info(f"Message sent to {ip_address}")
                return True
            else:
                logging.warning(f"Message failed for {ip_address}: {result.stderr.strip()}")
                return False
                
        except subprocess.TimeoutExpired:
            logging.error(f"Timeout sending message to {ip_address}")
            return False
        except Exception as e:
            logging.error(f"Error sending message to {ip_address}: {e}")
            return False
    
    def shutdown_veyon(self, ip_address: str) -> ShutdownResult:
        if self.dry_run:
            logging.info(f"[DRY RUN] Shutdown {ip_address} via Veyon")
            return ShutdownResult(ip_address, True, "veyon")
        
        try:
            result = subprocess.run(
                [str(self.veyon_cli), "power", "off", ip_address],
                capture_output=True,
                text=True,
                timeout=self.timeout,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
            )
            
            success = result.returncode == 0
            error_msg = None if success else result.stderr.strip()
            
            return ShutdownResult(ip_address, success, "veyon", error_msg)
            
        except subprocess.TimeoutExpired:
            return ShutdownResult(ip_address, False, "veyon", "Operation timeout")
        except Exception as e:
            return ShutdownResult(ip_address, False, "veyon", str(e))
    
    def shutdown_wmi(self, ip_address: str) -> ShutdownResult:
        if self.dry_run:
            logging.info(f"[DRY RUN] Shutdown {ip_address} via WMI")
            return ShutdownResult(ip_address, True, "wmi")
        
        try:
            delay = self.config.get("final_shutdown_delay", 30)
            result = subprocess.run(
                [
                    "shutdown", "/s", "/m", f"\\\\{ip_address}",
                    "/t", str(delay), "/c", "Scheduled lab shutdown", "/f"
                ],
                capture_output=True,
                text=True,
                timeout=self.timeout,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
            )
            
            success = result.returncode == 0
            error_msg = None if success else result.stderr.strip()
            
            return ShutdownResult(ip_address, success, "wmi", error_msg)
            
        except subprocess.TimeoutExpired:
            return ShutdownResult(ip_address, False, "wmi", "Operation timeout")
        except Exception as e:
            return ShutdownResult(ip_address, False, "wmi", str(e))
    
    def shutdown(self, ip_address: str) -> ShutdownResult:
        method = self.config.get("shutdown_method", "veyon")
        
        if method == "veyon":
            return self.shutdown_veyon(ip_address)
        elif method == "wmi":
            return self.shutdown_wmi(ip_address)
        else:
            return ShutdownResult(ip_address, False, method, f"Unknown method: {method}")


class LabShutdownManager:
    
    def __init__(self, config_file: str, dry_run: bool = False):
        self.dry_run = dry_run
        self.config = ConfigManager.load(config_file)
        self.executor = ShutdownExecutor(self.config, dry_run)
        self.max_workers = min(self.config.get("max_concurrent_operations", 10), MAX_WORKERS)

        logging.info(f"Loaded labs: {list(self.config['labs'].keys())}")
        for lab, ips in self.config['labs'].items():
            logging.info(f"  {lab}: {len(ips)} computers - IPs: {ips}")
        
        if dry_run:
            logging.info("=" * 70)
            logging.info("DRY RUN MODE")
            logging.info("=" * 70)
    
    def _get_all_computers(self) -> List[str]:
        computers = []
        for lab_name, ips in self.config["labs"].items():
            computers.extend(ips)
        return computers
    
    def send_warnings(self, time_remaining: int) -> None:
        computers = self._get_all_computers()
        message = self.config.get("warning_message", "").format(time=time_remaining)
        
        logging.info(f"Sending {time_remaining}s warnings to {len(computers)} computers...")
        
        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            futures = {
                executor.submit(self.executor.send_message, ip, message): ip 
                for ip in computers
            }
            
            for future in as_completed(futures):
                ip = futures[future]
                try:
                    future.result()
                except Exception as e:
                    logging.error(f"Warning failed for {ip}: {e}")
    
    def execute_shutdowns(self) -> Tuple[int, int]:
        results = {"success": 0, "failed": 0}
        total = 0
        
        for lab_name, computers in self.config["labs"].items():
            logging.info(f"Processing {lab_name}: {len(computers)} computers")
            
            with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
                futures = {
                    executor.submit(self.executor.shutdown, ip): ip 
                    for ip in computers
                }
                
                for future in as_completed(futures):
                    total += 1
                    try:
                        result = future.result()
                        if result.success:
                            results["success"] += 1
                            logging.info(f"✓ {result.ip_address} shutdown initiated")
                        else:
                            results["failed"] += 1
                            logging.error(f"✗ {result.ip_address} failed: {result.error_message}")
                    except Exception as e:
                        results["failed"] += 1
                        logging.error(f"✗ Unexpected error: {e}")
        
        return results["success"], results["failed"]
    
    def run(self) -> None:
        start_time = datetime.now()
        logging.info("=" * 70)
        logging.info(f"Lab Shutdown System v{__version__}")
        logging.info(f"Started at: {start_time:%Y-%m-%d %H:%M:%S}")
        logging.info("=" * 70)
        
        warning_intervals = self.config.get("warning_intervals", [300, 180, 60, 30])
        total_computers = len(self._get_all_computers())
        
        logging.info(f"Total computers: {total_computers}")
        logging.info(f"Warning sequence: {warning_intervals}")
        
        for i, interval in enumerate(warning_intervals):
            self.send_warnings(interval)
            
            if i < len(warning_intervals) - 1:
                wait_time = interval - warning_intervals[i + 1]
                logging.info(f"Waiting {wait_time}s until next warning...")
                if not self.dry_run:
                    time.sleep(wait_time)
        
        logging.info(f"Final warning sent. Waiting {warning_intervals[-1]}s before shutdown...")
        if not self.dry_run:
            time.sleep(warning_intervals[-1])
        
        logging.info("\n" + "=" * 70)
        logging.info("Initiating shutdown sequence")
        logging.info("=" * 70)
        
        success, failed = self.execute_shutdowns()
        
        end_time = datetime.now()
        duration = (end_time - start_time).total_seconds()
        
        logging.info("\n" + "=" * 70)
        logging.info("SHUTDOWN SUMMARY")
        logging.info("=" * 70)
        logging.info(f"Total computers:    {total_computers}")
        logging.info(f"Successful:         {success}")
        logging.info(f"Failed:             {failed}")
        logging.info(f"Success rate:       {(success/total_computers*100):.1f}%")
        logging.info(f"Duration:           {duration:.1f}s")
        logging.info(f"Completed at:       {end_time:%Y-%m-%d %H:%M:%S}")
        logging.info("=" * 70)


def main():
    LogManager.setup_logging()
    
    dry_run = "--dry-run" in sys.argv or "-d" in sys.argv
    
    try:
        manager = LabShutdownManager(CONFIG_FILE, dry_run=dry_run)
        manager.run()
    except KeyboardInterrupt:
        logging.warning("\nOperation cancelled by user")
        sys.exit(1)
    except Exception as e:
        logging.critical(f"Fatal error: {e}", exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    main()