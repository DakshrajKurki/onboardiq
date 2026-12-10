"""OnboardIQ: import any customer's messy spreadsheet into a clean target schema, with a human approving each fix."""
from .cards import FixCard
from .mapper import MapConfig, Mapping
from .memory import MappingMemory
from .pipeline import ImportResult, build_output, learn, run_import
from .schema import TargetSchema, builtin_schemas, load_schema

__version__ = "0.3.0"
__all__ = ["FixCard", "ImportResult", "MapConfig", "Mapping", "MappingMemory", "TargetSchema",
           "build_output", "builtin_schemas", "learn", "load_schema", "run_import"]
