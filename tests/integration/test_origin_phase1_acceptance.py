from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from origin_mcp.adapters.originpro import OriginProAdapter
from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import (
    CloseAction,
    ObjectType,
    PlotType,
    SmoothMethod,
    SmoothRequest,
)
from origin_mcp.registry import ObjectRegistry
from origin_mcp.security import PathPolicy
from origin_mcp.services.analysis import AnalysisService
from origin_mcp.services.data import DataService, ImportRequest
from origin_mcp.services.export import ExportFormat, ExportRequest, ExportService
from origin_mcp.services.inspection import InspectionService
from origin_mcp.services.plotting import CreatePlotRequest, PlottingService
from origin_mcp.services.styling import EditGraphRequest, GraphStylePatch, StylingService
from origin_mcp.services.templates import TemplateService
from origin_mcp.sessions import SessionManager
from origin_mcp.template_models import CreateFromTemplateRequest, SaveTemplateRequest


pytestmark = pytest.mark.origin


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.skipif(
    os.getenv("ORIGIN_MCP_RUN_INTEGRATION") != "1",
    reason="set ORIGIN_MCP_RUN_INTEGRATION=1",
)
@pytest.mark.asyncio
async def test_complete_real_origin_phase_one_workflow(tmp_path: Path) -> None:
    fixture_root = Path(__file__).parents[1] / "fixtures"
    csv_source = fixture_root / "force-small.csv"
    xlsx_source = fixture_root / "force-small.xlsx"
    source_hashes = {path: _sha256(path) for path in (csv_source, xlsx_source)}
    template_directory = tmp_path / "templates"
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

        data_service = DataService(manager)
        export_service = ExportService(manager)
        outside = tmp_path.parent / "outside-origin-mcp-phase-one.csv"
        with pytest.raises(OriginMCPError) as outside_input:
            await data_service.import_data(ImportRequest(path=outside))
        assert outside_input.value.code is ErrorCode.PATH_NOT_ALLOWED
        with pytest.raises(OriginMCPError) as outside_output:
            await export_service.save_project(
                tmp_path.parent / "outside-origin-mcp-phase-one.opju"
            )
        assert outside_output.value.code is ErrorCode.PATH_NOT_ALLOWED

        protected_output = tmp_path / "protected.opju"
        protected_output.write_bytes(b"protected output")
        protected_hash = _sha256(protected_output)
        with pytest.raises(OriginMCPError) as existing_output:
            await export_service.save_project(protected_output, overwrite=False)
        assert existing_output.value.code is ErrorCode.FILE_EXISTS
        assert _sha256(protected_output) == protected_hash

        csv_result = await data_service.import_data(
            ImportRequest(
                path=csv_source,
                worksheet="CsvData",
                x="Time",
                y=["Force"],
            )
        )
        plotted = await PlottingService(manager).create_plot(
            CreatePlotRequest(
                sheet_id=csv_result.sheet_id,
                plot_type=PlotType.LINE_SYMBOL,
                x="Time",
                y=["Force"],
                title="Force phase one",
                theme="origin_default",
            )
        )
        original_plot_id = plotted.plot_ids[0]

        smoothed = await AnalysisService(manager).smooth(
            SmoothRequest(
                plot_id=original_plot_id,
                method=SmoothMethod.SAVITZKY_GOLAY,
                window=3,
                polynomial_order=2,
            )
        )
        assert smoothed.source_plot_id == original_plot_id
        result_column = manager.registry.get(
            smoothed.result_column_id, ObjectType.COLUMN
        )
        assert result_column.parent_id == csv_result.sheet_id
        result_plot = manager.registry.get(smoothed.result_plot_id, ObjectType.PLOT)
        assert result_plot.parent_id == plotted.layer_id
        result_binding = manager.registry.plot_binding(smoothed.result_plot_id)
        assert result_binding.sheet_id == csv_result.sheet_id
        assert result_binding.x == "Time"
        assert result_binding.y == result_column.origin_name

        inspected = await InspectionService(manager).inspect_graph(plotted.graph_id)
        assert len(inspected.layers) == 1
        assert len(inspected.layers[0].plots) == 2
        assert [plot.plot_id for plot in inspected.layers[0].plots] == [
            original_plot_id,
            smoothed.result_plot_id,
        ]
        for plot in inspected.layers[0].plots:
            assert plot.binding.sheet_id == csv_result.sheet_id
            assert plot.binding.x == "Time"
            assert plot.binding.y
            assert plot.statistics.point_count == 4
            assert plot.statistics.mean is not None

        styled = await StylingService(manager).edit_graph(
            EditGraphRequest(
                graph_id=plotted.graph_id,
                patch=GraphStylePatch(
                    title="Smoothed force workflow",
                    font_family="Times New Roman",
                    line_color="#3366CC",
                    line_width=2.5,
                ),
            )
        )
        assert styled.applied_style == {
            "font_family": "Times New Roman",
            "title": "Smoothed force workflow",
            "line_color": "#3366CC",
            "line_width": 2.5,
        }
        styled_inspection = await InspectionService(manager).inspect_graph(
            plotted.graph_id
        )
        assert [plot.style.color for plot in styled_inspection.layers[0].plots] == [
            (51, 102, 204),
            (51, 102, 204),
        ]

        project_path = tmp_path / "force-smoothed.opju"
        saved = await export_service.save_project(project_path)
        assert saved.path == project_path.resolve(strict=False)
        assert project_path.is_file() and project_path.stat().st_size > 0

        protected_tif = tmp_path / "force-smoothed.tif"
        protected_tif.write_bytes(b"protected TIFF sibling")
        protected_tif_hash = _sha256(protected_tif)
        for export_format, suffix in (
            (ExportFormat.PNG, ".png"),
            (ExportFormat.TIFF, ".tiff"),
            (ExportFormat.PDF, ".pdf"),
            (ExportFormat.SVG, ".svg"),
        ):
            target = tmp_path / f"force-smoothed{suffix}"
            exported = await export_service.export_graph(
                ExportRequest(
                    graph_id=plotted.graph_id,
                    path=target,
                    format=export_format,
                )
            )
            assert exported.path == target.resolve(strict=False)
            assert target.is_file() and target.stat().st_size > 0
        assert _sha256(protected_tif) == protected_tif_hash

        template_service = TemplateService(manager, template_directory)
        saved_template = await template_service.save_template(
            SaveTemplateRequest(
                graph_id=plotted.graph_id,
                name="force-smoothed",
                description="Raw and Savitzky-Golay smoothed force",
                x_roles=["time"],
                y_roles=["raw_force", "smoothed_force"],
            )
        )
        assert saved_template.otpu_path.stat().st_size > 0
        assert saved_template.metadata_path.stat().st_size > 0
        assert saved_template.metadata.name == "force-smoothed"
        assert saved_template.metadata.x_roles == ["time"]
        assert saved_template.metadata.y_roles == ["raw_force", "smoothed_force"]
        listed = await template_service.list_templates()
        assert listed.warnings == []
        assert [item.name for item in listed.templates] == ["force-smoothed"]
        assert listed.templates[0].compatible is True

        xlsx_result = await data_service.import_data(
            ImportRequest(
                path=xlsx_source,
                worksheet="XlsxData",
                x="Time",
                y=["Force", "Aux"],
            )
        )
        reused = await template_service.create_from_template(
            CreateFromTemplateRequest(
                template_name="force-smoothed",
                sheet_id=xlsx_result.sheet_id,
                bindings={
                    "time": "Time",
                    "raw_force": "Force",
                    "smoothed_force": "Aux",
                },
            )
        )
        assert len(reused.plot_ids) == 2
        assert [(binding.x, binding.y) for binding in reused.bindings] == [
            ("Time", "Force"),
            ("Time", "Aux"),
        ]
        reused_inspection = await InspectionService(manager).inspect_graph(
            reused.graph_id
        )
        assert len(reused_inspection.layers) == 1
        assert [plot.plot_id for plot in reused_inspection.layers[0].plots] == (
            reused.plot_ids
        )
        assert {path: _sha256(path) for path in source_hashes} == source_hashes
    finally:
        if started:
            await manager.close(CloseAction.DISCARD)

    closed = adapter.status()
    assert closed.alive is False
    assert closed.owned is False
    assert {path: _sha256(path) for path in source_hashes} == source_hashes
