from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from origin_mcp.adapters.originpro import OriginProAdapter
from origin_mcp.models import CloseAction, PlotType
from origin_mcp.registry import ObjectRegistry
from origin_mcp.security import PathPolicy
from origin_mcp.services.data import DataService, ImportRequest
from origin_mcp.services.export import ExportFormat, ExportRequest, ExportService
from origin_mcp.services.inspection import InspectionService
from origin_mcp.services.plotting import CreatePlotRequest, PlottingService
from origin_mcp.services.styling import EditGraphRequest, GraphStylePatch, StylingService
from origin_mcp.sessions import SessionManager


pytestmark = pytest.mark.origin


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.skipif(
    os.getenv("ORIGIN_MCP_RUN_INTEGRATION") != "1",
    reason="set ORIGIN_MCP_RUN_INTEGRATION=1",
)
@pytest.mark.asyncio
async def test_real_origin_import_plot_inspect_style_save_and_export(
    tmp_path: Path,
) -> None:
    fixture_root = Path(__file__).parents[1] / "fixtures"
    csv_source = fixture_root / "force-small.csv"
    xlsx_source = fixture_root / "force-small.xlsx"
    source_hashes = {
        csv_source: _sha256(csv_source),
        xlsx_source: _sha256(xlsx_source),
    }
    adapter = OriginProAdapter()
    manager = SessionManager(
        adapter,
        visible=True,
        timeout_seconds=120,
        path_policy=PathPolicy([fixture_root, tmp_path]),
        registry=ObjectRegistry(),
    )
    started = False

    try:
        session = await manager.start()
        started = True
        assert session.visible is True
        assert session.version

        csv_result = await DataService(manager).import_data(
            ImportRequest(
                path=csv_source,
                worksheet="CsvData",
                x="Time",
                y=["Force", "Aux"],
            )
        )
        xlsx_result = await DataService(manager).import_data(
            ImportRequest(
                path=xlsx_source,
                worksheet="XlsxData",
                x="Time",
                y=["Force", "Aux"],
            )
        )
        assert csv_result.row_count == 4
        assert xlsx_result.row_count == 4
        assert csv_result.sheet_id != xlsx_result.sheet_id

        plotted = await PlottingService(manager).create_plot(
            CreatePlotRequest(
                sheet_id=csv_result.sheet_id,
                plot_type=PlotType.MULTI_CURVE,
                x="Time",
                y=["Force", "Aux"],
                title="Force workflow",
                theme="origin_default",
            )
        )
        assert len(plotted.plot_ids) == 2
        assert [binding.sheet_id for binding in plotted.bindings] == [
            csv_result.sheet_id,
            csv_result.sheet_id,
        ]

        inspected = await InspectionService(manager).inspect_graph(plotted.graph_id)
        assert len(inspected.layers) == 1
        assert [plot.binding.y for plot in inspected.layers[0].plots] == [
            "Force",
            "Aux",
        ]
        assert [plot.statistics.point_count for plot in inspected.layers[0].plots] == [
            4,
            4,
        ]
        assert [plot.statistics.mean for plot in inspected.layers[0].plots] == [
            pytest.approx(3.25),
            pytest.approx(1.375),
        ]

        styled = await StylingService(manager).edit_graph(
            EditGraphRequest(
                graph_id=plotted.graph_id,
                patch=GraphStylePatch(
                    title="Styled force workflow",
                    font_family="Times New Roman",
                    line_color="#3366CC",
                    line_width=2.5,
                ),
            )
        )
        assert styled.applied_style == {
            "font_family": "Times New Roman",
            "title": "Styled force workflow",
            "line_color": "#3366CC",
            "line_width": 2.5,
        }

        export_service = ExportService(manager)
        project_path = tmp_path / "force-workflow.opju"
        project_path.write_bytes(b"stale project")
        saved = await export_service.save_project(project_path, overwrite=True)
        assert saved.path == project_path.resolve(strict=False)
        assert project_path.is_file() and project_path.stat().st_size > 0
        assert project_path.read_bytes() != b"stale project"

        exported_paths: dict[ExportFormat, Path] = {}
        protected_tif_sibling = tmp_path / "force-workflow.tif"
        protected_tif_sibling.write_bytes(b"protected TIFF sibling")
        protected_tif_hash = _sha256(protected_tif_sibling)
        for export_format, suffix in (
            (ExportFormat.PNG, ".png"),
            (ExportFormat.TIFF, ".tiff"),
            (ExportFormat.PDF, ".pdf"),
            (ExportFormat.SVG, ".svg"),
        ):
            target = tmp_path / f"force-workflow{suffix}"
            target.write_bytes(b"stale export")
            exported = await export_service.export_graph(
                ExportRequest(
                    graph_id=plotted.graph_id,
                    path=target,
                    format=export_format,
                    overwrite=True,
                )
            )
            assert exported.path == target.resolve(strict=False)
            assert exported.format is export_format
            assert target.is_file() and target.stat().st_size > 0
            assert target.read_bytes() != b"stale export"
            exported_paths[export_format] = target

        assert set(exported_paths) == set(ExportFormat)
        assert protected_tif_sibling.read_bytes() == b"protected TIFF sibling"
        assert _sha256(protected_tif_sibling) == protected_tif_hash
        assert {path: _sha256(path) for path in source_hashes} == source_hashes
    finally:
        if started:
            await manager.close(CloseAction.DISCARD)

    closed = adapter.status()
    assert closed.alive is False
    assert closed.owned is False
    assert {path: _sha256(path) for path in source_hashes} == source_hashes
