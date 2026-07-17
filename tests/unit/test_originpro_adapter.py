from __future__ import annotations

from pathlib import Path
import math

import pandas as pd
import pytest
import pywintypes

from origin_mcp.adapters import originpro as originpro_module
from origin_mcp.adapters.originpro import OriginProAdapter
from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import PlotType, SmoothMethod


class FakeOriginProAPI:
    def __init__(self) -> None:
        self.po = self
        self.modified = False
        self.exit_calls = 0
        self.exit_error: RuntimeError | None = None
        self.probe_error: RuntimeError | None = None
        self.saved_paths: list[str] = []
        self.save_result = True
        self.save_writes_output = True
        self.save_output = b"fake Origin project"
        self.show_calls: list[bool] = []
        self.show_error: BaseException | None = None
        self.created_worksheets: list[FakeWorksheet] = []
        self.new_sheet_error: RuntimeError | None = None
        self.new_sheet_calls: list[tuple[str, str]] = []
        self.worksheets: dict[str, FakeWorksheet] = {}
        self.find_sheet_calls: list[tuple[str, str]] = []
        self.created_graphs: list[FakeGraph] = []
        self.new_graph_calls: list[str] = []
        self.new_graph_error: BaseException | None = None
        self.pages_error: BaseException | None = None
        self.pages_errors: list[BaseException | None] = []
        self.pages_results: list[list[FakeGraph] | None] = []
        self.graphs: dict[str, FakeGraph] = {}
        self.find_graph_calls: list[str] = []
        self.lt_int_calls: list[str] = []
        self.lt_exec_calls: list[str] = []
        self.lt_exec_handler = None
        self.ocolor_calls: list[str] = []
        self.lt_set_str_calls: list[tuple[str, str]] = []
        self.public_lt_set_str_calls: list[tuple[str, str]] = []
        self.lt_strings: dict[str, str] = {}
        self.lt_set_str_cleanup_error: BaseException | None = None
        self.lt_vars: dict[str, float] = {}
        self.lt_set_var_calls: list[tuple[str, float]] = []
        self.lt_set_var_cleanup_error: BaseException | None = None

    def set_show(self, visible: bool) -> None:
        self.show_calls.append(visible)
        if self.show_error is not None:
            raise self.show_error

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

    def lt_exec(self, command: str) -> bool:
        self.lt_exec_calls.append(command)
        if self.lt_exec_handler is not None:
            self.lt_exec_handler(command)
        return True

    def GetIsModified(self) -> bool:
        return self.modified

    def save(self, path: str) -> bool:
        self.saved_paths.append(path)
        if self.save_result:
            if self.save_writes_output:
                Path(path).write_bytes(self.save_output)
            self.modified = False
        return self.save_result

    def set_lt_str(self, name: str, value: str) -> bool:
        self.public_lt_set_str_calls.append((name, value))
        return self.LT_set_str(name, value)

    def LT_set_str(self, name: str, value: str) -> bool:
        self.lt_set_str_calls.append((name, value))
        if value == "" and self.lt_set_str_cleanup_error is not None:
            raise self.lt_set_str_cleanup_error
        self.lt_strings[name] = value
        return True

    def LT_set_var(self, name: str, value: float) -> bool:
        self.lt_set_var_calls.append((name, value))
        self.lt_vars[name] = value
        return True

    def set_lt_var(self, name: str, value: float) -> bool:
        if (
            value == 0
            and len(self.lt_set_var_calls) >= 5
            and self.lt_set_var_cleanup_error is not None
        ):
            raise self.lt_set_var_cleanup_error
        return self.LT_set_var(name, value)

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
        worksheet = self.worksheets.get(name)
        requested_sheet = name.split("]", 1)[-1]
        if (
            worksheet is not None
            and worksheet.name == "Sheet1"
            and requested_sheet != "Sheet1"
        ):
            worksheet.name = requested_sheet
        return worksheet

    def new_graph(self, lname: str = "", *, template: str):
        if self.new_graph_error is not None:
            raise self.new_graph_error
        self.new_graph_calls.append(template)
        graph = FakeGraph(f"Graph{len(self.created_graphs) + 1}")
        if lname:
            graph.lname = lname
        self.created_graphs.append(graph)
        self.graphs[graph.name] = graph
        return graph

    def pages(self, kind: str):
        assert kind == "g"
        if self.pages_errors:
            error = self.pages_errors.pop(0)
            if error is not None:
                raise error
        if self.pages_results:
            result = self.pages_results.pop(0)
            if result is not None:
                return iter(result)
        if self.pages_error is not None:
            raise self.pages_error
        return iter(self.graphs.values())

    def find_graph(self, name: str):
        self.find_graph_calls.append(name)
        return self.graphs.get(name)

    def lt_int(self, expression: str) -> int:
        self.lt_int_calls.append(expression)
        return {
            "font(Arial)": 101,
            "font(Times New Roman)": 102,
            "font(Calibri)": 103,
        }[expression]

    def ocolor(self, color: str) -> int:
        self.ocolor_calls.append(color)
        return 777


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
        self.activate_calls = 0
        self.lt_execute_calls: list[str] = []
        self.lt_execute_error: BaseException | None = None
        self.smooth_output: list[object] = [1.0, 2.0, 3.0]
        self.smooth_output_label: str | None = None
        self.set_label_error: BaseException | None = None
        self.activate_error: BaseException | None = None
        self.del_col_error: BaseException | None = None
        self.get_labels_error: BaseException | None = None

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
        if self.get_labels_error is not None:
            raise self.get_labels_error
        assert kind == "L"
        return list(self.labels)

    def to_list(self, column: str) -> list[object]:
        label = self.labels[column] if isinstance(column, int) else column
        return list(self.values[label])

    @property
    def cols(self) -> int:
        return len(self.labels)

    @cols.setter
    def cols(self, value: int) -> None:
        while len(self.labels) < value:
            self.labels.append("")

    def set_label(self, column: int, value: str, type: str = "L") -> None:
        if self.set_label_error is not None:
            raise self.set_label_error
        assert type == "L"
        previous = self.labels[column]
        self.labels[column] = value
        if previous in self.values:
            self.values[value] = self.values.pop(previous)

    def activate(self) -> None:
        if self.activate_error is not None:
            raise self.activate_error
        self.activate_calls += 1

    def lt_exec(self, command: str) -> None:
        self.lt_execute_calls.append(command)
        if self.lt_execute_error is not None:
            raise self.lt_execute_error
        if self.smooth_output_label is not None:
            self.labels[-1] = self.smooth_output_label
        self.values[self.labels[-1]] = list(self.smooth_output)

    def del_col(self, column: int) -> None:
        if self.del_col_error is not None:
            raise self.del_col_error
        label = self.labels.pop(column)
        self.values.pop(label, None)


class FakePlot:
    def __init__(self, name: str) -> None:
        self.name = name
        self.color = (12, 34, 56)
        self.symbol_kind = 4
        self.symbol_size = 7.5
        self.transparency = 15.0
        self.set_cmd_calls: list[str] = []
        self.set_cmd_error: BaseException | None = None

    def set_cmd(self, *args: str) -> None:
        self.set_cmd_calls.extend(args)
        if self.set_cmd_error is not None:
            raise self.set_cmd_error


class FakeAxis:
    def __init__(self, limits: tuple[float, float, float], scale: int) -> None:
        self.limits = limits
        self.scale = scale
        self.set_limits_calls: list[dict[str, float]] = []

    def set_limits(self, **kwargs: float) -> None:
        self.set_limits_calls.append(dict(kwargs))
        begin, end, step = self.limits
        self.limits = (
            kwargs.get("begin", begin),
            kwargs.get("end", end),
            kwargs.get("step", step),
        )


class FakeLabel:
    def __init__(self, text: str = "") -> None:
        self.text = text
        self.show = True
        self.float_properties: dict[str, float] = {}
        self.int_properties: dict[str, int] = {}

    def set_float(self, name: str, value: float) -> None:
        self.float_properties[name] = value

    def set_int(self, name: str, value: int) -> None:
        self.int_properties[name] = value


class FakeGraphLayer:
    def __init__(self, name: str = "Layer1") -> None:
        self.name = name
        self.add_plot_calls: list[dict[str, object]] = []
        self.add_plot_error: BaseException | None = None
        self.rescale_calls = 0
        self.rescale_error: BaseException | None = None
        self.plots: list[FakePlot] = []
        self.axes = {
            "x": FakeAxis((0.0, 2.0, 1.0), 1),
            "y": FakeAxis((1.0, 5.0, 2.0), 1),
        }
        self.int_properties: dict[str, int] = {}
        self.float_properties: dict[str, float] = {}
        self.plot_factory = lambda name: FakePlot(name)
        self.add_plot_returns_none = False
        self.plot_list_error: BaseException | None = None
        self.labels = {
            "xb": FakeLabel("X"),
            "yl": FakeLabel("Y"),
            "legend": FakeLabel("Legend"),
        }

    def add_plot(self, worksheet, *, coly, type="?", **kwargs):
        self.add_plot_calls.append(
            {"worksheet": worksheet, "coly": coly, "type": type, **kwargs}
        )
        if self.add_plot_error is not None:
            raise self.add_plot_error
        if self.add_plot_returns_none:
            return None
        plot = self.plot_factory(f"Plot{len(self.add_plot_calls)}")
        self.plots.append(plot)
        return plot

    def rescale(self) -> None:
        if self.rescale_error is not None:
            raise self.rescale_error
        self.rescale_calls += 1

    def plot_list(self) -> list[FakePlot]:
        if self.plot_list_error is not None:
            raise self.plot_list_error
        return list(self.plots)

    def axis(self, name: str) -> FakeAxis:
        return self.axes[name]

    def label(self, name: str) -> FakeLabel | None:
        return self.labels.get(name.lower())

    def set_int(self, name: str, value: int) -> None:
        self.int_properties[name] = value

    def set_float(self, name: str, value: float) -> None:
        self.float_properties[name] = value

    def remove_plot(self, plot: FakePlot) -> None:
        self.plots.remove(plot)


class FakeGraph:
    def __init__(self, name: str, layers: list[FakeGraphLayer] | None = None) -> None:
        self.name = name
        self.layers = [FakeGraphLayer()] if layers is None else layers
        self.layer = self.layers[0] if self.layers else None
        self.destroy_calls = 0
        self.destroy_error: BaseException | None = None
        self.lname_set_calls: list[str] = []
        self._lname = ""
        self.obj = self
        self.width_calls: list[float] = []
        self.height_calls: list[float] = []
        self.activate_calls = 0
        self.lt_execute_calls: list[str] = []
        self.lt_execute_error: BaseException | None = None
        self.save_fig_calls: list[dict[str, object]] = []
        self.save_fig_result: str | None = None
        self.save_fig_error: BaseException | None = None

    def __getitem__(self, index: int) -> FakeGraphLayer:
        return self.layers[index]

    def __iter__(self):
        yield from self.layers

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

    def activate(self) -> None:
        self.activate_calls += 1

    def LT_execute(self, command: str) -> None:
        self.lt_execute_calls.append(command)
        if self.lt_execute_error is not None:
            raise self.lt_execute_error

    def save_fig(self, path: str, **kwargs: object) -> str:
        self.save_fig_calls.append({"path": path, **kwargs})
        if self.save_fig_error is not None:
            raise self.save_fig_error
        result = path if self.save_fig_result is None else self.save_fig_result
        if result:
            Path(result).write_bytes(b"fake figure")
        return result

    def SetWidth(self, value: float) -> None:
        self.width_calls.append(value)

    def SetHeight(self, value: float) -> None:
        self.height_calls.append(value)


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


@pytest.mark.parametrize("cleanup_error", [None, RuntimeError("exit failed")])
def test_start_failure_includes_actionable_origin_guidance(
    origin_api: FakeOriginProAPI,
    cleanup_error: RuntimeError | None,
) -> None:
    adapter = OriginProAdapter()
    startup_error = pywintypes.com_error(-1, "startup failed", None, None)
    origin_api.show_error = startup_error
    origin_api.exit_error = cleanup_error

    with pytest.raises(OriginMCPError) as caught:
        adapter.start(visible=False)

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert caught.value.__cause__ is startup_error
    if cleanup_error is None:
        assert "startup failed" in caught.value.message
    else:
        assert "exit failed" in caught.value.message
    for fragment in ("installed", "licensed", "first-run", "64-bit"):
        assert fragment in caught.value.message


def test_save_graph_template_uses_fixed_command_private_strings_and_exact_output(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    graph = FakeGraph("Graph1")
    origin_api.graphs[graph.name] = graph
    target = (tmp_path / "stage ; 模板 ' quoted.otpu").resolve()

    def save_template(command: str) -> None:
        graph.lt_execute_calls.append(command)
        output = Path(origin_api.lt_strings[OriginProAdapter._TEMPLATE_DIR_VARIABLE])
        output /= origin_api.lt_strings[OriginProAdapter._TEMPLATE_STEM_VARIABLE] + ".otpu"
        output.write_bytes(b"OTPU-template")

    origin_api.lt_exec_handler = save_template
    result = adapter.save_graph_template("Graph1", target)

    assert result.graph_name == "Graph1"
    assert result.path == target
    assert adapter.status().dirty is False
    assert graph.activate_calls == 1
    assert graph.lt_execute_calls == [
        "template_saveas filepath:=__MCP_TEMPLATE_DIR$ "
        "template:=__MCP_TEMPLATE_STEM$ ftype:=0 emf:=0 bmp:=0 "
        "asksave:=0 loadsys:=0;"
    ]
    assert str(target.parent) not in graph.lt_execute_calls[0]
    assert target.stem not in graph.lt_execute_calls[0]
    assert origin_api.lt_set_str_calls == [
        (OriginProAdapter._TEMPLATE_DIR_VARIABLE, str(target.parent)),
        (OriginProAdapter._TEMPLATE_STEM_VARIABLE, target.stem),
        (OriginProAdapter._TEMPLATE_STEM_VARIABLE, ""),
        (OriginProAdapter._TEMPLATE_DIR_VARIABLE, ""),
    ]
    assert origin_api.public_lt_set_str_calls == origin_api.lt_set_str_calls
    assert not target.with_suffix(".emf").exists()
    assert not target.with_suffix(".bmp").exists()


def test_save_graph_template_uses_module_labtalk_for_real_gpage_surface(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    graph = FakeGraph("Graph1")
    origin_api.graphs[graph.name] = graph
    target = (tmp_path / "real-gpage.otpu").resolve()

    def save_template(command: str) -> None:
        target.write_bytes(b"OTPU-template")

    origin_api.lt_exec_handler = save_template
    graph.LT_execute = None

    result = adapter.save_graph_template("Graph1", target)

    assert result.path == target
    assert origin_api.lt_exec_calls == [OriginProAdapter._TEMPLATE_SAVE_COMMAND]


def test_save_graph_template_failure_cleans_exact_output_and_private_variables(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    graph = FakeGraph("Graph1")
    origin_api.graphs[graph.name] = graph
    target = (tmp_path / "stage.otpu").resolve()
    primary = RuntimeError("template save defect")

    def fail_after_write(command: str) -> None:
        graph.lt_execute_calls.append(command)
        target.write_bytes(b"partial")
        raise primary

    origin_api.lt_exec_handler = fail_after_write
    with pytest.raises(OriginMCPError) as caught:
        adapter.save_graph_template("Graph1", target)

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert caught.value.__cause__ is primary
    assert not target.exists()
    assert origin_api.lt_strings[OriginProAdapter._TEMPLATE_DIR_VARIABLE] == ""
    assert origin_api.lt_strings[OriginProAdapter._TEMPLATE_STEM_VARIABLE] == ""


def test_save_graph_template_cleanup_failure_is_not_reported_as_success(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    graph = FakeGraph("Graph1")
    origin_api.graphs[graph.name] = graph
    target = (tmp_path / "stage.otpu").resolve()

    def save_template(command: str) -> None:
        graph.lt_execute_calls.append(command)
        target.write_bytes(b"OTPU-template")
        origin_api.lt_set_str_cleanup_error = RuntimeError("clear failed")

    origin_api.lt_exec_handler = save_template
    with pytest.raises(OriginMCPError) as caught:
        adapter.save_graph_template("Graph1", target)

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert "clear failed" in caught.value.message
    assert not target.exists()


@pytest.mark.parametrize("failure_stage", ["command_success", "command_failure", "verification_failure"])
def test_save_graph_template_cleans_exact_new_preview_output(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
    failure_stage: str,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    graph = FakeGraph("Graph1")
    origin_api.graphs[graph.name] = graph
    target = (tmp_path / "stage.otpu").resolve()

    def save_with_preview(command: str) -> None:
        graph.lt_execute_calls.append(command)
        target.write_bytes(
            b"" if failure_stage == "verification_failure" else b"OTPU-template"
        )
        target.with_suffix(".emf").write_bytes(b"preview")
        if failure_stage == "command_failure":
            raise RuntimeError("command failed after preview")

    origin_api.lt_exec_handler = save_with_preview
    with pytest.raises(OriginMCPError) as caught:
        adapter.save_graph_template("Graph1", target)

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert not target.exists()
    assert not target.with_suffix(".emf").exists()


def test_save_graph_template_command_failure_restores_modified_preview_sentinel(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    graph = FakeGraph("Graph1")
    origin_api.graphs[graph.name] = graph
    target = (tmp_path / "stage.otpu").resolve()
    sentinel = target.with_suffix(".bmp")
    sentinel.write_bytes(b"original-sentinel")

    def fail_after_mutation(command: str) -> None:
        target.write_bytes(b"partial")
        sentinel.write_bytes(b"mutated")
        raise RuntimeError("command failed")

    origin_api.lt_exec_handler = fail_after_mutation
    with pytest.raises(OriginMCPError) as caught:
        adapter.save_graph_template("Graph1", target)

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert sentinel.read_bytes() == b"original-sentinel"
    assert not target.exists()


@pytest.mark.parametrize("fail", [False, True])
def test_save_graph_template_preserves_preexisting_preview_sentinels(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
    fail: bool,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    graph = FakeGraph("Graph1")
    origin_api.graphs[graph.name] = graph
    target = (tmp_path / "stage.otpu").resolve()
    emf = target.with_suffix(".emf")
    bmp = target.with_suffix(".bmp")
    emf.write_bytes(b"existing-emf-sentinel")
    bmp.write_bytes(b"existing-bmp-sentinel")

    def save_template(command: str) -> None:
        graph.lt_execute_calls.append(command)
        target.write_bytes(b"partial" if fail else b"OTPU-template")
        if fail:
            raise RuntimeError("save failed")

    origin_api.lt_exec_handler = save_template
    if fail:
        with pytest.raises(OriginMCPError):
            adapter.save_graph_template("Graph1", target)
        assert not target.exists()
    else:
        result = adapter.save_graph_template("Graph1", target)
        assert result.path == target
    assert emf.read_bytes() == b"existing-emf-sentinel"
    assert bmp.read_bytes() == b"existing-bmp-sentinel"


def test_save_graph_template_restores_modified_preview_sentinel(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    graph = FakeGraph("Graph1")
    origin_api.graphs[graph.name] = graph
    target = (tmp_path / "stage.otpu").resolve()
    emf = target.with_suffix(".emf")
    emf.write_bytes(b"sentinel")

    def mutate_preview(command: str) -> None:
        graph.lt_execute_calls.append(command)
        target.write_bytes(b"OTPU-template")
        emf.write_bytes(b"mutated")

    origin_api.lt_exec_handler = mutate_preview
    with pytest.raises(OriginMCPError) as caught:
        adapter.save_graph_template("Graph1", target)

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert emf.read_bytes() == b"sentinel"
    assert not target.exists()


def test_save_graph_template_labels_preview_restore_cleanup_accurately(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    graph = FakeGraph("Graph1")
    origin_api.graphs[graph.name] = graph
    target = (tmp_path / "stage.otpu").resolve()
    sentinel = target.with_suffix(".emf")
    sentinel.write_bytes(b"original")
    original_write_bytes = Path.write_bytes
    cleanup_started = False

    def fail_preview_restore(path: Path, data: bytes) -> int:
        if path == sentinel and data == b"original":
            raise OSError("preview restore failed")
        return original_write_bytes(path, data)

    def clear_variables_then_mutate_preview(name: str, value: str) -> bool:
        nonlocal cleanup_started
        origin_api.lt_set_str_calls.append((name, value))
        origin_api.lt_strings[name] = value
        if value == "" and not cleanup_started:
            cleanup_started = True
            original_write_bytes(sentinel, b"mutated")
            monkeypatch.setattr(Path, "write_bytes", fail_preview_restore)
        return True

    origin_api.set_lt_str = clear_variables_then_mutate_preview
    origin_api.lt_exec_handler = lambda command: original_write_bytes(
        target, b"OTPU-template"
    )

    with pytest.raises(OriginMCPError) as caught:
        adapter.save_graph_template("Graph1", target)

    assert "Origin template preview cleanup failed" in caught.value.message
    assert "template variable cleanup failed" not in caught.value.message
    assert "preview restore failed" in caught.value.message
    assert not target.exists()


@pytest.mark.parametrize("kind", ["preexisting", "directory", "empty"])
def test_save_graph_template_rejects_non_owned_target_entry(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
    kind: str,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    graph = FakeGraph("Graph1")
    origin_api.graphs[graph.name] = graph
    target = (tmp_path / "stage.otpu").resolve()
    if kind == "directory":
        target.mkdir()
    else:
        target.write_bytes(b"existing" if kind == "preexisting" else b"")

    with pytest.raises(OriginMCPError) as caught:
        adapter.save_graph_template("Graph1", target)

    assert caught.value.code is ErrorCode.INVALID_PARAMETER
    assert graph.activate_calls == 0
    if target.is_file():
        assert target.read_bytes() == (b"existing" if kind == "preexisting" else b"")


@pytest.mark.parametrize("mode", ["fuzzy", "defect"])
def test_save_template_requires_exact_graph_lookup_and_maps_defects(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
    mode: str,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    target = (tmp_path / "stage.otpu").resolve()
    primary = KeyError("graph lookup defect")
    if mode == "fuzzy":
        origin_api.find_graph = lambda name: FakeGraph("OtherGraph")
    else:
        origin_api.find_graph = lambda name: (_ for _ in ()).throw(primary)

    with pytest.raises(OriginMCPError) as caught:
        adapter.save_graph_template("Graph1", target)

    assert caught.value.code is (
        ErrorCode.OBJECT_NOT_FOUND if mode == "fuzzy" else ErrorCode.ORIGIN_ERROR
    )
    if mode == "defect":
        assert caught.value.__cause__ is primary


@pytest.mark.parametrize("mismatch", ["sheet", "book"])
def test_create_template_rejects_fuzzy_worksheet_or_book_match(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
    mismatch: str,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("OtherBook" if mismatch == "book" else "Book1")
    worksheet.name = "OtherSheet" if mismatch == "sheet" else "Sheet1"
    origin_api.worksheets["[Book1]Sheet1"] = worksheet
    template = (tmp_path / "managed.otpu").resolve()
    template.write_bytes(b"OTPU")

    with pytest.raises(OriginMCPError) as caught:
        adapter.create_graph_from_template(
            template, "Book1", "Sheet1", "Time", ["Force"]
        )

    assert caught.value.code is ErrorCode.OBJECT_NOT_FOUND
    assert origin_api.new_graph_calls == []


def test_create_template_maps_unexpected_worksheet_lookup_with_cause(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    template = (tmp_path / "managed.otpu").resolve()
    template.write_bytes(b"OTPU")
    primary = KeyError("lookup defect")
    origin_api.find_sheet = lambda kind, name: (_ for _ in ()).throw(primary)

    with pytest.raises(OriginMCPError) as caught:
        adapter.create_graph_from_template(
            template, "Book1", "Sheet1", "Time", ["Force"]
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert caught.value.__cause__ is primary


def test_create_template_rejects_reused_preexisting_page_without_destroy(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    origin_api.worksheets["[Book1]Sheet1"] = worksheet
    template = (tmp_path / "managed.otpu").resolve()
    template.write_bytes(b"OTPU")
    existing = FakeGraph("Graph1")
    existing.lname = "Original long name"
    origin_api.graphs[existing.name] = existing
    def reuse_existing(lname: str = "", *, template: str):
        existing.lname = lname
        return existing

    origin_api.new_graph = reuse_existing
    adapter._graph_bindings["Graph1"] = originpro_module._GraphBinding("old", [])

    with pytest.raises(OriginMCPError) as caught:
        adapter.create_graph_from_template(
            template, "Book1", "Sheet1", "Time", ["Force"]
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert existing.destroy_calls == 0
    assert existing.lname == "Original long name"
    assert adapter._graph_bindings["Graph1"].layer_name == "old"


def test_create_template_distinct_wrapper_comparison_defect_never_owns_reused_page(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    origin_api.worksheets["[Book1]Sheet1"] = worksheet
    template = (tmp_path / "managed.otpu").resolve()
    template.write_bytes(b"OTPU")
    existing = FakeGraph("Graph1")
    existing.lname = "Exact prior long name"
    comparison_error = RuntimeError("identity comparison defect")

    class DefectiveHandle:
        def __eq__(self, other: object) -> bool:
            raise comparison_error

    class PageWrapper:
        def __init__(self) -> None:
            self.obj = DefectiveHandle()

        @property
        def name(self) -> str:
            return existing.name

        @property
        def lname(self) -> str:
            return existing.lname

        @lname.setter
        def lname(self, value: str) -> None:
            existing.lname = value

        def destroy(self) -> None:
            existing.destroy()

    before_wrapper = PageWrapper()
    returned_wrapper = PageWrapper()
    origin_api.graphs[existing.name] = before_wrapper

    def reuse(lname: str = "", *, template: str):
        returned_wrapper.lname = lname
        return returned_wrapper

    origin_api.new_graph = reuse
    adapter._graph_bindings["Graph1"] = originpro_module._GraphBinding("old", [])

    with pytest.raises(OriginMCPError) as caught:
        adapter.create_graph_from_template(
            template, "Book1", "Sheet1", "Time", ["Force"]
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert existing.destroy_calls == 0
    assert existing.lname == "Exact prior long name"
    assert adapter._graph_bindings["Graph1"].layer_name == "old"


def test_create_template_marker_restore_failure_is_secondary(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    origin_api.worksheets["[Book1]Sheet1"] = worksheet
    template = (tmp_path / "managed.otpu").resolve()
    template.write_bytes(b"OTPU")
    restore_error = RuntimeError("long-name restore failed")

    class RestoreFailGraph(FakeGraph):
        def __init__(self) -> None:
            self.fail_restore = False
            super().__init__("Graph1")

        @FakeGraph.lname.setter
        def lname(self, value: str) -> None:
            if self.fail_restore and value == "Original long name":
                raise restore_error
            FakeGraph.lname.fset(self, value)

    existing = RestoreFailGraph()
    existing.lname = "Original long name"
    existing.fail_restore = True
    origin_api.graphs[existing.name] = existing

    def reuse(lname: str = "", *, template: str):
        existing.lname = lname
        return existing

    origin_api.new_graph = reuse
    adapter._graph_bindings["Graph1"] = originpro_module._GraphBinding("old", [])

    with pytest.raises(OriginMCPError) as caught:
        adapter.create_graph_from_template(
            template, "Book1", "Sheet1", "Time", ["Force"]
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert "independently created graph candidate" in caught.value.message
    assert "cleanup also failed" in caught.value.message
    assert "long-name restore failed" in caught.value.message
    assert isinstance(caught.value.__cause__, OriginMCPError)
    assert existing.destroy_calls == 0
    assert adapter._graph_bindings["Graph1"].layer_name == "old"


def test_create_template_exact_reuse_restores_lname_before_marker_read(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    origin_api.worksheets["[Book1]Sheet1"] = worksheet
    template = (tmp_path / "managed.otpu").resolve()
    template.write_bytes(b"OTPU")
    existing = FakeGraph("Graph1")
    existing.lname = "Prior long name"
    origin_api.graphs[existing.name] = existing

    class MarkerReadFailWrapper:
        name = "Graph1"
        obj = object()

        @property
        def lname(self) -> str:
            raise RuntimeError("marker read defect")

        @lname.setter
        def lname(self, value: str) -> None:
            existing.lname = value

        def destroy(self) -> None:
            existing.destroy()

    returned = MarkerReadFailWrapper()

    def reuse(lname: str = "", *, template: str):
        returned.lname = lname
        return returned

    origin_api.new_graph = reuse

    with pytest.raises(OriginMCPError) as caught:
        adapter.create_graph_from_template(
            template, "Book1", "Sheet1", "Time", ["Force"]
        )

    assert "independently created graph candidate" in caught.value.message
    assert existing.lname == "Prior long name"
    assert existing.destroy_calls == 0


def test_create_template_preserves_stale_binding_on_new_name_collision(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    origin_api.worksheets["[Book1]Sheet1"] = worksheet
    template = (tmp_path / "managed.otpu").resolve()
    template.write_bytes(b"OTPU")
    adapter._graph_bindings["Graph1"] = originpro_module._GraphBinding("old", [])

    with pytest.raises(OriginMCPError) as caught:
        adapter.create_graph_from_template(
            template, "Book1", "Sheet1", "Time", ["Force"]
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert origin_api.created_graphs[0].destroy_calls == 1
    assert adapter._graph_bindings["Graph1"].layer_name == "old"


def test_create_template_accepts_distinct_wrappers_for_one_new_named_page(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    origin_api.worksheets["[Book1]Sheet1"] = worksheet
    template = (tmp_path / "managed.otpu").resolve()
    template.write_bytes(b"OTPU")
    graph = FakeGraph("Created")

    class PageProxy:
        name = "Created"
        lname = ""
        obj = object()

    def create(lname: str = "", *, template: str):
        graph.lname = lname
        return graph

    origin_api.new_graph = create
    origin_api.pages_results = [[], [PageProxy()]]

    result = adapter.create_graph_from_template(
        template, "Book1", "Sheet1", "Time", ["Force"]
    )

    assert result.graph_name == "Created"
    assert graph.destroy_calls == 0


@pytest.mark.parametrize("failure_stage", ["graph_name", "post_snapshot"])
def test_create_template_cleans_real_new_page_on_early_identity_failure(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
    failure_stage: str,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    origin_api.worksheets["[Book1]Sheet1"] = worksheet
    template = (tmp_path / "managed.otpu").resolve()
    template.write_bytes(b"OTPU")
    primary = RuntimeError(f"{failure_stage} defect")

    if failure_stage == "graph_name":
        class BadNameGraph(FakeGraph):
            @property
            def name(self):
                raise primary

            @name.setter
            def name(self, value):
                self._stored_name = value

        graph = BadNameGraph("Created")
    else:
        graph = FakeGraph("Created")

    def create(lname: str = "", *, template: str):
        graph.lname = lname
        origin_api.graphs["candidate"] = graph
        return graph

    origin_api.new_graph = create
    if failure_stage == "post_snapshot":
        origin_api.pages_errors = [None, primary]
    with pytest.raises(OriginMCPError) as caught:
        adapter.create_graph_from_template(
            template, "Book1", "Sheet1", "Time", ["Force"]
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert caught.value.__cause__ is primary
    assert graph.destroy_calls == 1


def test_create_template_early_candidate_proof_never_destroys_reused_page(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    origin_api.worksheets["[Book1]Sheet1"] = worksheet
    template = (tmp_path / "managed.otpu").resolve()
    template.write_bytes(b"OTPU")
    existing = FakeGraph("Graph1")
    origin_api.graphs[existing.name] = existing

    def reuse(lname: str = "", *, template: str):
        existing.lname = lname
        return existing

    origin_api.new_graph = reuse
    with pytest.raises(OriginMCPError):
        adapter.create_graph_from_template(
            template, "Book1", "Sheet1", "Time", ["Force"]
        )

    assert existing.destroy_calls == 0


@pytest.mark.parametrize("structure", ["zero", "multi", "placeholder"])
def test_create_template_rejects_incompatible_layer_or_placeholder_structure(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
    structure: str,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    origin_api.worksheets["[Book1]Sheet1"] = worksheet
    template = (tmp_path / "managed.otpu").resolve()
    template.write_bytes(b"OTPU")
    layers = [] if structure == "zero" else [FakeGraphLayer(), FakeGraphLayer()]
    if structure == "placeholder":
        layers = [FakeGraphLayer()]
        layers[0].plots.append(FakePlot("Placeholder"))
    graph = FakeGraph("Created", layers)

    def create(lname: str = "", *, template: str):
        graph.lname = lname
        origin_api.graphs[graph.name] = graph
        return graph

    origin_api.new_graph = create
    with pytest.raises(OriginMCPError) as caught:
        adapter.create_graph_from_template(
            template, "Book1", "Sheet1", "Time", ["Force"]
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert graph.destroy_calls == 1


@pytest.mark.parametrize("identity", ["duplicate", "empty", "none"])
def test_create_template_rejects_invalid_added_plot_identity(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
    identity: str,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    origin_api.worksheets["[Book1]Sheet1"] = worksheet
    template = (tmp_path / "managed.otpu").resolve()
    template.write_bytes(b"OTPU")
    graph = FakeGraph("Created")
    if identity == "duplicate":
        graph.layer.plot_factory = lambda name: FakePlot("Same")
    elif identity == "empty":
        graph.layer.plot_factory = lambda name: FakePlot("")
    else:
        graph.layer.add_plot_returns_none = True

    def create(lname: str = "", *, template: str):
        graph.lname = lname
        origin_api.graphs[graph.name] = graph
        return graph

    origin_api.new_graph = create
    with pytest.raises(OriginMCPError) as caught:
        adapter.create_graph_from_template(
            template, "Book1", "Sheet1", "Time", ["Force", "Aux"]
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert graph.destroy_calls == 1


def test_create_template_uses_template_auto_plot_type(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    origin_api.worksheets["[Book1]Sheet1"] = worksheet
    template = (tmp_path / "scatter-or-column.otpu").resolve()
    template.write_bytes(b"OTPU")

    adapter.create_graph_from_template(
        template, "Book1", "Sheet1", "Time", ["Force", "Aux"]
    )

    assert [call["type"] for call in origin_api.created_graphs[0].layer.add_plot_calls] == [
        "?", "?",
    ]


def test_create_template_accepts_distinct_plot_wrappers_with_same_name_order(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    origin_api.worksheets["[Book1]Sheet1"] = worksheet
    template = (tmp_path / "managed.otpu").resolve()
    template.write_bytes(b"OTPU")

    class DistinctWrapperLayer(FakeGraphLayer):
        def plot_list(self) -> list[FakePlot]:
            return [FakePlot(plot.name) for plot in self.plots]

    graph = FakeGraph("Created", [DistinctWrapperLayer()])

    def create(lname: str = "", *, template: str):
        graph.lname = lname
        origin_api.graphs[graph.name] = graph
        return graph

    origin_api.new_graph = create

    result = adapter.create_graph_from_template(
        template, "Book1", "Sheet1", "Time", ["Force", "Aux"]
    )

    assert result.plot_names == ["Plot1", "Plot2"]
    assert graph.destroy_calls == 0


@pytest.mark.parametrize("kind", ["missing", "empty", "directory"])
def test_create_template_rejects_unusable_otpu_entries(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
    kind: str,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    template = (tmp_path / "managed.otpu").resolve()
    if kind == "empty":
        template.write_bytes(b"")
    elif kind == "directory":
        template.mkdir()

    with pytest.raises(OriginMCPError) as caught:
        adapter.create_graph_from_template(
            template, "Book1", "Sheet1", "Time", ["Force"]
        )

    assert caught.value.code is ErrorCode.INVALID_PARAMETER
    assert origin_api.find_sheet_calls == []


def test_create_template_new_graph_defect_preserves_original_cause(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    origin_api.worksheets["[Book1]Sheet1"] = worksheet
    template = (tmp_path / "managed.otpu").resolve()
    template.write_bytes(b"OTPU")
    primary = KeyError("new graph defect")
    origin_api.new_graph_error = primary

    with pytest.raises(OriginMCPError) as caught:
        adapter.create_graph_from_template(
            template, "Book1", "Sheet1", "Time", ["Force"]
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert caught.value.__cause__ is primary


def test_create_template_rejects_new_graph_none_without_cleanup(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    origin_api.worksheets["[Book1]Sheet1"] = worksheet
    template = (tmp_path / "managed.otpu").resolve()
    template.write_bytes(b"OTPU")
    origin_api.new_graph = lambda lname="", *, template: None

    with pytest.raises(OriginMCPError) as caught:
        adapter.create_graph_from_template(
            template, "Book1", "Sheet1", "Time", ["Force"]
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert origin_api.graphs == {}


@pytest.mark.parametrize("operation", ["save", "create"])
def test_template_adapter_rejects_symbolic_link_otpu(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
    operation: str,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    real = tmp_path / "real.otpu"
    real.write_bytes(b"OTPU")
    link = tmp_path / "link.otpu"
    try:
        link.symlink_to(real)
    except OSError as exc:
        pytest.skip(f"symbolic links unavailable: {exc}")
    graph = FakeGraph("Graph1")
    origin_api.graphs[graph.name] = graph

    with pytest.raises(OriginMCPError) as caught:
        if operation == "save":
            adapter.save_graph_template("Graph1", link)
        else:
            adapter.create_graph_from_template(
                link, "Book1", "Sheet1", "Time", ["Force"]
            )

    assert caught.value.code is ErrorCode.INVALID_PARAMETER
    assert real.read_bytes() == b"OTPU"


def test_create_template_destroy_defect_is_secondary_to_primary(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    origin_api.worksheets["[Book1]Sheet1"] = worksheet
    template = (tmp_path / "managed.otpu").resolve()
    template.write_bytes(b"OTPU")
    graph = FakeGraph("Created")
    primary = KeyError("plot defect")
    cleanup = RuntimeError("destroy defect")
    graph.layer.add_plot_error = primary
    graph.destroy_error = cleanup

    def create(lname: str = "", *, template: str):
        graph.lname = lname
        origin_api.graphs[graph.name] = graph
        return graph

    origin_api.new_graph = create
    with pytest.raises(OriginMCPError) as caught:
        adapter.create_graph_from_template(
            template, "Book1", "Sheet1", "Time", ["Force"]
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert caught.value.__cause__ is primary
    assert "cleanup also failed" in caught.value.message
    assert "destroy defect" in caught.value.message


def test_create_template_cleanup_failure_chains_primary_domain_error(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    origin_api.worksheets["[Book1]Sheet1"] = worksheet
    template = (tmp_path / "managed.otpu").resolve()
    template.write_bytes(b"OTPU")
    layer = FakeGraphLayer()
    layer.plots.append(FakePlot("Placeholder"))
    graph = FakeGraph("Created", [layer])
    graph.destroy_error = RuntimeError("destroy defect")

    def create(lname: str = "", *, template: str):
        graph.lname = lname
        origin_api.graphs[graph.name] = graph
        return graph

    origin_api.new_graph = create
    with pytest.raises(OriginMCPError) as caught:
        adapter.create_graph_from_template(
            template, "Book1", "Sheet1", "Time", ["Force"]
        )

    assert "cleanup also failed" in caught.value.message
    assert isinstance(caught.value.__cause__, OriginMCPError)
    assert "placeholder plots" in caught.value.__cause__.message
    assert caught.value.__cause__.__traceback__ is not None


def test_create_graph_from_template_uses_exact_managed_path_and_numeric_columns(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book;危险")
    worksheet.name = "Sheet '数据"
    worksheet.labels = ["Time;run", "Force '一", "Aux 二"]
    origin_api.worksheets["[Book;危险]Sheet '数据"] = worksheet
    template = (tmp_path / "managed ; 模板.otpu").resolve()
    template.write_bytes(b"OTPU-template")

    result = adapter.create_graph_from_template(
        template, "Book;危险", "Sheet '数据", "Time;run", ["Force '一", "Aux 二"]
    )

    assert origin_api.new_graph_calls == [str(template)]
    assert result.graph_name == "Graph1"
    assert result.layer_name == "Layer1"
    assert result.plot_names == ["Plot1", "Plot2"]
    assert origin_api.created_graphs[0].lname == ""
    assert origin_api.created_graphs[0].layer.add_plot_calls == [
        {"worksheet": worksheet, "coly": 1, "type": "?", "colx": 0},
        {"worksheet": worksheet, "coly": 2, "type": "?", "colx": 0},
    ]
    assert origin_api.created_graphs[0].layer.rescale_calls == 1


@pytest.mark.parametrize("failure_stage", ["add_plot", "rescale", "plot_name"])
def test_create_graph_from_template_failure_destroys_only_exact_new_graph(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
    failure_stage: str,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    worksheet.name = "Sheet1"
    origin_api.worksheets["[Book1]Sheet1"] = worksheet
    template = (tmp_path / "managed.otpu").resolve()
    template.write_bytes(b"OTPU-template")
    unrelated = FakeGraph("Unrelated")
    graph = FakeGraph("Created")
    primary = RuntimeError(f"{failure_stage} defect")
    if failure_stage == "add_plot":
        graph.layer.add_plot_error = primary
    elif failure_stage == "rescale":
        graph.layer.rescale_error = primary
    else:
        class BadNamePlot(FakePlot):
            @property
            def name(self):
                raise primary

            @name.setter
            def name(self, value):
                pass
        graph.layer.plot_factory = lambda name: BadNamePlot(name)
    def return_failing_graph(lname: str = "", *, template: str):
        graph.lname = lname
        origin_api.graphs[graph.name] = graph
        return graph

    origin_api.new_graph = return_failing_graph

    with pytest.raises(OriginMCPError) as caught:
        adapter.create_graph_from_template(
            template, "Book1", "Sheet1", "Time", ["Force"]
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert caught.value.__cause__ is primary
    assert graph.destroy_calls == 1
    assert unrelated.destroy_calls == 0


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


def test_failed_save_does_not_clear_dirty_state(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    adapter._mark_dirty()
    origin_api.save_result = False

    with pytest.raises(OriginMCPError) as caught:
        adapter.save(tmp_path / "failed.opju")

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert adapter.status().dirty is True


@pytest.mark.parametrize("output", [None, b""])
def test_save_true_without_nonempty_output_does_not_clear_dirty_state(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
    output: bytes | None,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    adapter._mark_dirty()
    origin_api.save_writes_output = output is not None
    if output is not None:
        origin_api.save_output = output

    with pytest.raises(OriginMCPError) as caught:
        adapter.save(tmp_path / "invalid.opju")

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert adapter.status().dirty is True


def test_project_save_rollback_marks_dirty_and_keeps_target_path(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    target = tmp_path / "project.opju"
    adapter.save(target)

    adapter.mark_project_save_rolled_back(target)

    status = adapter.status()
    assert status.dirty is True
    assert status.project_path == target.resolve(strict=False)
    assert origin_api.saved_paths == [str(target)]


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


def test_edit_graph_uses_exact_live_objects_and_supported_origin_apis(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    origin_api.worksheets["SourceSheet"] = FakeWorksheet("Book1")
    adapter.create_plot(
        "SourceSheet",
        PlotType.MULTI_CURVE,
        "Time",
        ["Force", "Aux"],
        None,
    )

    adapter.edit_graph(
        "Graph1",
        ["Layer1"],
        ["Plot1", "Plot2"],
        {
            "canvas_width_inches": 6.5,
            "canvas_height_inches": 4.5,
            "x_min": 0.0,
            "x_max": 10.0,
            "y_min": -1.0,
            "y_max": 5.0,
            "x_scale": "linear",
            "y_scale": "log10",
            "font_family": "Times New Roman",
            "font_size": 11.0,
            "title": "",
            "x_title": "Elapsed time",
            "y_title": "Force",
            "legend_visible": False,
            "x_grid_visible": False,
            "y_grid_visible": True,
            "line_color": "#112233",
            "line_style": "dash_dot",
            "line_width": 2.5,
            "symbol_kind": "square",
            "symbol_size": 0.0,
            "symbol_color": "red",
        },
    )

    graph = origin_api.graphs["Graph1"]
    layer = graph.layer
    assert origin_api.find_graph_calls == ["Graph1"]
    assert graph.width_calls == [6.5]
    assert graph.height_calls == [4.5]
    assert layer.axes["x"].set_limits_calls == [{"begin": 0.0}, {"end": 10.0}]
    assert layer.axes["y"].set_limits_calls == [{"begin": -1.0}, {"end": 5.0}]
    assert layer.axes["x"].scale == "linear"
    assert layer.axes["y"].scale == "log10"
    assert origin_api.lt_int_calls == ["font(Times New Roman)"]
    assert layer.int_properties == {
        "x.label.font": 102,
        "y.label.font": 102,
        "x.showgrids": 0,
        "y.showgrids": 1,
    }
    assert layer.float_properties == {"x.label.pt": 11.0, "y.label.pt": 11.0}
    assert graph.lname_set_calls == [""]
    assert layer.labels["xb"].text == "Elapsed time"
    assert layer.labels["yl"].text == "Force"
    assert layer.labels["legend"].show is False
    for label in layer.labels.values():
        assert label.int_properties["font"] == 102
        assert label.float_properties["fsize"] == 11.0
    assert origin_api.ocolor_calls == ["#112233", "red"]
    for plot in layer.plots:
        assert plot.color == (12, 34, 56)
        assert plot.set_cmd_calls == ["-cl 777", "-d 3", "-wp 2.5", "-cse 777"]
        assert plot.symbol_kind == 1
        assert plot.symbol_size == 0.0


def test_edit_graph_rejects_wrong_live_plot_names_before_any_mutation(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    origin_api.worksheets["SourceSheet"] = FakeWorksheet("Book1")
    adapter.create_plot("SourceSheet", PlotType.LINE, "Time", ["Force"], None)
    graph = origin_api.graphs["Graph1"]

    with pytest.raises(OriginMCPError) as caught:
        adapter.edit_graph(
            "Graph1",
            ["Layer1"],
            ["StalePlot"],
            {"canvas_width_inches": 7.0},
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert graph.width_calls == []


def test_edit_graph_line_color_does_not_overwrite_symbol_edge_color(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    origin_api.worksheets["SourceSheet"] = FakeWorksheet("Book1")
    adapter.create_plot("SourceSheet", PlotType.LINE, "Time", ["Force"], None)
    plot = origin_api.graphs["Graph1"].layer.plots[0]
    original_combined_color = plot.color

    adapter.edit_graph(
        "Graph1",
        ["Layer1"],
        ["Plot1"],
        {"line_color": "#112233"},
    )

    assert plot.color == original_combined_color
    assert plot.set_cmd_calls == ["-cl 777"]
    assert origin_api.ocolor_calls == ["#112233"]


def test_edit_graph_reports_midway_property_failure_context(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    origin_api.worksheets["SourceSheet"] = FakeWorksheet("Book1")
    adapter.create_plot("SourceSheet", PlotType.LINE, "Time", ["Force"], None)
    graph = origin_api.graphs["Graph1"]
    adapter.save(tmp_path / "clean-before-failure.opju")
    assert adapter.status().dirty is False
    failure = pywintypes.com_error(-2147467259, "line failed", None, None)
    graph.layer.plots[0].set_cmd_error = failure

    with pytest.raises(OriginMCPError) as caught:
        adapter.edit_graph(
            "Graph1",
            ["Layer1"],
            ["Plot1"],
            {"font_size": 12.0, "line_width": 2.0},
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert "applied: font_size" in caught.value.message
    assert "failed: line_width" in caught.value.message
    assert caught.value.__cause__ is failure
    assert adapter.status().dirty is True


def test_delete_graph_resolves_exact_name_and_clears_recorded_binding(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    origin_api.worksheets["SourceSheet"] = FakeWorksheet("Book1")
    adapter.create_plot("SourceSheet", PlotType.LINE, "Time", ["Force"], None)

    adapter.delete_graph("Graph1")

    assert origin_api.find_graph_calls == ["Graph1"]
    assert origin_api.graphs["Graph1"].destroy_calls == 1
    with pytest.raises(OriginMCPError) as caught:
        adapter.inspect_graph("Graph1")
    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert "recorded binding" in caught.value.message


@pytest.mark.parametrize(
    ("suffix", "image_format", "origin_type"),
    [(".png", "png", "png"), (".tif", "tiff", "tif"), (".tiff", "tiff", "tiff")],
)
def test_raster_export_uses_graphpage_save_fig_with_exact_short_name(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
    suffix: str,
    image_format: str,
    origin_type: str,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    graph = FakeGraph("Graph1")
    origin_api.graphs[graph.name] = graph
    target = tmp_path / f"force{suffix}"

    adapter.export_graph("Graph1", target, image_format, 640)

    assert origin_api.find_graph_calls == ["Graph1"]
    assert graph.save_fig_calls == [
        {
            "path": str(target),
            "type": origin_type,
            "replace": True,
            "width": 640,
        }
    ]


def test_raster_export_rejects_empty_save_fig_result(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    graph = FakeGraph("Graph1")
    graph.save_fig_result = ""
    origin_api.graphs[graph.name] = graph

    with pytest.raises(OriginMCPError) as caught:
        adapter.export_graph("Graph1", tmp_path / "force.png", "png", None)

    assert caught.value.code is ErrorCode.ORIGIN_ERROR


def test_tiff_export_rejects_origin_canonical_sibling_without_moving_it(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    graph = FakeGraph("Graph1")
    target = tmp_path / "force.tiff"
    canonical = target.with_suffix(".tif")
    graph.save_fig_result = str(canonical)
    origin_api.graphs[graph.name] = graph

    with pytest.raises(OriginMCPError) as caught:
        adapter.export_graph("Graph1", target, "tiff", None)

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert "unexpected path" in caught.value.message
    assert canonical.read_bytes() == b"fake figure"
    assert not target.exists()


@pytest.mark.parametrize("image_format", ["pdf", "svg"])
def test_vector_export_uses_fixed_command_and_private_string_variables(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
    image_format: str,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    graph = FakeGraph("Graph1")
    origin_api.graphs[graph.name] = graph
    target = tmp_path / f"图 表; final.{image_format}"

    adapter.export_graph("Graph1", target, image_format, None)

    assert graph.activate_calls == 1
    assert graph.lt_execute_calls == [
        OriginProAdapter._VECTOR_EXPORT_COMMANDS[image_format]
    ]
    command = graph.lt_execute_calls[0]
    assert str(target.parent) not in command
    assert target.name not in command
    assert origin_api.lt_set_str_calls == [
        (OriginProAdapter._EXPORT_PATH_VARIABLE, str(target.parent)),
        (OriginProAdapter._EXPORT_FILENAME_VARIABLE, target.stem),
        (OriginProAdapter._EXPORT_FILENAME_VARIABLE, ""),
        (OriginProAdapter._EXPORT_PATH_VARIABLE, ""),
    ]
    assert origin_api.lt_strings[OriginProAdapter._EXPORT_PATH_VARIABLE] == ""
    assert origin_api.lt_strings[OriginProAdapter._EXPORT_FILENAME_VARIABLE] == ""


def test_vector_export_clears_private_variables_after_origin_failure(
    origin_api: FakeOriginProAPI,
    tmp_path: Path,
) -> None:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    graph = FakeGraph("Graph1")
    failure = pywintypes.com_error(-1, "export failed", None, None)
    graph.lt_execute_error = failure
    origin_api.graphs[graph.name] = graph

    with pytest.raises(OriginMCPError) as caught:
        adapter.export_graph("Graph1", tmp_path / "force.pdf", "pdf", None)

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert caught.value.__cause__ is failure
    assert origin_api.lt_strings[OriginProAdapter._EXPORT_PATH_VARIABLE] == ""
    assert origin_api.lt_strings[OriginProAdapter._EXPORT_FILENAME_VARIABLE] == ""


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


def _smoothing_source(
    origin_api: FakeOriginProAPI,
) -> tuple[OriginProAdapter, FakeWorksheet, FakeGraph]:
    adapter = OriginProAdapter()
    adapter.start(visible=False)
    worksheet = FakeWorksheet("Book1")
    worksheet.name = "SourceSheet"
    worksheet.labels = ["Time", "Force; delete -a"]
    worksheet.values = {
        "Time": [0.0, 1.0, 2.0],
        "Force; delete -a": [1.0, 3.0, 2.0],
    }
    origin_api.worksheets["[Book1]SourceSheet"] = worksheet
    created = adapter.create_plot(
        "SourceSheet",
        PlotType.LINE,
        "Time",
        ["Force; delete -a"],
        None,
        book_name="Book1",
    )
    return adapter, worksheet, origin_api.graphs[created.graph_name]


@pytest.mark.parametrize(
    ("method", "window", "order", "fraction", "expected_command", "expected_values"),
    [
        (
            SmoothMethod.MOVING_AVERAGE,
            3,
            None,
            None,
            OriginProAdapter._SMOOTH_COMMANDS[SmoothMethod.MOVING_AVERAGE],
            (2, 3, 3, 0, 0.0),
        ),
        (
            SmoothMethod.SAVITZKY_GOLAY,
            5,
            2,
            None,
            OriginProAdapter._SMOOTH_COMMANDS[SmoothMethod.SAVITZKY_GOLAY],
            (2, 3, 5, 2, 0.0),
        ),
        (
            SmoothMethod.LOWESS,
            None,
            None,
            0.4,
            OriginProAdapter._SMOOTH_COMMANDS[SmoothMethod.LOWESS],
            (2, 3, 0, 0, 0.4),
        ),
    ],
)
def test_smooth_plot_uses_fixed_commands_and_private_numeric_variables(
    origin_api: FakeOriginProAPI,
    method: SmoothMethod,
    window: int | None,
    order: int | None,
    fraction: float | None,
    expected_command: str,
    expected_values: tuple[int, int, int, int, float],
) -> None:
    adapter, worksheet, graph = _smoothing_source(origin_api)

    result = adapter.smooth_plot(
        book_name="Book1",
        sheet_name="SourceSheet",
        graph_name="Graph1",
        layer_name="Layer1",
        source_plot_name="Plot1",
        x="Time",
        y="Force; delete -a",
        method=method,
        window=window,
        polynomial_order=order,
        fraction=fraction,
    )

    assert worksheet.activate_calls == 1
    assert worksheet.lt_execute_calls == [expected_command]
    assert "Force" not in expected_command
    assert "delete" not in expected_command
    assigned = origin_api.lt_set_var_calls[:5]
    assert tuple(value for _, value in assigned) == expected_values
    assert all(value == 0 for _, value in origin_api.lt_set_var_calls[-5:])
    assert result.book_name == "Book1"
    assert result.sheet_name == "SourceSheet"
    assert result.graph_name == "Graph1"
    assert result.layer_name == "Layer1"
    assert result.result_column_name.startswith("MCP_Smooth_")
    assert result.result_plot_name == "Plot2"
    assert result.report_name is None
    assert worksheet.labels[-1] == result.result_column_name
    assert graph.layer.add_plot_calls[-1] == {
        "worksheet": worksheet,
        "coly": 2,
        "type": 200,
        "colx": 0,
    }


def test_smooth_commands_use_expression_aware_wcol_for_private_indices() -> None:
    for command in OriginProAdapter._SMOOTH_COMMANDS.values():
        assert "iy:=wcol(__MCP_SMOOTH_SOURCE_COL)" in command
        assert "oy:=wcol(__MCP_SMOOTH_DEST_COL)" in command
        assert "iy:=col(__MCP_SMOOTH_SOURCE_COL)" not in command
        assert "oy:=col(__MCP_SMOOTH_DEST_COL)" not in command


def test_smooth_plot_restores_unique_result_label_overwritten_by_origin(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter, worksheet, _ = _smoothing_source(origin_api)
    worksheet.smooth_output_label = "Force; delete -a"

    result = adapter.smooth_plot(
        book_name="Book1",
        sheet_name="SourceSheet",
        graph_name="Graph1",
        layer_name="Layer1",
        source_plot_name="Plot1",
        x="Time",
        y="Force; delete -a",
        method=SmoothMethod.SAVITZKY_GOLAY,
        window=3,
        polynomial_order=2,
        fraction=None,
    )

    assert worksheet.labels[-1] == result.result_column_name
    assert worksheet.values[result.result_column_name] == [1.0, 2.0, 3.0]


def test_smooth_plot_origin_failure_cleans_only_new_column_and_preserves_cause(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter, worksheet, graph = _smoothing_source(origin_api)
    before_labels = list(worksheet.labels)
    before_plots = list(graph.layer.plots)
    failure = pywintypes.com_error(-1, "smooth failed", None, None)
    worksheet.lt_execute_error = failure

    with pytest.raises(OriginMCPError) as caught:
        adapter.smooth_plot(
            book_name="Book1",
            sheet_name="SourceSheet",
            graph_name="Graph1",
            layer_name="Layer1",
            source_plot_name="Plot1",
            x="Time",
            y="Force; delete -a",
            method=SmoothMethod.MOVING_AVERAGE,
            window=3,
            polynomial_order=None,
            fraction=None,
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert caught.value.__cause__ is failure
    assert worksheet.labels == before_labels
    assert graph.layer.plots == before_plots


def test_smooth_plot_rejects_unusable_output_and_cleans_new_column(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter, worksheet, graph = _smoothing_source(origin_api)
    worksheet.smooth_output = [None, math.nan, math.inf]
    before_labels = list(worksheet.labels)
    before_plots = list(graph.layer.plots)

    with pytest.raises(OriginMCPError) as caught:
        adapter.smooth_plot(
            book_name="Book1",
            sheet_name="SourceSheet",
            graph_name="Graph1",
            layer_name="Layer1",
            source_plot_name="Plot1",
            x="Time",
            y="Force; delete -a",
            method=SmoothMethod.LOWESS,
            window=None,
            polynomial_order=None,
            fraction=0.5,
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert worksheet.labels == before_labels
    assert graph.layer.plots == before_plots


def test_cleanup_smoothing_removes_exact_created_plot_and_column(
    origin_api: FakeOriginProAPI,
) -> None:
    adapter, worksheet, graph = _smoothing_source(origin_api)
    before_labels = list(worksheet.labels)
    source_plot = graph.layer.plots[0]
    result = adapter.smooth_plot(
        book_name="Book1",
        sheet_name="SourceSheet",
        graph_name="Graph1",
        layer_name="Layer1",
        source_plot_name="Plot1",
        x="Time",
        y="Force; delete -a",
        method=SmoothMethod.MOVING_AVERAGE,
        window=3,
        polynomial_order=None,
        fraction=None,
    )

    adapter.cleanup_smoothing(result)

    assert worksheet.labels == before_labels
    assert graph.layer.plots == [source_plot]


@pytest.mark.parametrize("failure_point", ["result_plot_name", "binding", "dirty"])
def test_smooth_plot_post_creation_defects_rollback_exact_outputs(
    origin_api: FakeOriginProAPI,
    monkeypatch: pytest.MonkeyPatch,
    failure_point: str,
) -> None:
    adapter, worksheet, graph = _smoothing_source(origin_api)
    before_labels = list(worksheet.labels)
    before_plots = list(graph.layer.plots)
    primary = RuntimeError(f"{failure_point} defect")
    recorded = adapter._graph_bindings["Graph1"]
    if failure_point == "dirty":
        adapter._dirty = False
    before_dirty = adapter._dirty

    if failure_point == "result_plot_name":
        class NameDefectPlot(FakePlot):
            @property
            def name(self) -> str:
                raise primary

            @name.setter
            def name(self, value: str) -> None:
                self._ignored_name = value

        graph.layer.plot_factory = lambda name: NameDefectPlot(name)
    elif failure_point == "binding":
        class AppendDefectList(list):
            def append(self, item: object) -> None:
                raise primary

        object.__setattr__(recorded, "plots", AppendDefectList(recorded.plots))
    else:
        def dirty_defect() -> None:
            adapter._dirty = True
            raise primary

        monkeypatch.setattr(adapter, "_mark_dirty", dirty_defect)

    with pytest.raises(OriginMCPError) as caught:
        adapter.smooth_plot(
            book_name="Book1",
            sheet_name="SourceSheet",
            graph_name="Graph1",
            layer_name="Layer1",
            source_plot_name="Plot1",
            x="Time",
            y="Force; delete -a",
            method=SmoothMethod.MOVING_AVERAGE,
            window=3,
            polynomial_order=None,
            fraction=None,
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert caught.value.__cause__ is primary
    assert str(primary) in caught.value.message
    assert worksheet.labels == before_labels
    assert graph.layer.plots == before_plots
    assert [item.plot_name for item in recorded.plots] == ["Plot1"]
    assert adapter._dirty is before_dirty
    assert all(value == 0 for value in origin_api.lt_vars.values())


@pytest.mark.parametrize(
    "failure_stage",
    ["set_label", "activate", "lt_exec", "add_plot", "rescale"],
)
def test_smooth_plot_unexpected_creation_defects_rollback_exact_outputs(
    origin_api: FakeOriginProAPI,
    failure_stage: str,
) -> None:
    adapter, worksheet, graph = _smoothing_source(origin_api)
    before_labels = list(worksheet.labels)
    before_plots = list(graph.layer.plots)
    before_bindings = list(adapter._graph_bindings["Graph1"].plots)
    before_dirty = adapter._dirty
    primary = KeyError(f"{failure_stage} unexpected")

    if failure_stage == "set_label":
        worksheet.set_label_error = primary
    elif failure_stage == "activate":
        worksheet.activate_error = primary
    elif failure_stage == "lt_exec":
        worksheet.lt_execute_error = primary
    elif failure_stage == "add_plot":
        graph.layer.add_plot_error = primary
    else:
        graph.layer.rescale_error = primary

    with pytest.raises(OriginMCPError) as caught:
        adapter.smooth_plot(
            book_name="Book1",
            sheet_name="SourceSheet",
            graph_name="Graph1",
            layer_name="Layer1",
            source_plot_name="Plot1",
            x="Time",
            y="Force; delete -a",
            method=SmoothMethod.MOVING_AVERAGE,
            window=3,
            polynomial_order=None,
            fraction=None,
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert caught.value.__cause__ is primary
    assert str(primary) in caught.value.message
    assert worksheet.labels == before_labels
    assert graph.layer.plots == before_plots
    assert adapter._graph_bindings["Graph1"].plots == before_bindings
    assert adapter._dirty is before_dirty


@pytest.mark.parametrize("cleanup_stage", ["private_variable", "object"])
def test_smooth_plot_unexpected_cleanup_is_secondary_to_primary_failure(
    origin_api: FakeOriginProAPI,
    cleanup_stage: str,
) -> None:
    adapter, worksheet, _ = _smoothing_source(origin_api)
    primary = RuntimeError("primary smooth failure")
    cleanup = KeyError(f"{cleanup_stage} cleanup unexpected")
    worksheet.lt_execute_error = primary
    if cleanup_stage == "private_variable":
        origin_api.lt_set_var_cleanup_error = cleanup
    else:
        worksheet.del_col_error = cleanup

    with pytest.raises(OriginMCPError) as caught:
        adapter.smooth_plot(
            book_name="Book1",
            sheet_name="SourceSheet",
            graph_name="Graph1",
            layer_name="Layer1",
            source_plot_name="Plot1",
            x="Time",
            y="Force; delete -a",
            method=SmoothMethod.MOVING_AVERAGE,
            window=3,
            polynomial_order=None,
            fraction=None,
        )

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert caught.value.__cause__ is primary
    assert "primary smooth failure" in caught.value.message
    assert "cleanup also failed" in caught.value.message
    assert str(cleanup) in caught.value.message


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
