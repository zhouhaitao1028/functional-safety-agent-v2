from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Mapping
import json
import os
import re

from ..errors import ContractError


@dataclass(frozen=True)
class ApiDefinition:
    default_provider: str
    default_model: str
    provider_env: str
    base_url_env: str
    api_key_env: str
    model_env: str
    temperature: float
    timeout_seconds: int

    @classmethod
    def from_dict(cls, value: dict) -> "ApiDefinition":
        return cls(
            default_provider=value.get("default_provider", "openai_compatible"),
            default_model=value.get("default_model", ""),
            provider_env=value["provider_env"],
            base_url_env=value["base_url_env"],
            api_key_env=value["api_key_env"],
            model_env=value["model_env"],
            temperature=float(value.get("temperature", 0.1)),
            timeout_seconds=int(value.get("timeout_seconds", 180)),
        )


@dataclass(frozen=True)
class AgentDefinition:
    id: str
    title: str
    role: str
    kind: str
    business: str
    consumes: tuple[str, ...]
    optional_consumes: tuple[str, ...]
    produces: tuple[str, ...]
    output_schema: str | None
    knowledge_scopes: tuple[str, ...]
    skills: tuple[str, ...]
    tools: tuple[str, ...]
    deterministic_checks: tuple[str, ...]
    approval_required: bool
    api: ApiDefinition | None

    @classmethod
    def from_dict(cls, value: dict) -> "AgentDefinition":
        required = {"id", "title", "role", "kind", "business", "consumes", "produces"}
        missing = required - value.keys()
        if missing:
            raise ContractError(f"agent config is missing fields: {sorted(missing)}")
        api_value = value.get("api")
        return cls(
            id=value["id"],
            title=value["title"],
            role=value["role"],
            kind=value["kind"],
            business=value["business"],
            consumes=tuple(value["consumes"]),
            optional_consumes=tuple(value.get("optional_consumes", [])),
            produces=tuple(value["produces"]),
            output_schema=value.get("output_schema"),
            knowledge_scopes=tuple(value.get("knowledge_scopes", [])),
            skills=tuple(value.get("skills", [])),
            tools=tuple(value.get("tools", [])),
            deterministic_checks=tuple(value.get("deterministic_checks", [])),
            approval_required=bool(value.get("approval_required", True)),
            api=ApiDefinition.from_dict(api_value) if api_value else None,
        )


@dataclass(frozen=True)
class ResolvedApiConfig:
    provider: str
    base_url: str
    api_key: str
    model: str
    temperature: float
    timeout_seconds: int


@dataclass(frozen=True)
class StoredSkill:
    id: str
    path: Path
    instructions: str


def find_skill_dir(skill_root: Path, skill_id: str) -> Path | None:
    """在 skills/ 下定位技能目录：平铺优先，其次 stage 子目录（一级嵌套）。

    技能可按阶段归档到 skills/stage-<phase>/<skill_id>/，skill_id 全仓库唯一；
    同名出现在多个 stage 下属于配置错误，立即报 ContractError。
    """
    flat = skill_root / skill_id
    if (flat / "SKILL.md").is_file():
        return flat
    matches = sorted(
        path.parent for path in skill_root.glob(f"*/{skill_id}/SKILL.md")
    )
    if len(matches) > 1:
        raise ContractError(f"ambiguous skill id across stages: {skill_id}")
    return matches[0] if matches else None


class AgentRegistry:
    """Loads business capabilities independently from orchestration and providers."""

    _FORBIDDEN_SECRET_KEYS = {"api_key", "token", "access_token", "secret"}

    def __init__(self, root: Path, skill_root: Path | None = None):
        self.root = root
        self.skill_root = skill_root or root.parents[1] / "skills"
        self._agents = self._load()

    def list(self) -> tuple[AgentDefinition, ...]:
        return tuple(sorted(self._agents.values(), key=lambda item: item.id))

    def get(self, agent_id: str) -> AgentDefinition:
        try:
            return self._agents[agent_id]
        except KeyError as exc:
            raise ContractError(f"unknown business agent: {agent_id}") from exc

    def resolve_api(
        self, agent_id: str, environ: Mapping[str, str] | None = None
    ) -> ResolvedApiConfig:
        agent = self.get(agent_id)
        if agent.api is None:
            raise ContractError(f"agent {agent_id} is deterministic and has no model API")
        source = environ if environ is not None else os.environ
        api = agent.api
        local = self._local_api_values(agent_id)
        provider = (
            source.get(api.provider_env)
            or source.get("FS_AGENT_DEFAULT_PROVIDER")
            or local.get("provider")
            or api.default_provider
        )
        base_url = (
            source.get(api.base_url_env)
            or source.get("FS_AGENT_DEFAULT_BASE_URL")
            or local.get("base_url", "")
        )
        api_key = (
            source.get(api.api_key_env)
            or source.get("FS_AGENT_DEFAULT_API_KEY")
            or local.get("api_key", "")
        )
        model = (
            source.get(api.model_env)
            or source.get("FS_AGENT_DEFAULT_MODEL")
            or local.get("model")
            or api.default_model
        )
        missing = []
        if not model:
            missing.append(api.model_env)
        if not api_key:
            missing.append(api.api_key_env)
        if missing:
            raise ContractError(
                f"agent {agent_id} API environment is incomplete: {', '.join(missing)}"
            )
        return ResolvedApiConfig(
            provider=provider,
            base_url=base_url,
            api_key=api_key,
            model=model,
            temperature=api.temperature,
            timeout_seconds=api.timeout_seconds,
        )

    def api_status(
        self, agent_id: str, environ: Mapping[str, str] | None = None
    ) -> dict:
        agent = self.get(agent_id)
        if agent.api is None:
            return {"agent_id": agent.id, "api_required": False}
        source = environ if environ is not None else os.environ
        api = agent.api
        local = self._local_api_values(agent_id)
        fields = {
            "provider": (api.provider_env, "FS_AGENT_DEFAULT_PROVIDER", "provider", api.default_provider),
            "base_url": (api.base_url_env, "FS_AGENT_DEFAULT_BASE_URL", "base_url", ""),
            "api_key": (api.api_key_env, "FS_AGENT_DEFAULT_API_KEY", "api_key", ""),
            "model": (api.model_env, "FS_AGENT_DEFAULT_MODEL", "model", api.default_model),
        }
        configured = {}
        value_sources = {}
        for field, (env_name, default_env, local_name, default) in fields.items():
            if source.get(env_name):
                configured[field] = True
                value_sources[field] = "environment"
            elif source.get(default_env):
                configured[field] = True
                value_sources[field] = "environment (FS_AGENT_DEFAULT_*)"
            elif local.get(local_name):
                configured[field] = True
                value_sources[field] = "config/local/model_runtime.json"
            else:
                configured[field] = bool(default)
                value_sources[field] = "agent_default" if default else "missing"
        return {
            "agent_id": agent.id,
            "api_required": True,
            "configured": configured,
            "sources": value_sources,
        }

    def skill_documents(self, agent_id: str) -> tuple[StoredSkill, ...]:
        return self.skill_documents_for_definition(self.get(agent_id))

    def _load(self) -> dict[str, AgentDefinition]:
        agents: dict[str, AgentDefinition] = {}
        for path in sorted(self.root.glob("*.json")):
            value = json.loads(path.read_text(encoding="utf-8"))
            self._reject_plaintext_secrets(value, path)
            agent = AgentDefinition.from_dict(value)
            if agent.id in agents:
                raise ContractError(f"duplicate agent id: {agent.id}")
            agents[agent.id] = agent
        if not agents:
            raise ContractError(f"no agent configs found under {self.root}")
        for agent in list(agents.values()):
            # 方案 B：config/agents/<agent_id>/skills/<skill_id>/SKILL.md
            # 目录式技能自动挂载，放入即生效；json 声明的共享技能优先。
            local = self._agent_skill_ids(agent.id)
            merged = tuple(dict.fromkeys((*agent.skills, *local)))
            if merged != agent.skills:
                agent = replace(agent, skills=merged)
                agents[agent.id] = agent
            self.skill_documents_for_definition(agent)
        return agents

    def _agent_skill_ids(self, agent_id: str) -> tuple[str, ...]:
        local_root = self.root / agent_id / "skills"
        if not local_root.is_dir():
            return ()
        ids = [
            child.name
            for child in sorted(local_root.iterdir())
            if (child / "SKILL.md").is_file()
        ]
        for skill_id in ids:
            if not re.fullmatch(r"[a-z0-9-]{1,64}", skill_id):
                raise ContractError(
                    f"agent {agent_id} has unsafe local skill folder: {skill_id}"
                )
        return tuple(ids)

    def _skill_path(self, agent_id: str, skill_id: str) -> Path:
        local = self.root / agent_id / "skills" / skill_id / "SKILL.md"
        if local.is_file():
            return local
        nested = find_skill_dir(self.skill_root, skill_id)
        if nested is not None:
            return nested / "SKILL.md"
        return self.skill_root / skill_id / "SKILL.md"

    def skill_documents_for_definition(
        self, agent: AgentDefinition
    ) -> tuple[StoredSkill, ...]:
        result = []
        for skill_id in agent.skills:
            if not re.fullmatch(r"[a-z0-9-]{1,64}", skill_id):
                raise ContractError(f"agent {agent.id} has unsafe skill id: {skill_id}")
            path = self._skill_path(agent.id, skill_id)
            if not path.exists():
                raise ContractError(f"agent {agent.id} references missing skill: {skill_id}")
            result.append(StoredSkill(skill_id, path, path.read_text(encoding="utf-8")))
        return tuple(result)

    def _local_api_values(self, agent_id: str) -> dict:
        path = self.root.parent / "local" / "model_runtime.json"
        if not path.exists():
            return {}
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ContractError(f"invalid local model runtime config: {exc}") from exc
        defaults = value.get("defaults", {})
        overrides = value.get("agents", {}).get(agent_id, {})
        if not isinstance(defaults, dict) or not isinstance(overrides, dict):
            raise ContractError("local model runtime defaults/agent override must be objects")
        return {**defaults, **overrides}

    @classmethod
    def _reject_plaintext_secrets(cls, value: object, path: Path) -> None:
        if isinstance(value, dict):
            forbidden = cls._FORBIDDEN_SECRET_KEYS & set(value)
            if forbidden:
                raise ContractError(
                    f"plaintext secret fields {sorted(forbidden)} are forbidden in {path.name}"
                )
            for child in value.values():
                cls._reject_plaintext_secrets(child, path)
        elif isinstance(value, list):
            for child in value:
                cls._reject_plaintext_secrets(child, path)
