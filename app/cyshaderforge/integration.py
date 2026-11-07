"""Host integration boundary. Implementations live outside the portable core."""

from pathlib import Path
from typing import Protocol, Any


class HostConnector(Protocol):
    """Future Unreal and capture connectors exchange only versioned JSON/file bundles."""

    id: str

    def export_project(self, selection: dict[str, Any], destination: Path) -> Path:
        """Export source, virtual includes, resources, permutation and representative tests."""
        ...

    def preview_changes(self, result_bundle: Path) -> dict[str, Any]:
        """Verify original hashes and map the exported patch onto durable host source files."""
        ...

    def apply_changes(self, reviewed_changes: dict[str, Any]) -> dict[str, Any]:
        """Apply an explicitly reviewed source change with backup and provenance receipt."""
        ...

    def validate_in_host(self, receipt: dict[str, Any], workloads: list[dict]) -> dict[str, Any]:
        """Compile permutations and measure representative scenes in the host renderer."""
        ...


class HostCompilerConnector(Protocol):
    """Compiler captures can represent host-specific shaders before a portable replay exists."""

    id: str

    def capture_shader(self, selection: dict[str, Any], destination: Path) -> Path:
        """Return a versioned capture with immutable compiler context, not an implicit replay project."""
        ...

    def compile_capture(self, capture: Path, candidate: Path, destination: Path) -> dict[str, Any]:
        """Report compiler acceptance separately from output and scene validation."""
        ...
