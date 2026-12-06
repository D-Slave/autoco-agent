"""흐름 그래프 모델(설계 5장). 모양 검사만 한다. 규칙 검사는 `validation`."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

# 모양 검사의 상한(규칙 검사의 노드 수 상한 50보다 넉넉하게: 넘치면 규칙 위반으로 알려 준다)
MAX_PARSE_NODES = 200
MAX_PARSE_EDGES = 1000
NODE_ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"
NODE_TYPE_PATTERN = r"^[a-z][a-z0-9_.-]{0,99}$"
PORT_NAME_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"


class Position(BaseModel):
    model_config = ConfigDict(extra="ignore")

    x: float = 0.0
    y: float = 0.0


class GraphNode(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    id: str = Field(pattern=NODE_ID_PATTERN)
    type: str = Field(pattern=NODE_TYPE_PATTERN)
    type_version: int = Field(alias="typeVersion", ge=1, le=1000)
    params: dict[str, Any] = Field(default_factory=dict)
    position: Position = Field(default_factory=Position)


class Endpoint(BaseModel):
    model_config = ConfigDict(extra="ignore")

    node: str = Field(pattern=NODE_ID_PATTERN)
    port: str = Field(pattern=PORT_NAME_PATTERN)


class GraphEdge(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    source: Endpoint = Field(alias="from")
    target: Endpoint = Field(alias="to")


class Graph(BaseModel):
    model_config = ConfigDict(extra="ignore")

    nodes: list[GraphNode] = Field(default_factory=list, max_length=MAX_PARSE_NODES)
    edges: list[GraphEdge] = Field(default_factory=list, max_length=MAX_PARSE_EDGES)

    def to_json(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True)

    def node(self, node_id: str) -> GraphNode | None:
        return next((n for n in self.nodes if n.id == node_id), None)

    def incoming(self, node_id: str) -> list[GraphEdge]:
        return [e for e in self.edges if e.target.node == node_id]

    def predecessors(self, node_id: str) -> set[str]:
        return {e.source.node for e in self.incoming(node_id)}
