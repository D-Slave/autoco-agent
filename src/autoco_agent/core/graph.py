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


class LoopSpec(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    # 범위(1~5)는 규칙 검사(`LOOP_LIMIT_INVALID`)가 본다. 모양 검사는 넉넉하게
    max_iterations: int = Field(alias="maxIterations", ge=0, le=100)


class GraphEdge(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    source: Endpoint = Field(alias="from")
    target: Endpoint = Field(alias="to")
    # 있으면 되돌림 연결(뒤 노드의 feedback 출력 → 앞 노드의 feedback 입력, 설계 P1 3.2)
    loop: LoopSpec | None = None


class Graph(BaseModel):
    model_config = ConfigDict(extra="ignore")

    nodes: list[GraphNode] = Field(default_factory=list, max_length=MAX_PARSE_NODES)
    edges: list[GraphEdge] = Field(default_factory=list, max_length=MAX_PARSE_EDGES)

    def to_json(self) -> dict[str, Any]:
        data = self.model_dump(mode="json", by_alias=True)
        for edge in data["edges"]:
            if edge.get("loop") is None:
                edge.pop("loop", None)  # 되돌림이 아닌 연결은 P0 모양 그대로
        return data

    def node(self, node_id: str) -> GraphNode | None:
        return next((n for n in self.nodes if n.id == node_id), None)

    def forward_edges(self) -> list[GraphEdge]:
        """되돌림을 뺀 연결(순환이 없어야 한다)."""
        return [e for e in self.edges if e.loop is None]

    def loop_edges(self) -> list[tuple[int, GraphEdge]]:
        return [(i, e) for i, e in enumerate(self.edges) if e.loop is not None]

    def incoming(self, node_id: str) -> list[GraphEdge]:
        """들어오는 앞쪽 연결(되돌림 제외). 되돌림 입력은 반복 때 따로 넘긴다."""
        return [e for e in self.edges if e.target.node == node_id and e.loop is None]

    def predecessors(self, node_id: str) -> set[str]:
        return {e.source.node for e in self.incoming(node_id)}

    def reachable_from(self, node_id: str) -> set[str]:
        """앞쪽 연결로 닿는 노드(자기 포함)."""
        seen = {node_id}
        stack = [node_id]
        while stack:
            current = stack.pop()
            for edge in self.forward_edges():
                if edge.source.node == current and edge.target.node not in seen:
                    seen.add(edge.target.node)
                    stack.append(edge.target.node)
        return seen

    def loop_body(self, edge: GraphEdge) -> set[str]:
        """되돌림의 반복 구간: 도착에서 닿고 출발로 이어지는 노드(둘 다 포함)."""
        reach = self.reachable_from(edge.target.node)
        return {n for n in reach if edge.source.node in self.reachable_from(n)}
