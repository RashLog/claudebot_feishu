import json
import logging
import threading
import time
from threading import Lock

from lark_oapi import Client
from lark_oapi.api.im.v1 import CreateMessageRequest
from lark_oapi.api.im.v1.model import CreateMessageRequestBody
from lark_oapi.api.im.v1.model import P2ImMessageReceiveV1
from lark_oapi.event.dispatcher_handler import EventDispatcherHandler

from . import config, session
from .claude_process import ClaudeProcess

logger = logging.getLogger("gateway.client")

# 已处理 message_id 集合（防止飞书重试投递导致重复响应）
_processed_msg_ids: dict[str, float] = {}
_id_lock = Lock()

# 正在处理的用户 ID 集合（防止同一用户并发处理）
_processing_users: set[str] = set()
_processing_lock = Lock()

# 全局引用，供 HTTP health check 使用
_ws_client_ref: "LarkWSClient | None" = None

# 全局 Claude 进程实例（按用户隔离）
_claude_processes: dict[str, ClaudeProcess] = {}
_process_lock = threading.Lock()


def _extract_text_content(message_content: str) -> str:
    """从飞书消息 content 字段中提取纯文本。"""
    try:
        content_obj = json.loads(message_content)
        if isinstance(content_obj, dict):
            return content_obj.get("text", "")
        return str(content_obj)
    except json.JSONDecodeError:
        return message_content


class BotEventHandler:
    """飞书事件回调处理器。"""

    def __init__(self, ws_client: "LarkWSClient"):
        self._ws_client = ws_client

    def on_im_message_receive(self, data: P2ImMessageReceiveV1) -> None:
        """处理 im.message.receive_v1 事件（接收用户消息）。"""
        sender = data.event.sender
        message = data.event.message
        sender_type = sender.sender_type or ""

        # 忽略机器人自己发的消息
        if sender_type == "bot":
            return

        # 获取发送者 ID
        user_id = sender.sender_id.open_id if sender.sender_id else None
        text = _extract_text_content(message.content or "").strip()

        if not text or not user_id:
            logger.warning(f"跳过无效消息: user_id={user_id}, text={text}")
            return

        # 幂等：同一 message_id 20s 内不重复处理
        msg_id = message.message_id or ""
        if msg_id:
            with _id_lock:
                now = time.time()
                if msg_id in _processed_msg_ids and now - _processed_msg_ids[msg_id] < 20:
                    logger.info(f"跳过重复消息: {msg_id}")
                    return
                _processed_msg_ids[msg_id] = now
                # 清理过期条目
                expired = [k for k, v in _processed_msg_ids.items() if now - v > 60]
                for k in expired:
                    del _processed_msg_ids[k]

        logger.info(f"收到消息 from {user_id}: {text[:80]}")

        # 异步处理业务逻辑，确保事件处理器快速返回
        threading.Thread(
            target=self._handle_message,
            args=(user_id, text),
            daemon=True,
        ).start()

    def _handle_message(self, user_id: str, text: str) -> None:
        """异步处理消息，避免响应超时。"""
        try:
            # /clear 命令重启 Claude 进程清除上下文
            if text == "/clear":
                session.clear_session(user_id)
                with _process_lock:
                    if user_id in _claude_processes:
                        _claude_processes[user_id].close()
                        del _claude_processes[user_id]
                    proc = ClaudeProcess()
                    proc.start()
                    _claude_processes[user_id] = proc
                self._ws_client.send_text(user_id, "上下文已清除，开启新的对话。")
                return

            if text == "/session":
                current = session.get_session(user_id)
                if current:
                    self._ws_client.send_text(user_id, f"当前会话 ID：{current}")
                else:
                    self._ws_client.send_text(user_id, "当前无会话记录。")
                return

            # 调用 claude（锁防止同一用户并发处理）
            with _processing_lock:
                if user_id in _processing_users:
                    logger.info(f"跳过正在处理中的用户消息: {user_id}")
                    return
                _processing_users.add(user_id)
                try:
                    # 获取或创建进程
                    with _process_lock:
                        if user_id not in _claude_processes:
                            proc = ClaudeProcess()
                            proc.start()
                            _claude_processes[user_id] = proc
                        proc = _claude_processes[user_id]

                    try:
                        response, new_session_id = proc.send(text)
                    except TimeoutError:
                        response = "请求超时，请重试。"
                    except RuntimeError as e:
                        response = f"Claude 执行出错: {e}"
                        logger.error(str(e))
                    except Exception as e:
                        response = f"未知错误: {e}"
                        logger.exception("claude 调用异常")

                    # 更新会话
                    if new_session_id:
                        session.save_session(user_id, new_session_id)

                    self._ws_client.send_text(user_id, response or "(无输出)")

                    logger.info(f"处理完成: 回复长度={len(response)}")
                finally:
                    _processing_users.discard(user_id)

        except Exception:
            logger.exception("处理消息异常")


class LarkWSClient:
    """飞书 WebSocket 客户端封装。"""

    def __init__(self, app_id: str, app_secret: str):
        self._app_id = app_id
        self._app_secret = app_secret
        self._ws_client = None
        self._http_client: Client | None = None
        self._handler = BotEventHandler(self)

    def start(self) -> None:
        """启动 WebSocket 长连接。"""
        global _ws_client_ref
        _ws_client_ref = self

        self._http_client = (
            Client.builder()
            .app_id(self._app_id)
            .app_secret(self._app_secret)
            .build()
        )

        dispatcher = (
            EventDispatcherHandler.builder("", "")
            .register_p2_im_message_receive_v1(
                self._handler.on_im_message_receive
            )
            .build()
        )

        from lark_oapi.ws import Client as WSClient

        self._ws_client = WSClient(
            self._app_id,
            self._app_secret,
            event_handler=dispatcher,
        )
        self._ws_client.start()
        logger.info("飞书 WebSocket Client 已启动")

    def send_text(self, user_open_id: str, text: str) -> None:
        """向指定用户发送文本消息（通过 HTTP API）。"""
        if not self._http_client:
            raise RuntimeError("HTTP client not initialized")
        try:
            body = CreateMessageRequestBody.builder().receive_id(
                user_open_id
            ).content(json.dumps({"text": text.lstrip()})).msg_type("text").build()
            request = CreateMessageRequest.builder().receive_id_type(
                "open_id"
            ).request_body(body).build()
            resp = self._http_client.im.v1.message.create(request)
            if resp.code != 0:
                logger.error(f"发送消息失败: code={resp.code}, msg={resp.msg}")
            else:
                logger.info(f"已发送消息给 {user_open_id}: {text[:50]}")
        except Exception:
            logger.exception(f"发送消息失败 to {user_open_id}")

if __name__ == "__main__":
    cfg = config.load_config()
    client = LarkWSClient(cfg["app_id"], cfg["app_secret"])
    client.start()
    client.send_text("ou_415e25d146b80fce61b9642feebbe0b5", "Hello from LarkWSClient!")
