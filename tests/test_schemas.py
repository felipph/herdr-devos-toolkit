"""Schema consistency tests for schemas/*.schema.json and all toolkit/project YAMLs."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
import devos_lib  # noqa: E402

SCHEMA_DIRECTIVE_RE = re.compile(r"^#\s*yaml-language-server:\s*\$schema=(.+)$")


def _extract_schema_path(yaml_file: Path) -> Path | None:
    first_line = yaml_file.read_text(encoding="utf-8").splitlines()[0].strip()
    m = SCHEMA_DIRECTIVE_RE.match(first_line)
    if not m:
        return None
    return (yaml_file.parent / m.group(1).strip()).resolve()


def _check_type(value: Any, expected: str | list[str]) -> bool:
    if isinstance(expected, list):
        return any(_check_type(value, t) for t in expected)
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return True


def _validate_against_schema(
    data: Any,
    schema: dict[str, Any],
    root_schema: dict[str, Any],
    path: str = "$",
) -> list[str]:
    """Lightweight Draft-07 validator (zero external deps) covering required/types/enums/additionalProperties."""
    errors: list[str] = []
    if "$ref" in schema:
        ref = schema["$ref"]
        if ref.startswith("#/definitions/"):
            def_name = ref.split("/", 2)[2]
            return _validate_against_schema(data, root_schema["definitions"][def_name], root_schema, path)

    if "oneOf" in schema:
        matched = 0
        for sub in schema["oneOf"]:
            if not _validate_against_schema(data, sub, root_schema, path):
                matched += 1
        if matched != 1:
            errors.append(f"{path}: value did not match exactly one branch of oneOf")
        return errors

    if "type" in schema and not _check_type(data, schema["type"]):
        errors.append(f"{path}: expected type {schema['type']}, got {type(data).__name__}")
        return errors

    if "enum" in schema and data not in schema["enum"]:
        errors.append(f"{path}: value {data!r} not in enum {schema['enum']}")

    if isinstance(data, str) and "pattern" in schema:
        if not re.search(schema["pattern"], data):
            errors.append(f"{path}: string {data!r} did not match pattern {schema['pattern']!r}")

    if isinstance(data, dict):
        for req in schema.get("required") or []:
            if req not in data:
                errors.append(f"{path}: missing required property '{req}'")
        props = schema.get("properties") or {}
        addl = schema.get("additionalProperties", True)
        for k, v in data.items():
            if k in props:
                errors.extend(_validate_against_schema(v, props[k], root_schema, f"{path}.{k}"))
            elif addl is False:
                errors.append(f"{path}: unexpected property '{k}'")
            elif isinstance(addl, dict):
                errors.extend(_validate_against_schema(v, addl, root_schema, f"{path}.{k}"))

    if isinstance(data, list) and "items" in schema:
        for idx, item in enumerate(data):
            errors.extend(_validate_against_schema(item, schema["items"], root_schema, f"{path}[{idx}]"))

    return errors


class SchemaConsistencyTestCase(unittest.TestCase):
    def test_all_schema_files_are_valid_json(self) -> None:
        for name in ("agent.schema.json", "plane.schema.json", "skills.schema.json"):
            p = REPO_ROOT / "schemas" / name
            self.assertTrue(p.is_file(), f"Missing schema {p}")
            data = json.loads(p.read_text(encoding="utf-8"))
            self.assertIn("$schema", data)
            self.assertIn("properties", data)

    def test_all_toolkit_agent_yamls_match_agent_schema(self) -> None:
        schema_path = (REPO_ROOT / "schemas" / "agent.schema.json").resolve()
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        agent_files = sorted((REPO_ROOT / "agents").glob("*.yaml"))
        self.assertGreaterEqual(len(agent_files), 10)

        for yf in agent_files:
            resolved = _extract_schema_path(yf)
            self.assertEqual(resolved, schema_path, f"{yf.name}: missing or mismatched $schema directive")
            doc = yaml.safe_load(yf.read_text(encoding="utf-8"))
            errs = _validate_against_schema(doc, schema, schema)
            self.assertEqual(errs, [], f"{yf.name} failed schema validation: {errs}")

    def test_default_plane_and_skills_yamls_match_schemas(self) -> None:
        pairs = [
            (REPO_ROOT / "defaults" / "plane.yaml", (REPO_ROOT / "schemas" / "plane.schema.json").resolve()),
            (REPO_ROOT / "defaults" / "skills.yaml", (REPO_ROOT / "schemas" / "skills.schema.json").resolve()),
        ]
        for yf, schema_path in pairs:
            resolved = _extract_schema_path(yf)
            self.assertEqual(resolved, schema_path, f"{yf.name}: missing or mismatched $schema directive")
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
            doc = yaml.safe_load(yf.read_text(encoding="utf-8"))
            errs = _validate_against_schema(doc, schema, schema)
            self.assertEqual(errs, [], f"{yf.name} failed schema validation: {errs}")

    def test_init_copies_schemas_and_keeps_relative_directives_valid(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            proj = tmp / "schema-app"
            proj.mkdir()
            subprocess.run(["git", "-C", str(proj), "init", "-b", "main"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(proj), "config", "user.email", "t@devos.local"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(proj), "config", "user.name", "Test"], check=True, capture_output=True)
            (proj / "README.md").write_text("# test\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(proj), "add", "README.md"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(proj), "commit", "-m", "init"], check=True, capture_output=True)

            with (
                mock.patch.dict(
                    os.environ,
                    {
                        "HOME": str(tmp / "home"),
                        "XDG_STATE_HOME": str(tmp / "state"),
                        "XDG_CONFIG_HOME": str(tmp / "config"),
                    },
                ),
                mock.patch.object(devos_lib, "fetch_live_plane_state", return_value=None),
            ):
                devos_lib.init_or_migrate_project(
                    devos_home=REPO_ROOT,
                    repo_dir=proj,
                    project_name="Schema App",
                    quiet=True,
                )

            for fname in ("agent.schema.json", "plane.schema.json", "skills.schema.json"):
                self.assertTrue((proj / ".devos" / "schemas" / fname).is_file())

            for yf in [
                proj / ".devos" / "plane.yaml",
                proj / ".devos" / "skills.yaml",
                *sorted((proj / ".devos" / "agents").glob("*.yaml")),
            ]:
                target = _extract_schema_path(yf)
                self.assertIsNotNone(target, f"{yf}: missing $schema directive")
                self.assertTrue(target.is_file(), f"{yf}: broken $schema target {target}")


if __name__ == "__main__":
    unittest.main()
