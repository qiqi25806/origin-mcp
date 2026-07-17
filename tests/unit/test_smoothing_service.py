from __future__ import annotations

import math
import asyncio
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import ValidationError

from origin_mcp.adapters.base import AdapterObject, AdapterSmoothResult
from origin_mcp.adapters.fake import FakeOriginAdapter
from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import SmoothMethod, SmoothRequest
from origin_mcp.models import ObjectType, PlotType
from origin_mcp.registry import ObjectRegistry
from origin_mcp.security import PathPolicy
from origin_mcp.services.analysis import AnalysisService
from origin_mcp.services import analysis as analysis_module
from origin_mcp.services.data import DataService, ImportRequest
from origin_mcp.services.plotting import CreatePlotRequest, PlottingService
from origin_mcp.sessions import SessionManager


@pytest.mark.parametrize("window", [1, 7])
def test_moving_average_accepts_only_its_required_parameter(window: int) -> None:
    request = SmoothRequest(
        plot_id="plot-001",
        method=SmoothMethod.MOVING_AVERAGE,
        window=window,
    )

    assert request.window == window
    assert request.polynomial_order is None
    assert request.fraction is None


@pytest.mark.parametrize("window", [None, True, "5", 0, -1])
def test_moving_average_rejects_missing_or_non_strict_positive_window(
    window: object,
) -> None:
    with pytest.raises(ValidationError):
        SmoothRequest(
            plot_id="plot-001",
            method=SmoothMethod.MOVING_AVERAGE,
            window=window,
        )


@pytest.mark.parametrize(
    "extra",
    [{"fraction": 0.5}, {"polynomial_order": 2}],
)
def test_moving_average_rejects_other_method_parameters(
    extra: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        SmoothRequest(
            plot_id="plot-001",
            method=SmoothMethod.MOVING_AVERAGE,
            window=5,
            **extra,
        )


@pytest.mark.parametrize("window,order", [(3, 0), (5, 2), (7, 6)])
def test_savitzky_golay_accepts_positive_odd_window_and_smaller_order(
    window: int,
    order: int,
) -> None:
    request = SmoothRequest(
        plot_id="plot-001",
        method=SmoothMethod.SAVITZKY_GOLAY,
        window=window,
        polynomial_order=order,
    )

    assert request.window == window
    assert request.polynomial_order == order


@pytest.mark.parametrize(
    "window,order",
    [
        (None, 2),
        (True, 0),
        ("5", 2),
        (0, 0),
        (-3, 1),
        (4, 2),
        (5, None),
        (5, True),
        (5, "2"),
        (5, -1),
        (5, 5),
        (5, 6),
    ],
)
def test_savitzky_golay_rejects_invalid_strict_window_or_order(
    window: object,
    order: object,
) -> None:
    with pytest.raises(ValidationError):
        SmoothRequest(
            plot_id="plot-001",
            method=SmoothMethod.SAVITZKY_GOLAY,
            window=window,
            polynomial_order=order,
        )


def test_savitzky_golay_rejects_fraction() -> None:
    with pytest.raises(ValidationError):
        SmoothRequest(
            plot_id="plot-001",
            method=SmoothMethod.SAVITZKY_GOLAY,
            window=5,
            polynomial_order=2,
            fraction=0.5,
        )


@pytest.mark.parametrize("fraction", [0.01, 0.5, 1, 1.0])
def test_lowess_accepts_finite_fraction_in_open_closed_unit_interval(
    fraction: int | float,
) -> None:
    request = SmoothRequest(
        plot_id="plot-001",
        method=SmoothMethod.LOWESS,
        fraction=fraction,
    )

    assert request.fraction == fraction


@pytest.mark.parametrize(
    "fraction",
    [None, True, "0.5", 0, 0.0, -0.1, 1.1, math.nan, math.inf, -math.inf],
)
def test_lowess_rejects_missing_or_invalid_strict_fraction(
    fraction: object,
) -> None:
    with pytest.raises(ValidationError):
        SmoothRequest(
            plot_id="plot-001",
            method=SmoothMethod.LOWESS,
            fraction=fraction,
        )


@pytest.mark.parametrize("extra", [{"window": 5}, {"polynomial_order": 2}])
def test_lowess_rejects_other_method_parameters(extra: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        SmoothRequest(
            plot_id="plot-001",
            method=SmoothMethod.LOWESS,
            fraction=0.5,
            **extra,
        )


@pytest.mark.parametrize("plot_id", ["", "   ", 123, True])
def test_smooth_request_requires_non_empty_strict_plot_id(plot_id: object) -> None:
    with pytest.raises(ValidationError):
        SmoothRequest(
            plot_id=plot_id,
            method=SmoothMethod.MOVING_AVERAGE,
            window=3,
        )


def test_smooth_request_forbids_extra_fields() -> None:
    with pytest.raises(ValidationError):
        SmoothRequest(
            plot_id="plot-001",
            method=SmoothMethod.MOVING_AVERAGE,
            window=3,
            unexpected=True,
        )


async def _started_analysis(
    root: Path,
    adapter: FakeOriginAdapter | None = None,
) -> tuple[AnalysisService, SessionManager, FakeOriginAdapter, str, str]:
    selected = adapter or FakeOriginAdapter()
    manager = SessionManager(
        selected,
        visible=False,
        timeout_seconds=2,
        path_policy=PathPolicy([root]),
        registry=ObjectRegistry(),
    )
    await manager.start()
    source = root / "force.csv"
    source.write_text("Time,Force\n0,1\n1,3\n2,2\n", encoding="utf-8")
    imported = await DataService(manager).import_data(
        ImportRequest(path=source, x="Time", y=["Force"])
    )
    plotted = await PlottingService(manager).create_plot(
        CreatePlotRequest(
            sheet_id=imported.sheet_id,
            plot_type=PlotType.LINE,
            x="Time",
            y=["Force"],
        )
    )
    return (
        AnalysisService(manager),
        manager,
        selected,
        imported.sheet_id,
        plotted.plot_ids[0],
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "parameters", "expected_values"),
    [
        (SmoothMethod.MOVING_AVERAGE, {"window": 3}, (3, None, None)),
        (
            SmoothMethod.SAVITZKY_GOLAY,
            {"window": 5, "polynomial_order": 2},
            (5, 2, None),
        ),
        (SmoothMethod.LOWESS, {"fraction": 0.4}, (None, None, 0.4)),
    ],
)
async def test_smooth_resolves_exact_source_parents_and_registers_outputs(
    tmp_path: Path,
    method: SmoothMethod,
    parameters: dict[str, object],
    expected_values: tuple[int | None, int | None, float | None],
) -> None:
    service, manager, adapter, sheet_id, plot_id = await _started_analysis(tmp_path)
    source_binding = manager.registry.plot_binding(plot_id)
    source_record = adapter.graph_records["Graph1"]
    source_frame = adapter.sheet_frames_by_identity[("Book1", "force")].copy()
    source_style = dict(adapter.plot_styles[("Graph1", "Plot1")])

    result = await service.smooth(
        SmoothRequest(plot_id=plot_id, method=method, **parameters)
    )

    call = adapter.smoothing_calls[-1]
    assert (
        call.book_name,
        call.sheet_name,
        call.graph_name,
        call.layer_name,
        call.source_plot_name,
        call.x,
        call.y,
    ) == ("Book1", "force", "Graph1", "Layer1", "Plot1", "Time", "Force")
    assert (call.window, call.polynomial_order, call.fraction) == expected_values
    assert result.source_plot_id == plot_id
    assert result.method is method
    assert result.report_id is None

    result_column = manager.registry.get(result.result_column_id, ObjectType.COLUMN)
    result_plot = manager.registry.get(result.result_plot_id, ObjectType.PLOT)
    assert result_column.origin_name == "Smooth1"
    assert result_column.parent_id == sheet_id
    assert result_plot.origin_name == "SmoothPlot1"
    assert result_plot.parent_id == "layer-001"
    assert manager.registry.plot_binding(result.result_plot_id).model_dump() == {
        "plot_id": result.result_plot_id,
        "sheet_id": sheet_id,
        "x": "Time",
        "y": "Smooth1",
    }
    assert manager.registry.plot_binding(plot_id) == source_binding
    assert adapter.graph_records["Graph1"].plot_names[0] == source_record.plot_names[0]
    assert adapter.sheet_frames_by_identity[("Book1", "force")][
        ["Time", "Force"]
    ].equals(source_frame)
    assert adapter.plot_styles[("Graph1", "Plot1")] == source_style


@pytest.mark.asyncio
async def test_smooth_registers_report_only_when_adapter_returns_one(
    tmp_path: Path,
) -> None:
    adapter = FakeOriginAdapter(smoothing_report=True)
    service, manager, _, _, plot_id = await _started_analysis(tmp_path, adapter)

    result = await service.smooth(
        SmoothRequest(
            plot_id=plot_id,
            method=SmoothMethod.MOVING_AVERAGE,
            window=3,
        )
    )

    report = manager.registry.get(result.report_id or "", ObjectType.REPORT)
    assert report.origin_name == "SmoothReport1"
    assert report.parent_id is None


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid_plot_id", ["plot-999", "graph-001"])
async def test_smooth_rejects_unknown_or_wrong_type_plot(
    tmp_path: Path,
    invalid_plot_id: str,
) -> None:
    service, manager, adapter, _, _ = await _started_analysis(tmp_path)

    with pytest.raises(OriginMCPError) as caught:
        await service.smooth(
            SmoothRequest(
                plot_id=invalid_plot_id,
                method=SmoothMethod.MOVING_AVERAGE,
                window=3,
            )
        )

    assert caught.value.code is ErrorCode.OBJECT_NOT_FOUND
    assert adapter.smoothing_calls == []
    assert await manager.list_objects(ObjectType.COLUMN) == []


@pytest.mark.asyncio
async def test_smooth_rejects_plot_from_another_session(tmp_path: Path) -> None:
    service, manager, adapter, _, _ = await _started_analysis(tmp_path)
    foreign = manager.registry.register(
        "different-session", ObjectType.PLOT, "PlotForeign"
    )

    with pytest.raises(OriginMCPError) as caught:
        await service.smooth(
            SmoothRequest(
                plot_id=foreign.object_id,
                method=SmoothMethod.MOVING_AVERAGE,
                window=3,
            )
        )

    assert caught.value.code is ErrorCode.OBJECT_NOT_FOUND
    assert adapter.smoothing_calls == []


@pytest.mark.asyncio
async def test_adapter_failure_registers_nothing_and_creates_no_artifacts(
    tmp_path: Path,
) -> None:
    class FailingSmoothAdapter(FakeOriginAdapter):
        def smooth_plot(self, *args: object, **kwargs: object) -> AdapterSmoothResult:
            raise OriginMCPError(ErrorCode.ORIGIN_ERROR, "smooth failed")

    service, manager, adapter, _, plot_id = await _started_analysis(
        tmp_path, FailingSmoothAdapter()
    )

    with pytest.raises(OriginMCPError) as caught:
        await service.smooth(
            SmoothRequest(
                plot_id=plot_id,
                method=SmoothMethod.MOVING_AVERAGE,
                window=3,
            )
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert adapter.smoothing_artifacts == []
    assert await manager.list_objects(ObjectType.COLUMN) == []
    assert len(await manager.list_objects(ObjectType.PLOT)) == 1


@pytest.mark.asyncio
async def test_incomplete_adapter_result_is_cleaned_without_touching_sources(
    tmp_path: Path,
) -> None:
    class IncompleteSmoothAdapter(FakeOriginAdapter):
        def smooth_plot(self, *args: object, **kwargs: object) -> AdapterSmoothResult:
            complete = super().smooth_plot(*args, **kwargs)
            return replace(complete, result_plot_name="")

    service, manager, adapter, _, plot_id = await _started_analysis(
        tmp_path, IncompleteSmoothAdapter()
    )
    source_frame = adapter.sheet_frames_by_identity[("Book1", "force")].copy()

    with pytest.raises(OriginMCPError) as caught:
        await service.smooth(
            SmoothRequest(
                plot_id=plot_id,
                method=SmoothMethod.MOVING_AVERAGE,
                window=3,
            )
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert adapter.smoothing_artifacts == []
    assert adapter.graph_records["Graph1"].plot_names == ["Plot1"]
    assert adapter.sheet_frames_by_identity[("Book1", "force")].equals(source_frame)
    assert await manager.list_objects(ObjectType.COLUMN) == []
    assert len(await manager.list_objects(ObjectType.PLOT)) == 1


@pytest.mark.asyncio
async def test_smoothing_adapter_calls_are_serialized_for_the_active_session(
    tmp_path: Path,
) -> None:
    class TrackingSmoothAdapter(FakeOriginAdapter):
        def __init__(self) -> None:
            super().__init__()
            self.active_smoothing = 0
            self.max_active_smoothing = 0
            self.smoothing_lock = threading.Lock()

        def smooth_plot(self, *args: object, **kwargs: object) -> AdapterSmoothResult:
            with self.smoothing_lock:
                self.active_smoothing += 1
                self.max_active_smoothing = max(
                    self.max_active_smoothing,
                    self.active_smoothing,
                )
            try:
                time.sleep(0.05)
                return super().smooth_plot(*args, **kwargs)
            finally:
                with self.smoothing_lock:
                    self.active_smoothing -= 1

    adapter = TrackingSmoothAdapter()
    service, _, _, _, plot_id = await _started_analysis(tmp_path, adapter)
    await asyncio.gather(
        *[
            service.smooth(
                SmoothRequest(
                    plot_id=plot_id,
                    method=SmoothMethod.MOVING_AVERAGE,
                    window=3,
                )
            )
            for _ in range(2)
        ]
    )

    assert adapter.max_active_smoothing == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure_point",
    ["second_registration", "binding", "report_registration", "result_construction"],
)
async def test_post_adapter_failure_rolls_back_registry_binding_and_origin_outputs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure_point: str,
) -> None:
    adapter = FakeOriginAdapter(
        smoothing_report=failure_point == "report_registration"
    )
    service, manager, _, _, plot_id = await _started_analysis(tmp_path, adapter)
    original_binding = manager.registry.plot_binding(plot_id)
    primary = RuntimeError(f"{failure_point} defect")

    if failure_point in {"second_registration", "report_registration"}:
        original_register = manager.registry.register
        task_registration_count = 0

        def failing_register(*args: object, **kwargs: object):
            nonlocal task_registration_count
            task_registration_count += 1
            object_type = kwargs.get("object_type")
            if object_type is None and len(args) > 1:
                object_type = args[1]
            if (
                failure_point == "second_registration"
                and task_registration_count == 2
            ) or (
                failure_point == "report_registration"
                and object_type is ObjectType.REPORT
            ):
                raise primary
            return original_register(*args, **kwargs)

        monkeypatch.setattr(manager.registry, "register", failing_register)
    elif failure_point == "binding":
        monkeypatch.setattr(
            manager.registry,
            "bind_plot",
            lambda binding: (_ for _ in ()).throw(primary),
        )
    else:
        monkeypatch.setattr(
            analysis_module,
            "SmoothResult",
            lambda **kwargs: (_ for _ in ()).throw(primary),
        )

    with pytest.raises(OriginMCPError) as caught:
        await service.smooth(
            SmoothRequest(
                plot_id=plot_id,
                method=SmoothMethod.MOVING_AVERAGE,
                window=3,
            )
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert caught.value.__cause__ is primary
    assert str(primary) in caught.value.message
    assert adapter.smoothing_artifacts == []
    assert adapter.graph_records["Graph1"].plot_names == ["Plot1"]
    assert await manager.list_objects(ObjectType.COLUMN) == []
    assert await manager.list_objects(ObjectType.REPORT) == []
    assert [item.object_id for item in await manager.list_objects(ObjectType.PLOT)] == [
        plot_id
    ]
    assert manager.registry.plot_binding(plot_id) == original_binding


@pytest.mark.asyncio
async def test_transaction_keeps_primary_failure_when_adapter_cleanup_also_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, manager, adapter, _, plot_id = await _started_analysis(tmp_path)
    primary = RuntimeError("binding defect")
    cleanup = RuntimeError("cleanup defect")
    original_cleanup = adapter.cleanup_smoothing

    monkeypatch.setattr(
        manager.registry,
        "bind_plot",
        lambda binding: (_ for _ in ()).throw(primary),
    )

    def failing_cleanup(result: AdapterSmoothResult) -> None:
        original_cleanup(result)
        raise cleanup

    monkeypatch.setattr(adapter, "cleanup_smoothing", failing_cleanup)

    with pytest.raises(OriginMCPError) as caught:
        await service.smooth(
            SmoothRequest(
                plot_id=plot_id,
                method=SmoothMethod.MOVING_AVERAGE,
                window=3,
            )
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert caught.value.__cause__ is primary
    assert "binding defect" in caught.value.message
    assert "cleanup also failed: cleanup defect" in caught.value.message
    assert adapter.smoothing_artifacts == []
    assert await manager.list_objects(ObjectType.COLUMN) == []


@pytest.mark.asyncio
async def test_fake_collision_uses_unique_column_and_failure_preserves_existing_objects(
    tmp_path: Path,
) -> None:
    class IncompleteCollisionAdapter(FakeOriginAdapter):
        def smooth_plot(self, *args: object, **kwargs: object) -> AdapterSmoothResult:
            complete = super().smooth_plot(*args, **kwargs)
            assert complete.result_column_name == "Smooth2"
            assert complete.result_plot_name == "SmoothPlot2"
            return replace(complete, result_plot_name="")

    adapter = IncompleteCollisionAdapter()
    service, _, _, _, plot_id = await _started_analysis(tmp_path, adapter)
    existing_values = [9.0, 8.0, 7.0]
    adapter.sheet_columns_by_identity[("Book1", "force")].append("Smooth1")
    adapter.sheet_columns_by_name["force"].append("Smooth1")
    adapter.sheet_frames_by_identity[("Book1", "force")]["Smooth1"] = existing_values
    adapter.sheet_frames_by_name["force"]["Smooth1"] = existing_values
    unrelated = AdapterObject(ObjectType.PLOT, "SmoothPlot1", "Layer1")
    adapter.objects.append(unrelated)
    adapter.plot_styles[("Graph1", "SmoothPlot1")] = {"line_color": "red"}
    before_frame = adapter.sheet_frames_by_identity[("Book1", "force")].copy()
    before_columns = list(adapter.sheet_columns_by_identity[("Book1", "force")])

    with pytest.raises(OriginMCPError):
        await service.smooth(
            SmoothRequest(
                plot_id=plot_id,
                method=SmoothMethod.MOVING_AVERAGE,
                window=3,
            )
        )

    assert adapter.smoothing_artifacts == []
    assert adapter.sheet_columns_by_identity[("Book1", "force")] == before_columns
    assert adapter.sheet_frames_by_identity[("Book1", "force")].equals(before_frame)
    assert any(item is unrelated for item in adapter.objects)
    assert adapter.plot_styles[("Graph1", "SmoothPlot1")] == {
        "line_color": "red"
    }
    assert adapter.graph_records["Graph1"].plot_names == ["Plot1"]
