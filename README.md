# Claude Bot for Feishu (Lark)

A Feishu/Lark chatbot powered by Claude Code, using WebSocket long connections to receive messages and Claude CLI for intelligent responses.

## Architecture

```
User → Feishu → WebSocket → BotEventHandler → ClaudeProcess → Claude CLI
                                                                      ↓
User ← Feishu ← HTTP API ← LarkWSClient.send_text() ← Response ←────┘
```

## Features

- **WebSocket Long Connection**: Uses `lark-oapi` SDK to maintain persistent connection with Feishu servers
- **Streaming Event Processing**: Handles Claude Code's stream-json output format for real-time responses
- **Per-User Session Management**: Each user maintains an independent Claude CLI process
- **Message Idempotency**: Deduplicates messages within 20 seconds using `message_id`
- **Async Event Handling**: Ensures HTTP 200 response within 3 seconds to prevent Feishu retries
- **Commands**:
  - `/clear` - Restart Claude process to clear conversation context
  - `/session` - View current session ID

## Requirements

- Python 3.12+
- [Claude Code CLI](https://docs.anthropic.com/claude-code) installed and available in PATH
- Feishu/Lark Open Platform application

## Installation

```bash
# Clone the repository
git clone <repository-url>
cd claudebot_feishu

# Create virtual environment
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt
```

## Configuration

Create a `.env` file in the project root:

```bash
# Feishu Open Platform credentials
LARK_APP_ID=your_app_id
LARK_APP_SECRET=your_app_secret

# Optional settings
CLAUDE_TIMEOUT=120   # Claude CLI timeout in seconds (default: 120)
PORT=8080            # HTTP health check port (default: 8080)
```

### Feishu Open Platform Setup

1. Create an application at [Feishu Open Platform](https://open.feishu.cn/)
2. Enable **Bot** capability
3. Configure **Event Subscription**:
   - Subscribe to `im.message.receive_v1` event
   - Enable **Use long connection to receive events**
4. Get `App ID` and `App Secret` from Credentials

## Usage

```bash
# Start the gateway (foreground)
source .venv/bin/activate
python -m gateway

# Start the gateway (background)
nohup python -m gateway > gateway.log 2>&1 &
```

### Health Check Endpoints

- `GET /health` - Returns `OK` if service is running
- `GET /status` - Returns `{"status":"connected|disconnected"}`

## Project Structure

```
claudebot_feishu/
├── gateway/
│   ├── __init__.py
│   ├── __main__.py      # Entry point
│   ├── main.py          # Startup: config, WebSocket client, HTTP server
│   ├── client.py        # LarkWSClient + BotEventHandler
│   ├── claude_process.py # ClaudeProcess (subprocess management)
│   ├── config.py        # Environment configuration
│   └── session.py       # Session ID persistence
├── .env                 # Credentials (not in git)
├── .env.example         # Configuration template
├── requirements.txt
└── README.md
```

## Dependencies

- `lark-oapi>=1.3.0` - Feishu SDK
- `python-dotenv>=1.0.0` - Environment variable management

## License

MIT
