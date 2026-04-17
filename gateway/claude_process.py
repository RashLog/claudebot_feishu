import json
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable


CLAUDE_TIMEOUT = 120


@dataclass
class ClaudeEvent:
    """Claude Code 流式输出事件。"""
    type: str  # "assistant" | "result" | "error"
    content: str = ""
    session_id: str | None = None


@dataclass
class ClaudeProcess:
    """管理 Claude Code 子进程的交互。"""
    cli_path: str = "claude"
    work_dir: str = "."
    system_prompt: str = "重要：除非用户明确要求将代码写入文件，否则请将代码直接返回在对话中。"
    _proc: subprocess.Popen | None = field(default=None, repr=False)
    _stdout_reader: threading.Thread | None = field(default=None, repr=False)
    _event_callback: Callable[[ClaudeEvent], None] | None = field(default=None, repr=False)
    _pending_events: list[ClaudeEvent] = field(default_factory=list)
    _pending_lock: threading.Lock = field(default_factory=list)
    _stop_event: threading.Event = field(default_factory=threading.Event)

    def __post_init__(self):
        self._pending_lock = threading.Lock()
        self._stop_event = threading.Event()

    def _build_args(self) -> list[str]:
        """构建 claude CLI 参数。"""
        return [
            self.cli_path,
            "--input-format", "stream-json",
            "--output-format", "stream-json",
            "--dangerously-skip-permissions",
            "--verbose",
            "--append-system-prompt", self.system_prompt,
        ]

    def start(self) -> None:
        """启动 Claude Code 子进程。"""
        if self._proc and self._proc.poll() is None:
            return

        self._proc = subprocess.Popen(
            self._build_args(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=self.work_dir,
            text=False,
            bufsize=1,
        )
        self._stop_event.clear()
        self._stdout_reader = threading.Thread(target=self._read_stdout, daemon=True)
        self._stdout_reader.start()

    def _read_stdout(self) -> None:
        """后台线程：持续读取 stdout 并解析事件。"""
        if not self._proc or not self._proc.stdout:
            return

        try:
            for line in self._proc.stdout:
                if self._stop_event.is_set():
                    break

                line = line.decode("utf-8").strip()
                if not line:
                    continue

                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue

                ev_type = data.get("type", "")
                ev = ClaudeEvent(type=ev_type)

                if ev_type == "assistant":
                    msg = data.get("message", {})
                    if isinstance(msg, dict):
                        content = msg.get("content", "")
                        if isinstance(content, list):
                            content = "".join(
                                c.get("text", "") for c in content if isinstance(c, dict)
                            )
                        ev.content = content
                elif ev_type == "result":
                    ev.content = data.get("result", "")
                    ev.session_id = data.get("session_id")
                elif ev_type == "error":
                    ev.content = data.get("error", "")

                if self._event_callback:
                    self._event_callback(ev)
                else:
                    with self._pending_lock:
                        self._pending_events.append(ev)
        except Exception:
            pass

    def send(self, message: str) -> str:
        """
        发送消息给 Claude Code，返回完整响应文本。
        如果当前进程未启动，会自动启动。
        """
        if not self._proc or self._proc.poll() is not None:
            self.start()
            time.sleep(0.5)  # 等待进程初始化

        # 清空旧事件
        with self._pending_lock:
            self._pending_events.clear()

        # 构造输入
        input_data = {
            "type": "user",
            "message": {"role": "user", "content": message},
        }
        data = json.dumps(input_data).encode("utf-8") + b"\n"

        self._proc.stdin.write(data)
        self._proc.stdin.flush()

        # 收集结果事件
        result_text = ""
        result_session_id = None

        while True:
            ev = self._wait_event(timeout=CLAUDE_TIMEOUT)
            if ev is None:
                raise TimeoutError(f"Claude 响应超时（{CLAUDE_TIMEOUT}s）")

            if ev.type == "error":
                raise RuntimeError(f"Claude 错误: {ev.content}")

            if ev.type == "result":
                result_text = ev.content
                result_session_id = ev.session_id
                break

            # assistant 事件直接累积到结果（流式输出）
            result_text += ev.content.lstrip()

        return result_text, result_session_id

    def _wait_event(self, timeout: float = 30) -> ClaudeEvent | None:
        """等待下一个事件，带超时。"""
        start = time.time()
        while time.time() - start < timeout:
            with self._pending_lock:
                if self._pending_events:
                    return self._pending_events.pop(0)
            time.sleep(0.05)
        return None

    def restart(self) -> None:
        """重启 Claude Code 子进程。"""
        self.close()
        time.sleep(0.3)
        self.start()

    def close(self) -> None:
        """关闭 Claude Code 子进程。"""
        self._stop_event.set()

        if self._proc:
            try:
                self._proc.stdin.close()
                self._proc.stdout.close()
                self._proc.stderr.close()
            except Exception:
                pass

            try:
                self._proc.terminate()
                self._proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._proc.kill()
            except Exception:
                pass

            self._proc = None

        if self._stdout_reader and self._stdout_reader.is_alive():
            self._stdout_reader.join(timeout=2)

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *args):
        self.close()


def call_claude_once(
    message: str,
    session_id: str | None = None,
    timeout: int = CLAUDE_TIMEOUT,
) -> tuple[str, str | None]:
    """
    一次性调用 Claude CLI（不维护进程状态）。
    兼容原有 claude.call_claude 接口。
    """
    cmd = ["claude", "--print", "--output-format", "json"]
    if session_id:
        cmd[1:1] = ["--resume", session_id]
    cmd.append(message)

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise TimeoutError(f"claude CLI 超时（{timeout}s）")

    output_text = ""
    new_session_id: str | None = None

    if result.stdout:
        try:
            data = json.loads(result.stdout)
            output_text = data.get("result", "").strip()
            new_session_id = data.get("session_id")
        except json.JSONDecodeError:
            output_text = result.stdout.strip()

    if not output_text and result.stderr:
        output_text = result.stderr.strip()

    if result.returncode != 0 and not output_text:
        raise RuntimeError(f"Claude 执行失败（退出码 {result.returncode}）")

    return output_text, new_session_id
