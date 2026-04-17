import logging
import signal
import sys
import threading
import time
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("gateway.main")

# 加载 .env
try:
    from dotenv import load_dotenv

    env_path = Path(__file__).parent.parent / ".env"
    load_dotenv(env_path)
except ImportError:
    pass


class StatusHandler(BaseHTTPRequestHandler):
    """HTTP 健康检查处理器。"""

    def do_GET(self):
        if self.path == "/health":
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"OK")
        elif self.path == "/status":
            from .client import _ws_client_ref

            connected = _ws_client_ref is not None
            status = "connected" if connected else "disconnected"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(f'{{"status":"{status}"}}'.encode())
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        pass  # 静默 HTTP 请求日志


def run_http_server(port: int) -> HTTPServer:
    server = HTTPServer(("0.0.0.0", port), StatusHandler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    logger.info(f"HTTP 健康检查: http://0.0.0.0:{port}/health  GET /status 查看连接状态")
    return server


def main() -> None:
    from .client import LarkWSClient
    from . import config

    cfg = config.load_config()
    port = cfg.get("port", 8080)
    logger.info(f"App ID: {cfg['app_id']}, Timeout: {cfg['claude_timeout']}s, Port: {port}")

    ws_client = LarkWSClient(cfg["app_id"], cfg["app_secret"])

    def signal_handler(signum, frame):
        logger.info("收到退出信号，正在关闭...")
        sys.exit(0)

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    run_http_server(port)
    ws_client.start()

    while True:
        time.sleep(3600)


if __name__ == "__main__":
    main()
