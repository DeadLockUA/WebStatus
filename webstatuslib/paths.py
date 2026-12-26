"""Every location WebStatus uses, derived from one home folder."""
from pathlib import Path


class Paths:
    def __init__(self, home: Path):
        self.claude = Path(home) / ".claude"
        self.data = self.claude / "web-status"
        self.db = self.data / "status.db"
        self.log = self.data / "webstatus.log"
        self.server = self.data / "server.pid"
        self.app = self.data / "app"
        self.sessions = self.claude / "sessions"
        self.settings = self.claude / "settings.json"
        self.claude_md = self.claude / "CLAUDE.md"
