"""Live page controls: timed snapshot refresh and loopback write actions.

Page side only. The write endpoints themselves live in the local loopback
service; this module renders controls that POST JSON to it and never embeds
credentials. Write actions are disabled unless a loopback base URL is given.
"""

from dataclasses import dataclass
from html import escape
from urllib.parse import urlparse

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
MIN_REFRESH_SECONDS = 5
MAX_REFRESH_SECONDS = 3600
DEFAULT_QUOTA_PAUSE_THRESHOLD = 15


@dataclass(frozen=True)
class LiveConfig:
    refresh_seconds: int = 0
    write_base_url: str | None = None
    quota_pause_threshold: int = DEFAULT_QUOTA_PAUSE_THRESHOLD

    def __post_init__(self):
        if not isinstance(self.refresh_seconds, int) or isinstance(self.refresh_seconds, bool):
            raise ValueError("refresh_seconds must be an integer")
        if self.refresh_seconds and not (
            MIN_REFRESH_SECONDS <= self.refresh_seconds <= MAX_REFRESH_SECONDS
        ):
            raise ValueError(
                f"refresh_seconds must be 0 or {MIN_REFRESH_SECONDS}..{MAX_REFRESH_SECONDS}"
            )
        if not 0 <= self.quota_pause_threshold <= 100:
            raise ValueError("quota_pause_threshold must be 0..100")
        if self.write_base_url is not None:
            validate_write_base_url(self.write_base_url)

    @property
    def writes_enabled(self):
        return self.write_base_url is not None


def validate_write_base_url(url):
    """Only plain-http loopback origins may receive write actions."""
    parsed = urlparse(url)
    if parsed.scheme != "http" or parsed.hostname not in LOOPBACK_HOSTS:
        raise ValueError("write_base_url must be an http loopback origin")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("write_base_url must not carry credentials, query or fragment")
    if parsed.path not in ("", "/"):
        raise ValueError("write_base_url must be an origin without a path")
    return url.rstrip("/")


def quota_pause_hint(quota, threshold=DEFAULT_QUOTA_PAUSE_THRESHOLD):
    """Return a pause hint when a known quota is at or below the threshold."""
    if quota == "unknown" or quota is None:
        return "额度未知 · 请人工核实"
    if isinstance(quota, (int, float)) and quota <= threshold:
        return f"额度不足（≤{threshold}%）· 建议暂停派单"
    return None


def assignment_actions(assignment_id, config):
    if not config or not config.writes_enabled:
        return ""
    aid = escape(assignment_id, quote=True)
    return (
        f'<span class="actions">'
        f'<button type="button" data-write="pause" data-assignment="{aid}">暂停</button>'
        f'<button type="button" data-write="resume" data-assignment="{aid}">恢复</button>'
        f"</span>"
    )


def quota_form(agent_id, config):
    if not config or not config.writes_enabled:
        return ""
    agent = escape(agent_id, quote=True)
    return (
        f'<form class="quota-form" data-agent="{agent}">'
        f'<label>剩余额度 %<input name="remaining_percent" type="number" '
        f'min="0" max="100" step="1" required></label>'
        f'<label>重置时间<input name="reset_at" type="datetime-local"></label>'
        f'<button type="submit">登记额度</button></form>'
    )


def live_script(config):
    """Fixed script: timed reload plus confirmed loopback write actions."""
    if not config or (not config.refresh_seconds and not config.writes_enabled):
        return ""
    parts = []
    if config.refresh_seconds:
        parts.append(
            f"setTimeout(() => location.reload(), {config.refresh_seconds * 1000});"
        )
    if config.writes_enabled:
        base = validate_write_base_url(config.write_base_url)
        parts.append(
            """
const writeBase = %r;
const writeStatus = document.querySelector('#write-status');
async function postWrite(path, payload) {
    if (!confirm('确认执行写操作？')) return;
    writeStatus.textContent = '提交中…';
    try {
        const response = await fetch(writeBase + path, {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(payload),
        });
        writeStatus.textContent = response.ok ? '已提交，刷新后生效' : '提交失败：' + response.status;
    } catch (error) {
        writeStatus.textContent = '提交失败：本地写接口不可达';
    }
}
for (const button of document.querySelectorAll('[data-write]')) {
    button.onclick = () => postWrite('/' + button.dataset.write,
        {assignment_id: button.dataset.assignment});
}
for (const form of document.querySelectorAll('.quota-form')) {
    form.onsubmit = event => {
        event.preventDefault();
        const data = new FormData(form);
        postWrite('/quota', {
            agent_id: form.dataset.agent,
            remaining_percent: Number(data.get('remaining_percent')),
            reset_at: data.get('reset_at') || null,
            source: 'dashboard',
        });
    };
}
"""
            % base
        )
    return "\n".join(parts)


def write_status_region(config):
    if not config or not config.writes_enabled:
        return ""
    return '<p id="write-status" role="status" aria-live="polite"></p>'
