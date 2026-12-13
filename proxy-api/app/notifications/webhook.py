"""Slack and Telegram webhook notifier with graceful local logging fallback."""

import logging
from decimal import Decimal

import httpx

from app.core.config import get_settings

logger = logging.getLogger("guardrail.notifications")


class WebhookNotifier:
    """Dispatches guardrail escalation and freeze alerts to Slack/Telegram."""

    def __init__(
        self,
        *,
        slack_webhook_url: str = "",
        telegram_bot_token: str = "",
        telegram_chat_id: str = "",
        timeout_seconds: float = 3.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.slack_webhook_url = slack_webhook_url
        self.telegram_bot_token = telegram_bot_token
        self.telegram_chat_id = telegram_chat_id
        self.timeout_seconds = timeout_seconds
        self._http_client = http_client

    def notify_hitl_escalation(
        self,
        *,
        agent_id: str,
        audit_id: str,
        to_address: str,
        value_usd: Decimal,
        reasoning: str,
    ) -> None:
        """Send an operator alert when a transaction requires human approval."""
        message = (
            f"[HITL APPROVAL REQUIRED] agent={agent_id} value=${value_usd} "
            f"to={to_address} audit_id={audit_id} reasoning={reasoning}"
        )
        self._dispatch(message)

    def notify_freeze(self, *, agent_id: str, reason: str) -> None:
        """Send an alert when an agent is frozen (manual or circuit breaker)."""
        message = f"[AGENT FROZEN] agent={agent_id} reason={reason}"
        self._dispatch(message)

    def _dispatch(self, message: str) -> None:
        delivered = False
        if self.slack_webhook_url:
            self._post_json(self.slack_webhook_url, {"text": message}, target="slack")
            delivered = True

        if self.telegram_bot_token and self.telegram_chat_id:
            url = f"https://api.telegram.org/bot{self.telegram_bot_token}/sendMessage"
            self._post_json(
                url,
                {"chat_id": self.telegram_chat_id, "text": message},
                target="telegram",
            )
            delivered = True

        if not delivered:
            logger.info("Guardrail alert (no webhook configured): %s", message)

    def _post_json(self, url: str, payload: dict[str, str], *, target: str) -> None:
        try:
            if self._http_client is not None:
                resp = self._http_client.post(url, json=payload)
            else:
                with httpx.Client(timeout=self.timeout_seconds) as client:
                    resp = client.post(url, json=payload)
            resp.raise_for_status()
        except Exception as exc:
            logger.warning("Failed to deliver %s webhook alert: %s", target, exc)


def get_notifier() -> WebhookNotifier:
    """Construct a WebhookNotifier from runtime environment configuration."""
    settings = get_settings()
    return WebhookNotifier(
        slack_webhook_url=settings.slack_webhook_url,
        telegram_bot_token=settings.telegram_bot_token,
        telegram_chat_id=settings.telegram_chat_id,
    )
