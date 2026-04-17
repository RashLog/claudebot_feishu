import json
import subprocess

CLAUDE_TIMEOUT = 120


def call_claude(message: str, session_id: str | None = None, timeout: int = CLAUDE_TIMEOUT) -> tuple[str, str | None]:
    """
    调用 claude CLI 执行对话，使用 --output-format json 获取 session_id。

    Returns:
        (response_text, new_session_id)
    """
    if session_id:
        cmd = ["claude", "--resume", session_id, "--print", "--output-format", "json", message]
    else:
        # 全新会话，会话默认保留
        cmd = ["claude", "--print", "--output-format", "json", message]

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

    # 优先从 stdout JSON 中提取
    if result.stdout:
        try:
            data = json.loads(result.stdout)
            output_text = data.get("result", "").strip()
            new_session_id = data.get("session_id")
        except json.JSONDecodeError:
            # fallback: 非 JSON 格式直接返回文本
            output_text = result.stdout.strip()

    # fallback: stderr 作为错误信息
    if not output_text and result.stderr:
        output_text = result.stderr.strip()

    output_text = output_text.strip()

    if result.returncode != 0 and not output_text:
        raise RuntimeError(f"Claude 执行失败（退出码 {result.returncode}）")

    return output_text, new_session_id
