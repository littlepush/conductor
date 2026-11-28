#!/usr/bin/env python3
"""Serve the finalized iPad Settings board data for visual checks."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse

HOST = "127.0.0.1"
PORT = 41731


def _options(prefix: str, count: int, kind: str) -> list[dict[str, Any]]:
    if kind == "agent":
        return [
            {"id": f"{prefix}-agent-{index}", "name": f"Agent {index}", "kind": "primary"}
            for index in range(count)
        ]
    if kind == "model":
        return [
            {"id": f"{prefix}-model-{index}", "name": f"Model {index}"} for index in range(count)
        ]
    return [
        {
            "id": f"{prefix}-skill-{index}",
            "name": f"Skill {index}",
            "description": "Visual check data",
            "source": "fixture",
        }
        for index in range(count)
    ]


def _provider(name: str, models: int, agents: int, skills: int) -> dict[str, Any]:
    return {
        "provider": name,
        "ok": True,
        "models": _options(name, models, "model"),
        "agents": _options(name, agents, "agent"),
        "skills": _options(name, skills, "skill"),
        "thought_levels": [],
    }


def _template(name: str, step_count: int) -> dict[str, Any]:
    steps = {f"step-{index}": {"provider": "opencode"} for index in range(step_count)}
    return {
        "name": name,
        "body": {"name": name, "entry": "step-0", "steps": steps},
        "created_at": "2026-11-01T10:00:00.000Z",
        "updated_at": "2026-11-01T10:00:00.000Z",
        "warnings": [],
        "canvas": None,
    }


def payload_for(path: str, now: datetime) -> dict[str, Any]:
    """Return the documented response matching one finalized board state."""
    route = urlparse(path).path
    two_minutes_ago = (now - timedelta(minutes=2)).isoformat().replace("+00:00", "Z")
    three_minutes_ago = (now - timedelta(minutes=3)).isoformat().replace("+00:00", "Z")
    if route == "/api/health":
        return {"status": "ok", "version": "0.9.0", "protocol": 1, "baton_version": "baton"}
    if route == "/api/custom-skins":
        colors = {
            "bg-base": "#f8fafb",
            "bg-panel": "#f3f6f7",
            "bg-elevated": "#ffffff",
            "bg-inset": "#eef3f3",
            "border-subtle": "#d9e2e2",
            "border-strong": "#9aabab",
            "text-primary": "#243236",
            "text-secondary": "#5f7076",
            "text-dim": "#839196",
            "accent": "#087f7a",
            "accent-soft": "#dcefed",
            "ok": "#147d66",
            "warn": "#9b5d18",
            "err": "#bd3f45",
            "err-soft": "#f7e5e7",
            "info": "#2d6e9f",
        }
        return {
            "items": [
                {
                    "id": "studio-contrast",
                    "name": "Studio contrast",
                    "base_skin": "silver",
                    "colors": colors,
                    "created_at": "2026-11-01T10:00:00.000Z",
                    "updated_at": "2026-11-01T10:00:00.000Z",
                }
            ],
            "total": 1,
        }
    if route == "/api/templates":
        items = [
            _template("dev-pipeline", 3),
            _template("review-only", 2),
            _template("migration-check", 4),
        ]
        return {"items": items, "total": len(items)}
    if route == "/api/providers/metadata":
        return {
            "providers": [
                _provider("opencode", 8, 4, 7),
                _provider("claude", 3, 2, 4),
                _provider("kimi", 2, 2, 3),
                {"provider": "zcode", "ok": False},
            ],
            "generated_at": two_minutes_ago,
            "collecting": [],
        }
    if route == "/api/providers":
        return {
            "items": [
                {"provider": "opencode", "ok": True, "collected_at": two_minutes_ago},
                {"provider": "claude", "ok": True, "collected_at": two_minutes_ago},
                {"provider": "kimi", "ok": True, "collected_at": three_minutes_ago},
                {"provider": "zcode", "ok": False, "collected_at": three_minutes_ago},
            ]
        }
    if route == "/api/sync":
        return {"running": False, "current_run_id": None, "last_run": None, "history": []}
    if route == "/api/agents-md":
        return {"global": {"content": "", "updated_at": None}, "providers": {}}
    if route == "/api/mcp-servers":
        return {"items": [], "total": 0}
    if route == "/api/skills":
        return {"items": [], "total": 0}
    if route == "/api/stats":
        daily = [18, 30, 24, 60, 36, 51, 35]
        return {
            "turns": {"count": 86},
            "jobs": {"count": 86},
            "tokens": {
                "input": 200_000,
                "output": 100_000,
                "cache_read": 100_000,
                "cache_write": 20_000,
                "reasoning_output": 8_700,
                "total": 428_700,
                "available": True,
            },
            "sessions": {"total": 24, "active": 24, "waiting": 5},
            "daily_turns": [
                {"date": f"2026-11-{20 + index:02d}", "count": count}
                for index, count in enumerate(daily)
            ],
            "provider_share": [
                {"provider": "opencode", "tokens": 274_368, "pct": 64},
                {"provider": "claude", "tokens": 102_888, "pct": 24},
                {"provider": "kimi", "tokens": 51_444, "pct": 12},
            ],
            "outcomes": [
                {"status": "completed", "count": 78, "pct": 91},
                {"status": "waiting", "count": 5, "pct": 6},
                {"status": "failed", "count": 3, "pct": 3},
            ],
            "provider_tokens": [],
        }
    if route in {"/api/sessions", "/api/opened-sessions"}:
        return {"items": [], "total": 0}
    return {"items": [], "total": 0}


class FixtureHandler(BaseHTTPRequestHandler):
    """Serve JSON without logging request contents."""

    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:
        payload = json.dumps(payload_for(self.path, datetime.now(UTC))).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format: str, *args: object) -> None:
        return


def main() -> None:
    """Run the fixture server or validate all documented responses."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.check:
        routes = (
            "/api/health",
            "/api/custom-skins",
            "/api/templates",
            "/api/providers/metadata",
            "/api/providers",
            "/api/sync",
            "/api/agents-md",
            "/api/mcp-servers",
            "/api/skills",
            "/api/stats?daily_days=7",
        )
        now = datetime.now(UTC)
        for route in routes:
            json.dumps(payload_for(route, now))
        return
    ThreadingHTTPServer((HOST, PORT), FixtureHandler).serve_forever()


if __name__ == "__main__":
    main()
