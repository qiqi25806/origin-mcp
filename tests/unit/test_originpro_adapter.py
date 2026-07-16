from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
import pywintypes

from origin_mcp.adapters import originpro as originpro_module
from origin_mcp.adapters.originpro import OriginProAdapter
from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import PlotType


class FakeOriginProAPI:
    def __init__(self) -> None:
        self.po = self
        self.modified = False
        self.exit_calls = 0
        self.exit_error: RuntimeError | None = None
        self.probe_error: RuntimeError | None = None
        self.saved_paths: list[str] = []
        self.show_calls: list[bool] = []
        self.created_worksheets: list[FakeWorksheet] = []
        self.new_sheet_error: RuntimeError | None = None
        self.new_sheet_calls: list[tuple[str, str]] = []
        self.worksheets: dict[str, FakeWorksheet] = {}
        self.find_sheet_calls: list[tuple[str, str]] = []
        self.created_graphs: list[FakeGraph] = []
        self.new_graph_calls: list[str] = []
        self.graphs: dict[str, FakeGraph] = {}
        self.find_graph_calls: list[str] = []

    def set_show(self, visible: bool) -> None:
        self.show_calls.append(visible)

    def get_lt_str(self, expression: str) -> str:
        if expression == "$(@V)":
            return "2026"
        if expression == "%H":
            if self.probe_error is not None:
                raise self.probe_error
            return ""
        raise AssertionError(f"unexpected LabTalk expression: {expression}")

    def org_ver(self) -> float:
        return 10.2

    def GetIsModified(self) -> bool:
        return self.modified

    def save(self, path: str) -> bool:
        self.saved_paths.append(path)
        self.modified = False
        return True

    def exit(self) -> None:
        self.exit_calls += 1
        if self.exit_error is not None:
            raise self.exit_error

    def new_sheet(self, kind: str, lname: str = ""):
        if self.new_sheet_error is not None:
            raise self.new_sheet_error
        assert kind == "w"
        self.new_sheet_calls.append((kind, lname))
        worksheet = FakeWorksheet("Book1")
        self.created_worksheets.append(worksheet)
        return worksheet

    def find_sheet(self, kind: str, name: str):
        self.find_sheet_calls.append((kind, name))
        return self.worksheets.get(name)

    def new_graph(self, *, template: str):
        self.new_graph_calls.append(template)
        graph = FakeGraph(f"Graph{len(self.created_graphs) + 1}")
        self.created_graphs.append(graph)
        self.graphs[graph.name] = graph
        return graph

    def find_graph(self, name: str):
        self.find_graph_calls.append(name)
        return self.graphs.get(name)


class FakeBook:
    def __init__(self, name: str) -> None:
        self.name = name
        self.destroy_calls = 0
        self.destroy_error: BaseException | None = None

    def destroy(self) -> None:
        self.destroy_calls += 1
        if self.destroy_error is not None:
            raise self.destroy_error


class FakeWorksheet:
    def __init__(self, book_name: str) -> None:
        self.book = FakeBook(book_name)
        self.name = "Sheet1"
        self.from_df_calls: list[tuple[pd.DataFrame, bool]] = []
        self.axis_calls: list[str] = []
        self.from_df_error: BaseException | None = None
        self.get_book_error: BaseException | None = None
        self.destroy_error: BaseException | None = None
        self.destroy_calls = 0
        self.labels = ["Time", "Force", "Aux"]
        self.values: dict[str, list[object]] = {}

    def from_df(self, frame: pd.DataFrame, addindex: bool) -> None:
        self.from_df_calls.append((frame.copy(deep=True), addindex))
        if self.from_df_error is not None:
            raise self.from_df_error
        self.labels = [str(column) for column in frame.columns]
        self.values = {
            str(column): frame[column].tolist() for column in frame.columns
        }

    def cols_axis(self, designation: str) -> None:
        self.axis_calls.append(designation)

    def get_book(self) -> FakeBook:
        if self.get_book_error is not None:
            raise self.get_book_error
        return self.book

    def destroy(self) -> None:
        self.destroy_calls += 1
        if self.destroy_error is not None:
            raise self.destroy_error

    def get_labels(self, kind: str) -> list[str]:
        assert kind == "L"
        return list(self.labels)

    def to_list(self, column: str) -> list[object]:
        return list(self.values[column])


class FakePlot:
    def __init__(self, name: str) -> None:
        self.name = name
        self.color = (12, 34, 56)
        self.symbol_kind = 4
        self.symbol_size = 7.5
        self.transparency = 15.0


class FakeAxis:
    def __init__(self, limits: tuple[float, float, float], scale: int) -> None:
        self.limits = limits
        self.scale = scale


class FakeGraphLayer:
    def __init__(self, name: str = "Layer1") -> None:
        self.name = name
        self.add_plot_calls: list[dict[str, object]] = []
        self.add_plot_error: BaseException | None = None
        self.rescale_calls = 0
        self.plots: list[FakePlot] = []
        self.axes = {
            "x": FakeAxis((0.0, 2.0, 1.0), 1),
            "y": FakeAxis((1.0, 5.0, 2.0), 1),
        }

    def add_plot(self, worksheet, *, coly, type, **kwargs):
        self.add_plot_calls.append(
            {"worksheet": worksheet, "coly": coly, "type": type, **kwargs}
        )
        if self.add_plot_error is not None:
            raise self.add_plot_error
        plot = FakePlot(f"Plot{len(self.add_plot_calls)}")
        self.plots.append(plot)
        return plot

    def rescale(self) -> None:
        self.rescale_calls += 1

    def plot_list(self) -> list[FakePlot]:
        return list(self.plots)

    def axis(self, name: str) -> FakeAxis:
        return self.axes[name]


class FakeGraph:
    def __init__(self, name: str) -> None:
        self.name = name
        self.layer = FakeGraphLayer()
        self.destroy_calls = 0
        self.destroy_error: BaseException | None = None
        self.lname_set_calls: list[str] = []
        self._lname = ""

    def __getitem__(self, index: int) -> FakeGraphLayer:
        assert index == 0
        return self.layer

    def __iter__(self):
        yield self.layer

    @property
    def lname(self) -> str:
        return self._lname

    @lname.setter
    def lname(self, value: str) -> None:
        self.lname_set_calls.append(value)
        self._lname = value

    def destroy(self) -> None:
        self.destroy_calls += 1
        if self.destroy_error is not None:
            raise self.destroy_error


@pytest.fixture
def origin_api(monkeypatch: pytest.MonkeyPatch) -> FakeOriginProAPI:
    api = FakeOriginProAPI()
    monkeypatch.setattr(originpro_module, "op", api)
    return api


def test_status_reports_origin_modified_state(origin_api: FakeOriginProAPI) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=True)
    origin_api.modified = True

    assert adapter.status().dirty is True


def test_non_discard_close_rejects_dirty_origin(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=True)
    origin_api.modified = True

    with pytest.raises(OriginMCPError) as caught:
        adapter.close(discard=False)

    assert caught.value.code is ErrorCode.SESSION_DIRTY
    assert origin_api.exit_calls == 0


def test_private_mutation_hook_marks_session_dirty(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=True)

    adapter._mark_dirty()

    assert adapter.status().dirty is True


def test_save_clears_dirty_state_and_allows_non_discard_close(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=True)
    adapter._mark_dirty()
    save_path = tmp_path / "saved.opju"

    adapter.save(save_path)
    adapter.close(discard=False)

    assert origin_api.saved_paths == [str(save_path)]
    assert origin_api.exit_calls == 1


def test_probe_failure_still_allows_explicit_discard_cleanup(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=True)
    origin_api.probe_error = RuntimeError("RPC server unavailable")

    assert adapter.status().alive is False
    adapter.close(discard=True)

    assert origin_api.exit_calls == 1


def test_probe_failure_preserves_one_session_guard_until_cleanup(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=True)
    origin_api.probe_error = RuntimeError("RPC server unavailable")
    assert adapter.status().alive is False

    with pytest.raises(OriginMCPError) as caught:
        adapter.start(visible=False)

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert origin_api.show_calls == [True]


def test_failed_exit_preserves_one_session_guard(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=True)
    origin_api.probe_error = RuntimeError("RPC server unavailable")
    assert adapter.status().alive is False
    origin_api.exit_error = RuntimeError("exit failed")

    with pytest.raises(OriginMCPError) as close_error:
        adapter.close(discard=True)
    with pytest.raises(OriginMCPError) as start_error:
        adapter.start(visible=False)

    assert close_error.value.code is ErrorCode.ORIGIN_ERROR
    assert start_error.value.code is ErrorCode.ORIGIN_ERROR
    assert origin_api.show_calls == [True]


def test_import_table_uses_created_worksheet_short_names_and_roles(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    frame = pd.DataFrame({"Time": [0, 1], "Force": [2, 4], "Aux": [5, 6]})
    frame.attrs["origin_roles"] = {"x": "Time", "y": ["Force"]}

    imported = adapter.import_table(frame, "Requested book", "Requested sheet")

    worksheet = origin_api.created_worksheets[0]
    assert origin_api.new_sheet_calls == [("w", "Requested book")]
    assert imported.book_name == "Book1"
    assert imported.sheet_name == "Requested sheet"
    assert worksheet.name == "Requested sheet"
    assert worksheet.from_df_calls[0][1] is False
    pd.testing.assert_frame_equal(worksheet.from_df_calls[0][0], frame)
    assert worksheet.axis_calls == ["XYN"]
    assert adapter.status().dirty is True


def test_import_table_cleans_up_created_page_after_load_failure(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    frame = pd.DataFrame({"Time": [0], "Force": [1]})
    worksheet = FakeWorksheet("Book1")
    worksheet.from_df_error = RuntimeError("load failed")
    origin_api.created_worksheets.append(worksheet)

    def return_failing_sheet(kind: str, lname: str = "") -> FakeWorksheet:
        assert kind == "w"
        return worksheet

    origin_api.new_sheet = return_failing_sheet

    with pytest.raises(OriginMCPError) as caught:
        adapter.import_table(frame, "Requested book", "Requested sheet")

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert worksheet.book.destroy_calls == 1


def test_import_table_maps_com_error_and_cleans_up_created_page(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    worksheet.from_df_error = pywintypes.com_error(
        -2147467259,
        "load failed",
        None,
        None,
    )
    origin_api.created_worksheets.append(worksheet)
    origin_api.new_sheet = lambda kind, lname="": worksheet

    with pytest.raises(OriginMCPError) as caught:
        adapter.import_table(
            pd.DataFrame({"Time": [0], "Force": [1]}),
            "Requested book",
            "Requested sheet",
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert worksheet.book.destroy_calls == 1


def test_import_table_reports_com_error_during_failed_import_cleanup(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    worksheet.from_df_error = RuntimeError("load failed")
    worksheet.book.destroy_error = pywintypes.com_error(
        -2147467259,
        "cleanup failed",
        None,
        None,
    )
    origin_api.created_worksheets.append(worksheet)
    origin_api.new_sheet = lambda kind, lname="": worksheet

    with pytest.raises(OriginMCPError) as caught:
        adapter.import_table(
            pd.DataFrame({"Time": [0], "Force": [1]}),
            "Requested book",
            "Requested sheet",
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert "cleanup also failed" in caught.value.message
    assert worksheet.book.destroy_calls == 1


def test_import_table_destroys_created_worksheet_when_get_book_fails(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    created = FakeWorksheet("Book1")
    unrelated = FakeWorksheet("Book2")
    get_book_error = pywintypes.com_error(
        -2147467259,
        "get book failed",
        None,
        None,
    )
    created.get_book_error = get_book_error
    origin_api.created_worksheets.extend((unrelated, created))
    origin_api.new_sheet = lambda kind, lname="": created

    with pytest.raises(OriginMCPError) as caught:
        adapter.import_table(
            pd.DataFrame({"Time": [0], "Force": [1]}),
            "Requested book",
            "Requested sheet",
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert caught.value.__cause__ is get_book_error
    assert created.destroy_calls == 1
    assert created.book.destroy_calls == 0
    assert unrelated.destroy_calls == 0
    assert unrelated.book.destroy_calls == 0


def test_get_book_error_remains_primary_when_worksheet_cleanup_fails(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    created = FakeWorksheet("Book1")
    get_book_error = pywintypes.com_error(
        -2147467259,
        "get book failed",
        None,
        None,
    )
    created.get_book_error = get_book_error
    created.destroy_error = pywintypes.com_error(
        -2147467259,
        "worksheet cleanup failed",
        None,
        None,
    )
    origin_api.new_sheet = lambda kind, lname="": created

    with pytest.raises(OriginMCPError) as caught:
        adapter.import_table(
            pd.DataFrame({"Time": [0]}),
            "Requested book",
            "Requested sheet",
        )

    assert caught.value.__cause__ is get_book_error
    assert "get book failed" in caught.value.message
    assert "cleanup also failed" in caught.value.message
    assert "worksheet cleanup failed" in caught.value.message
    assert created.destroy_calls == 1


def test_plot_mapping_matches_origin_plot_type_ids_and_templates() -> None:
    assert OriginProAdapter.PLOT_SPECS == {
        PlotType.LINE: ("line", 200),
        PlotType.SCATTER: ("scatter", 201),
        PlotType.LINE_SYMBOL: ("linesymb", 202),
        PlotType.COLUMN: ("column", 203),
        PlotType.AREA: ("area", 204),
        PlotType.HISTOGRAM: ("hist", 219),
        PlotType.BOX: ("box", 206),
        PlotType.MULTI_CURVE: ("line", 200),
    }


def test_sheet_columns_uses_exact_registered_short_name(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    origin_api.worksheets["SourceSheet"] = worksheet

    columns = adapter.sheet_columns("SourceSheet")

    assert columns == ["Time", "Force", "Aux"]
    assert origin_api.find_sheet_calls == [("w", "SourceSheet")]


def test_sheet_access_uses_book_qualified_origin_range(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    worksheet.labels = ["X", "Y"]
    worksheet.values = {"X": [0, 1], "Y": [1, 3]}
    origin_api.worksheets["[Book1]Data"] = worksheet

    assert adapter.sheet_columns("Data", book_name="Book1") == ["X", "Y"]
    adapter.create_plot(
        "Data",
        PlotType.LINE,
        "X",
        ["Y"],
        None,
        book_name="Book1",
    )
    inspected = adapter.inspect_graph("Graph1")

    assert origin_api.find_sheet_calls == [
        ("w", "[Book1]Data"),
        ("w", "[Book1]Data"),
        ("w", "[Book1]Data"),
    ]
    assert inspected.layers[0].plots[0].book_name == "Book1"


@pytest.mark.parametrize(
    ("plot_type", "x", "y", "template", "plot_code"),
    [
        (PlotType.LINE, "Time", ["Force"], "line", 200),
        (PlotType.SCATTER, "Time", ["Force"], "scatter", 201),
        (PlotType.LINE_SYMBOL, "Time", ["Force"], "linesymb", 202),
        (PlotType.COLUMN, "Time", ["Force"], "column", 203),
        (PlotType.AREA, "Time", ["Force"], "area", 204),
        (PlotType.HISTOGRAM, None, ["Force"], "hist", 219),
        (PlotType.BOX, None, ["Force"], "box", 206),
        (PlotType.MULTI_CURVE, "Time", ["Force", "Aux"], "line", 200),
    ],
)
def test_create_plot_uses_exact_sheet_new_graph_and_first_layer(
    origin_api: FakeOriginProAPI,
    plot_type: PlotType,
    x: str | None,
    y: list[str],
    template: str,
    plot_code: int,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    origin_api.worksheets["SourceSheet"] = worksheet

    created = adapter.create_plot(
        "SourceSheet",
        plot_type,
        x,
        y,
        "Force chart",
    )

    graph = origin_api.created_graphs[0]
    assert origin_api.find_sheet_calls == [("w", "SourceSheet")]
    assert origin_api.new_graph_calls == [template]
    assert graph.layer.add_plot_calls == [
        ({
            "worksheet": worksheet,
            "coly": column,
            "type": plot_code,
        } | ({"colx": x} if x is not None else {}))
        for column in y
    ]
    assert graph.layer.rescale_calls == 1
    assert graph.lname_set_calls == ["Force chart"]
    assert created.graph_name == "Graph1"
    assert created.layer_name == "Layer1"
    assert created.plot_names == [f"Plot{index}" for index in range(1, len(y) + 1)]
    assert adapter.status().dirty is True


def test_create_plot_does_not_set_title_when_omitted(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    origin_api.worksheets["SourceSheet"] = FakeWorksheet("Book1")

    adapter.create_plot(
        "SourceSheet",
        PlotType.LINE,
        "Time",
        ["Force"],
        None,
    )

    assert origin_api.created_graphs[0].lname_set_calls == []


def test_create_plot_destroys_only_new_graph_and_preserves_primary_error(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    origin_api.worksheets["SourceSheet"] = FakeWorksheet("Book1")
    unrelated = FakeGraph("Unrelated")
    created = FakeGraph("Graph1")
    primary = pywintypes.com_error(-2147467259, "add plot failed", None, None)
    cleanup = pywintypes.com_error(-2147467259, "destroy failed", None, None)
    created.layer.add_plot_error = primary
    created.destroy_error = cleanup

    def return_failing_graph(*, template: str) -> FakeGraph:
        assert template == "line"
        origin_api.created_graphs.append(created)
        return created

    origin_api.new_graph = return_failing_graph

    with pytest.raises(OriginMCPError) as caught:
        adapter.create_plot(
            "SourceSheet",
            PlotType.LINE,
            "Time",
            ["Force"],
            None,
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert caught.value.__cause__ is primary
    assert "add plot failed" in caught.value.message
    assert "cleanup also failed" in caught.value.message
    assert "destroy failed" in caught.value.message
    assert created.destroy_calls == 1
    assert unrelated.destroy_calls == 0


def test_create_plot_missing_exact_source_sheet_is_stable_object_error(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)

    with pytest.raises(OriginMCPError) as caught:
        adapter.create_plot(
            "DeletedSheet",
            PlotType.LINE,
            "Time",
            ["Force"],
            None,
        )

    assert caught.value.code is ErrorCode.OBJECT_NOT_FOUND
    assert origin_api.find_sheet_calls == [("w", "DeletedSheet")]
    assert origin_api.new_graph_calls == []


def test_inspect_graph_reads_live_structure_axes_styles_and_source_values(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    worksheet.labels = ["X", "Y"]
    worksheet.values = {"X": [0, 1, 2], "Y": [1, None, 5]}
    origin_api.worksheets["SourceSheet"] = worksheet
    adapter.create_plot(
        "SourceSheet",
        PlotType.LINE,
        "X",
        ["Y"],
        None,
    )

    inspected = adapter.inspect_graph("Graph1")

    assert origin_api.find_graph_calls == ["Graph1"]
    assert origin_api.find_sheet_calls == [
        ("w", "SourceSheet"),
        ("w", "SourceSheet"),
    ]
    assert inspected.graph_name == "Graph1"
    assert len(inspected.layers) == 1
    layer = inspected.layers[0]
    assert layer.layer_name == "Layer1"
    assert layer.x_axis.limits == (0.0, 2.0, 1.0)
    assert layer.x_axis.scale == 1
    assert layer.y_axis.limits == (1.0, 5.0, 2.0)
    assert layer.y_axis.scale == 1
    assert len(layer.plots) == 1
    plot = layer.plots[0]
    assert plot.plot_name == "Plot1"
    assert (plot.sheet_name, plot.x, plot.y) == ("SourceSheet", "X", "Y")
    assert plot.y_values == [1, None, 5]
    assert plot.style.color == (12, 34, 56)
    assert plot.style.symbol_kind == 4
    assert plot.style.symbol_size == 7.5
    assert plot.style.transparency == 15.0


def test_inspect_graph_missing_exact_graph_is_stable_object_error(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)

    with pytest.raises(OriginMCPError) as caught:
        adapter.inspect_graph("DeletedGraph")

    assert caught.value.code is ErrorCode.OBJECT_NOT_FOUND
    assert origin_api.find_graph_calls == ["DeletedGraph"]


def test_inspect_graph_live_graph_without_recorded_binding_is_origin_error(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    origin_api.graphs["Graph1"] = FakeGraph("Graph1")

    with pytest.raises(OriginMCPError) as caught:
        adapter.inspect_graph("Graph1")

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert "recorded binding" in caught.value.message


@pytest.mark.parametrize("failing_field", ["axis", "style"])
def test_inspect_graph_maps_live_axis_or_style_read_failure_to_origin_error(
    origin_api: FakeOriginProAPI,
    failing_field: str,
) -> None:
    class FailingAxis:
        scale = 1

        @property
        def limits(self):
            raise ValueError("bad live axis value")

    class FailingColor:
        def __iter__(self):
            raise ValueError("bad live style value")

    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    worksheet.labels = ["X", "Y"]
    worksheet.values = {"X": [0], "Y": [1]}
    origin_api.worksheets["SourceSheet"] = worksheet
    adapter.create_plot("SourceSheet", PlotType.LINE, "X", ["Y"], None)
    graph = origin_api.graphs["Graph1"]
    if failing_field == "axis":
        graph.layer.axes["x"] = FailingAxis()
    else:
        graph.layer.plots[0].color = FailingColor()

    with pytest.raises(OriginMCPError) as caught:
        adapter.inspect_graph("Graph1")

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert f"bad live {failing_field} value" in caught.value.message


@pytest.mark.parametrize("field", ["axis_scale", "symbol_kind"])
@pytest.mark.parametrize("value", [float("nan"), float("inf")])
def test_inspect_graph_maps_non_finite_integer_like_live_values_to_origin_error(
    origin_api: FakeOriginProAPI,
    field: str,
    value: float,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    worksheet.labels = ["X", "Y"]
    worksheet.values = {"X": [0], "Y": [1]}
    origin_api.worksheets["SourceSheet"] = worksheet
    adapter.create_plot("SourceSheet", PlotType.LINE, "X", ["Y"], None)
    graph = origin_api.graphs["Graph1"]
    if field == "axis_scale":
        graph.layer.axes["x"].scale = value
    else:
        graph.layer.plots[0].symbol_kind = value

    with pytest.raises(OriginMCPError) as caught:
        adapter.inspect_graph("Graph1")

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert "inspect graph" in caught.value.message


@pytest.mark.parametrize(
    "color",
    [
        (1, 2),
        (1, True, 3),
        (1, 2.5, 3),
        (1, -1, 3),
        (1, 256, 3),
    ],
)
def test_inspect_graph_rejects_malformed_live_rgb_color(
    origin_api: FakeOriginProAPI,
    color: tuple[object, ...],
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    worksheet.labels = ["X", "Y"]
    worksheet.values = {"X": [0], "Y": [1]}
    origin_api.worksheets["SourceSheet"] = worksheet
    adapter.create_plot("SourceSheet", PlotType.LINE, "X", ["Y"], None)
    origin_api.graphs["Graph1"].layer.plots[0].color = color

    with pytest.raises(OriginMCPError) as caught:
        adapter.inspect_graph("Graph1")

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert "invalid plot color" in caught.value.message
