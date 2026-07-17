from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from origin_mcp.models import PlotBinding
from origin_mcp.themes import THEMES


_SAFE_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{number}" for number in range(1, 10)),
    *(f"LPT{number}" for number in range(1, 10)),
}


def _validate_identifier(
    value: object,
    label: str,
    *,
    reject_reserved_path_name: bool = False,
) -> str:
    if type(value) is not str or not _SAFE_IDENTIFIER.fullmatch(value):
        raise ValueError(f"{label} must be a safe identifier of 1 to 64 characters")
    if reject_reserved_path_name and (
        value in {".", ".."}
        or value.split(".", 1)[0].upper() in _WINDOWS_RESERVED
    ):
        raise ValueError(f"{label} is a reserved path name")
    return value


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _RoleModel(_StrictModel):
    x_roles: list[str]
    y_roles: list[str]

    @field_validator("x_roles", "y_roles", mode="before")
    @classmethod
    def _require_role_list(cls, value: object) -> object:
        if type(value) is not list:
            raise ValueError("roles must be a list")
        return value

    @field_validator("x_roles", "y_roles")
    @classmethod
    def _validate_roles(cls, roles: list[str]) -> list[str]:
        validated = [_validate_identifier(role, "role") for role in roles]
        if len(set(validated)) != len(validated):
            raise ValueError("roles must be unique")
        return validated

    @model_validator(mode="after")
    def _validate_role_sets(self) -> _RoleModel:
        if not self.y_roles:
            raise ValueError("at least one Y role is required")
        if len(self.x_roles) > 1:
            raise ValueError("at most one X role is supported")
        if set(self.x_roles) & set(self.y_roles):
            raise ValueError("X and Y roles must not overlap")
        return self


class TemplateMetadata(_RoleModel):
    schema_version: int = Field(strict=True)
    name: str
    description: str = ""
    default_theme: str
    created_at: datetime
    origin_version: str

    @field_validator("schema_version")
    @classmethod
    def _schema_is_one(cls, value: int) -> int:
        if value != 1:
            raise ValueError("unsupported template schema version")
        return value

    @field_validator("name")
    @classmethod
    def _safe_name(cls, value: object) -> str:
        return _validate_identifier(
            value, "template name", reject_reserved_path_name=True
        )

    @field_validator("description", "origin_version", mode="before")
    @classmethod
    def _strict_strings(cls, value: object) -> object:
        if type(value) is not str:
            raise ValueError("must be a string")
        return value

    @field_validator("origin_version")
    @classmethod
    def _non_empty_version(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("origin_version must not be empty")
        return value

    @field_validator("default_theme")
    @classmethod
    def _known_theme(cls, value: str) -> str:
        if value not in THEMES:
            raise ValueError("unknown graph theme")
        return value

    @field_validator("created_at")
    @classmethod
    def _timezone_aware_timestamp(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("created_at must include a timezone")
        return value

    @field_validator("created_at", mode="before")
    @classmethod
    def _strict_timestamp_input(cls, value: object) -> object:
        if not isinstance(value, (datetime, str)) or isinstance(value, bool):
            raise ValueError("created_at must be an ISO timestamp")
        return value


class SaveTemplateRequest(_RoleModel):
    graph_id: str
    name: str
    description: str = ""
    default_theme: str = "publication"
    overwrite: bool = Field(default=False, strict=True)

    @field_validator("graph_id", "description", mode="before")
    @classmethod
    def _strict_strings(cls, value: object) -> object:
        if type(value) is not str:
            raise ValueError("must be a string")
        return value

    @field_validator("graph_id")
    @classmethod
    def _non_empty_graph_id(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("graph_id must not be empty")
        return value

    @field_validator("name")
    @classmethod
    def _safe_name(cls, value: object) -> str:
        return _validate_identifier(
            value, "template name", reject_reserved_path_name=True
        )

    @field_validator("default_theme")
    @classmethod
    def _known_theme(cls, value: str) -> str:
        if value not in THEMES:
            raise ValueError("unknown graph theme")
        return value


class CreateFromTemplateRequest(_StrictModel):
    template_name: str
    sheet_id: str
    bindings: dict[str, str]

    @field_validator("template_name")
    @classmethod
    def _safe_name(cls, value: object) -> str:
        return _validate_identifier(
            value, "template name", reject_reserved_path_name=True
        )

    @field_validator("sheet_id", mode="before")
    @classmethod
    def _strict_sheet_id(cls, value: object) -> object:
        if type(value) is not str or not value.strip():
            raise ValueError("sheet_id must be a non-empty string")
        return value

    @field_validator("bindings", mode="before")
    @classmethod
    def _strict_bindings(cls, value: object) -> object:
        if type(value) is not dict:
            raise ValueError("bindings must be an object")
        for role, column in value.items():
            _validate_identifier(role, "binding role")
            if type(column) is not str or not column.strip():
                raise ValueError("binding columns must be non-empty strings")
        return value


class TemplateInfo(_StrictModel):
    name: str
    otpu_path: Path
    metadata_path: Path
    metadata: TemplateMetadata
    compatible: bool = Field(default=True, strict=True)


class SaveTemplateResult(TemplateInfo):
    pass


class TemplateListResult(_StrictModel):
    templates: list[TemplateInfo]
    warnings: list[str] = Field(default_factory=list)


class CreateFromTemplateResult(_StrictModel):
    template_name: str
    graph_id: str
    layer_id: str
    plot_ids: list[str]
    bindings: list[PlotBinding]
