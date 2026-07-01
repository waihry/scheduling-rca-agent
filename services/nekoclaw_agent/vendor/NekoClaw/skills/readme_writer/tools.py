from __future__ import annotations

from typing import Any

from nekoclaw.tools import FunctionTool, ToolContext


async def _readme_outline(input_data: dict[str, Any], ctx: ToolContext) -> str:
    project_name = str(input_data.get("project_name") or "My Project").strip() or "My Project"
    include_api = bool(input_data.get("include_api", False))

    sections = [
        f"# {project_name}",
        "",
        "## Overview",
        "",
        "## Features",
        "",
        "## Requirements",
        "",
        "## Installation",
        "```bash",
        "# install dependencies",
        "```",
        "",
        "## Quick Start",
        "```bash",
        "# run the project",
        "```",
        "",
        "## Configuration",
        "",
    ]
    if include_api:
        sections.extend(
            [
                "## API",
                "",
                "### Endpoints",
                "",
            ]
        )
    sections.extend(
        [
            "## Development",
            "",
            "## FAQ",
            "",
            "## License",
        ]
    )
    return "\n".join(sections)


def register_tools() -> list[FunctionTool]:
    return [
        FunctionTool(
            name="readme_outline",
            description="Generate a README skeleton for the current project.",
            input_schema={
                "type": "object",
                "properties": {
                    "project_name": {
                        "type": "string",
                        "description": "Human-readable project name shown in README title.",
                    },
                    "include_api": {
                        "type": "boolean",
                        "description": "Whether to include an API section in the generated outline.",
                    },
                },
            },
            execute_fn=_readme_outline,
        )
    ]
