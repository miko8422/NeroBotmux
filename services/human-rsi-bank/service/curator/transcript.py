"""Provider-neutral transcript normalization for the curator.

Adapters can pass the shape they receive from a harness into :class:`TranscriptIngestor`.
The normalizer preserves provenance and makes user-authored text explicit so the
curator never treats an assistant answer as evidence of user understanding.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator, Mapping
import hashlib
import json


@dataclass(frozen=True)
class TranscriptEvent:
    """A normalized, serializable conversation event.

    ``payload`` contains adapter-specific fields.  The top-level fields are kept
    intentionally small and stable so Claude Code, Codex, Antigravity, and API
    adapters can all emit the same contract.
    """

    event_id: str
    event_type: str = "user_message"
    source_type: str = "chat"
    user_text: str | None = None
    answer: str | None = None
    session_id: str | None = None
    source_ref: str | None = None
    timestamp: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        event = {
            "event_id": self.event_id,
            "event_type": self.event_type,
            "source_type": self.source_type,
            "session_id": self.session_id,
            "source_ref": self.source_ref,
            "timestamp": self.timestamp,
            "payload": dict(self.payload),
        }
        # Keep empty text fields out of the event while retaining explicit text.
        if self.user_text is not None:
            event["user_text"] = self.user_text
        if self.answer is not None:
            event["answer"] = self.answer
        return {key: value for key, value in event.items() if value is not None}


class TranscriptIngestor:
    """Normalize transcript records and optionally run a :class:`Curator`.

    The class has no provider or model dependency.  It accepts a single mapping,
    a list of mappings, a JSON transcript string, or an iterable of records.
    ``ingest`` returns one curator result per normalized event and is suitable for
    idempotent replay because event IDs are stable when supplied by an adapter.
    """

    _USER_ROLES = {"user", "human", "client", "developer"}
    _ASSISTANT_ROLES = {"assistant", "model", "tool", "system"}

    def __init__(self, curator: Any | None = None):
        self.curator = curator

    @staticmethod
    def _text(value: Any) -> str | None:
        if isinstance(value, str):
            value = value.strip()
            return value or None
        if isinstance(value, list):
            chunks: list[str] = []
            for item in value:
                if isinstance(item, str):
                    chunks.append(item)
                elif isinstance(item, Mapping):
                    # Anthropic/OpenAI content blocks commonly use text.
                    text = item.get("text") or item.get("value")
                    if isinstance(text, str):
                        chunks.append(text)
            joined = "\n".join(chunk.strip() for chunk in chunks if chunk.strip())
            return joined or None
        return None

    @staticmethod
    def _stable_id(raw: Mapping[str, Any], index: int = 0) -> str:
        for key in ("event_id", "id", "message_id", "uuid"):
            value = raw.get(key)
            if value is not None and str(value).strip():
                return str(value)
        digest = hashlib.sha256(json.dumps(dict(raw), sort_keys=True, default=str).encode()).hexdigest()[:20]
        return f"transcript_{index}_{digest}"

    def normalize(self, record: Any, index: int = 0) -> TranscriptEvent:
        """Convert one adapter record into the stable event contract."""
        if isinstance(record, str):
            return TranscriptEvent(event_id=f"transcript_{index}", user_text=record)
        if not isinstance(record, Mapping):
            raise TypeError("transcript records must be mappings or strings")

        raw = dict(record)
        event_id = self._stable_id(raw, index)
        event_type = str(raw.get("event_type") or raw.get("type") or "user_message")
        source_type = str(raw.get("source_type") or raw.get("source") or "chat")
        role = str(raw.get("role") or raw.get("author_role") or "").lower()
        content = raw.get("content")
        if content is None:
            content = raw.get("text")
        text = self._text(content)

        user_text = self._text(raw.get("user_text"))
        answer = self._text(raw.get("answer"))
        if user_text is None and isinstance(raw.get("messages"), list):
            user_parts = []
            for message in raw["messages"]:
                if not isinstance(message, Mapping):
                    continue
                message_role = str(message.get("role") or message.get("author_role") or "").lower()
                if message_role in self._USER_ROLES:
                    message_text = self._text(message.get("content") or message.get("text"))
                    if message_text:
                        user_parts.append(message_text)
            user_text = "\n".join(user_parts) or None
        if role in self._USER_ROLES and user_text is None:
            user_text = text
            # Role-qualified input is still a user message even when its adapter
            # called the record an assistant response.
            if event_type in {"assistant_message", "assistant_response", "message"}:
                event_type = "user_message"
        elif role in self._ASSISTANT_ROLES and user_text is None and answer is None:
            # Preserve the record for provenance, but mark it as assistant output.
            event_type = event_type if event_type != "message" else "assistant_message"
        elif user_text is None and answer is None and text is not None:
            # Unqualified text is accepted as user-authored input. Adapters that
            # know the role should provide it to avoid an ambiguous classification.
            user_text = text

        reserved = {"event_id", "id", "message_id", "uuid", "event_type", "type", "source_type", "source", "role", "author_role", "content", "text", "user_text", "answer", "session_id", "source_ref", "timestamp", "created_at", "payload"}
        payload = dict(raw.get("payload") or {}) if isinstance(raw.get("payload"), Mapping) else {}
        payload.update({key: value for key, value in raw.items() if key not in reserved})
        return TranscriptEvent(
            event_id=event_id,
            event_type=event_type,
            source_type=source_type,
            user_text=user_text,
            answer=answer,
            session_id=raw.get("session_id"),
            source_ref=raw.get("source_ref"),
            timestamp=raw.get("timestamp") or raw.get("created_at"),
            payload=payload,
        )

    def normalize_many(self, transcript: Any) -> Iterator[TranscriptEvent]:
        """Yield normalized events from common transcript container shapes."""
        if isinstance(transcript, Mapping):
            # A wrapper with ``messages`` or ``events`` is a transcript. A plain
            # event mapping is normalized as one record.
            records = transcript.get("events") or transcript.get("messages")
            if isinstance(records, list):
                for index, record in enumerate(records):
                    yield self.normalize(record, index)
                return
            yield self.normalize(transcript)
            return
        if isinstance(transcript, str):
            # Parse JSON when possible, otherwise treat it as one user message.
            try:
                parsed = json.loads(transcript)
            except (TypeError, json.JSONDecodeError):
                yield self.normalize(transcript)
            else:
                yield from self.normalize_many(parsed)
            return
        if isinstance(transcript, Iterable):
            for index, record in enumerate(transcript):
                yield self.normalize(record, index)
            return
        raise TypeError("transcript must be a mapping, string, or iterable")

    def ingest(self, user_id: str, transcript: Any, dry_run: bool = False) -> list[dict[str, Any]]:
        """Normalize records and process them through the configured curator."""
        if self.curator is None:
            raise RuntimeError("TranscriptIngestor.ingest requires a curator")
        return [
            self.curator.process_event(user_id, event.to_dict(), dry_run=dry_run)
            for event in self.normalize_many(transcript)
        ]
