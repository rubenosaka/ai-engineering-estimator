"""Estado conversacional de una sesión de estimación.

ConversationHistory es el historial que viaja al modelo en cada llamada.
ProjectMetadata guarda los hechos del proyecto y vive fuera de ese historial,
para que la ventana deslizante no borre el nombre, el equipo ni el alcance.

Las sesiones se indexan en un diccionario del proceso. Esa volatilidad es
aceptable en esta fase: un reinicio borra la memoria, no hay varios workers
compartiendo estado, y la persistencia queda para cuando el servicio tenga
que sobrevivir a un despliegue.
"""

from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from app.services.llm import ChatMessage

Role = Literal["user", "assistant"]


class Message(BaseModel):
    role: Role
    content: str


class ConversationHistory(BaseModel):
    max_turns: int = Field(default=6, ge=1)
    messages: list[Message] = Field(default_factory=list)

    def append(self, *, user: str, assistant: str) -> None:
        self.messages.append(Message(role="user", content=user))
        self.messages.append(Message(role="assistant", content=assistant))
        self._trim()

    def to_messages_list(self, system_prompt: str) -> list[ChatMessage]:
        messages = [ChatMessage(role="system", content=system_prompt)]
        messages.extend(
            ChatMessage(role=message.role, content=message.content) for message in self.messages
        )
        return messages

    def turn_count(self) -> int:
        return len(self.messages) // 2

    def _trim(self) -> None:
        max_messages = self.max_turns * 2
        overflow = len(self.messages) - max_messages
        if overflow > 0:
            if overflow % 2 != 0:
                overflow += 1
            del self.messages[:overflow]


class ProjectMetadata(BaseModel):
    project_name: str | None = Field(default=None, max_length=120)
    assumed_team_size: int | None = Field(default=None, ge=1, le=50)
    mentioned_technologies: list[str] = Field(default_factory=list)
    agreed_scope: str | None = Field(default=None, max_length=2000)

    def is_empty(self) -> bool:
        return (
            self.project_name is None
            and self.assumed_team_size is None
            and not self.mentioned_technologies
            and self.agreed_scope is None
        )

    def merge_with(self, update: "ProjectMetadata") -> "ProjectMetadata":
        merged_tech = list(self.mentioned_technologies)
        seen = {item.lower() for item in merged_tech}
        for tech in update.mentioned_technologies:
            if tech.lower() not in seen:
                merged_tech.append(tech)
                seen.add(tech.lower())
        return ProjectMetadata(
            project_name=update.project_name or self.project_name,
            assumed_team_size=update.assumed_team_size or self.assumed_team_size,
            mentioned_technologies=merged_tech,
            agreed_scope=update.agreed_scope or self.agreed_scope,
        )


class Session(BaseModel):
    session_id: str = Field(default_factory=lambda: str(uuid4()))
    history: ConversationHistory = Field(default_factory=ConversationHistory)
    metadata: ProjectMetadata = Field(default_factory=ProjectMetadata)


class SessionNotFoundError(KeyError):
    pass


_SESSIONS: dict[str, Session] = {}


def create_session(*, max_turns: int = 6) -> Session:
    session = Session(history=ConversationHistory(max_turns=max_turns))
    _SESSIONS[session.session_id] = session
    return session


def get_session(session_id: str) -> Session:
    try:
        return _SESSIONS[session_id]
    except KeyError as exc:
        raise SessionNotFoundError(session_id) from exc


def reset_sessions() -> None:
    _SESSIONS.clear()
