"""Target schema definitions (what the customer's data must become)."""
from __future__ import annotations

from importlib import resources
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

FieldType = Literal["string", "number", "integer", "amount", "date", "email", "phone", "enum", "bool"]


class TargetField(BaseModel):
    name: str
    type: FieldType = "string"
    required: bool = False
    description: str = ""
    synonyms: list[str] = Field(default_factory=list)
    validator: str | None = None
    allowed: list[str] | None = None
    examples: list[str] = Field(default_factory=list)  # sample values of the target column, when known
    needs_header: bool = False  # values alone cannot identify it (e.g. CGST vs IGST vs any other amount)

    @property
    def label(self) -> str:
        return self.name.replace("_", " ")

    def value_validator(self) -> str | None:
        """Name of the validator whose pass-rate signals that a column holds this field."""
        if self.validator:
            return self.validator
        return {
            "date": "date",
            "email": "email",
            "phone": "phone_in",
            "amount": "amount",
            "number": "number",
            "integer": "number",
        }.get(self.type)

    def serialize(self) -> str:
        syn = ", ".join(self.synonyms)
        return f"{self.label} | type: {self.type} | {self.description} | aka: {syn}"


class TargetSchema(BaseModel):
    name: str
    description: str = ""
    fields: list[TargetField]

    def field(self, name: str) -> TargetField:
        for f in self.fields:
            if f.name == name:
                return f
        raise KeyError(name)

    @property
    def names(self) -> list[str]:
        return [f.name for f in self.fields]


def builtin_schemas() -> list[str]:
    folder = resources.files("onboardiq") / "schemas"
    return sorted(p.name.removesuffix(".yaml") for p in folder.iterdir() if p.name.endswith(".yaml"))


def load_schema(name_or_path: str | Path) -> TargetSchema:
    path = Path(name_or_path)
    if path.suffix in {".yaml", ".yml"} and path.exists():
        text = path.read_text()
    else:
        text = (resources.files("onboardiq") / "schemas" / f"{name_or_path}.yaml").read_text()
    return TargetSchema.model_validate(yaml.safe_load(text))
