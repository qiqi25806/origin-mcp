import pytest

from origin_mcp.errors import ErrorCode, OriginMCPError
from origin_mcp.models import ObjectType, PlotBinding
from origin_mcp.registry import ObjectRegistry


def test_ids_are_stable_and_not_reused_after_invalidation() -> None:
    registry = ObjectRegistry()
    first = registry.register("session-001", ObjectType.BOOK, "Book1")
    registry.invalidate_session("session-001")
    second = registry.register("session-002", ObjectType.BOOK, "Book1")

    assert first.object_id == "book-001"
    assert second.object_id == "book-002"
    with pytest.raises(OriginMCPError) as exc:
        registry.get(first.object_id)
    assert exc.value.code is ErrorCode.OBJECT_NOT_FOUND


def test_ids_use_an_independent_monotonic_counter_for_each_type() -> None:
    registry = ObjectRegistry()

    first_book = registry.register("session-001", ObjectType.BOOK, "Book1")
    first_sheet = registry.register("session-001", ObjectType.SHEET, "Sheet1")
    second_book = registry.register("session-001", ObjectType.BOOK, "Book2")

    assert first_book.object_id == "book-001"
    assert first_sheet.object_id == "sheet-001"
    assert second_book.object_id == "book-002"


def test_get_rejects_an_object_of_the_wrong_expected_type() -> None:
    registry = ObjectRegistry()
    book = registry.register("session-001", ObjectType.BOOK, "Book1")

    assert registry.get(book.object_id, expected_type=ObjectType.BOOK) is book
    with pytest.raises(OriginMCPError) as exc:
        registry.get(book.object_id, expected_type=ObjectType.SHEET)

    assert exc.value.code is ErrorCode.OBJECT_NOT_FOUND


def test_list_filters_objects_by_session_and_optional_type() -> None:
    registry = ObjectRegistry()
    book = registry.register("session-001", ObjectType.BOOK, "Book1")
    sheet = registry.register("session-001", ObjectType.SHEET, "Sheet1")
    other_book = registry.register("session-002", ObjectType.BOOK, "Book2")

    assert registry.list("session-001") == [book, sheet]
    assert registry.list("session-001", ObjectType.SHEET) == [sheet]

    registry.invalidate_session("session-001")
    assert registry.list("session-001") == []
    assert registry.list("session-002") == [other_book]


def test_register_requires_a_current_parent_in_the_same_session() -> None:
    registry = ObjectRegistry()
    parent = registry.register("session-001", ObjectType.BOOK, "Book1")

    with pytest.raises(OriginMCPError) as missing_exc:
        registry.register(
            "session-001",
            ObjectType.SHEET,
            "Sheet1",
            parent_id="book-999",
        )
    assert missing_exc.value.code is ErrorCode.OBJECT_NOT_FOUND

    with pytest.raises(OriginMCPError) as wrong_session_exc:
        registry.register(
            "session-002",
            ObjectType.SHEET,
            "Sheet1",
            parent_id=parent.object_id,
        )
    assert wrong_session_exc.value.code is ErrorCode.OBJECT_NOT_FOUND

    child = registry.register(
        "session-001",
        ObjectType.SHEET,
        "Sheet1",
        parent_id=parent.object_id,
    )
    assert child.parent_id == parent.object_id


def test_plot_binding_rejects_a_source_sheet_from_another_session() -> None:
    registry = ObjectRegistry()
    layer = registry.register("session-001", ObjectType.LAYER, "Layer1")
    plot = registry.register(
        "session-001",
        ObjectType.PLOT,
        "Plot1",
        parent_id=layer.object_id,
    )
    sheet = registry.register("session-002", ObjectType.SHEET, "Data")

    with pytest.raises(OriginMCPError) as caught:
        registry.bind_plot(
            PlotBinding(
                plot_id=plot.object_id,
                sheet_id=sheet.object_id,
                x="X",
                y="Y",
            )
        )

    assert caught.value.code is ErrorCode.OBJECT_NOT_FOUND


def test_unbind_and_unregister_remove_only_exact_task_objects() -> None:
    registry = ObjectRegistry()
    book = registry.register("session-001", ObjectType.BOOK, "Book1")
    sheet = registry.register(
        "session-001", ObjectType.SHEET, "Sheet1", parent_id=book.object_id
    )
    graph = registry.register("session-001", ObjectType.GRAPH, "Graph1")
    layer = registry.register(
        "session-001", ObjectType.LAYER, "Layer1", parent_id=graph.object_id
    )
    source_plot = registry.register(
        "session-001", ObjectType.PLOT, "Plot1", parent_id=layer.object_id
    )
    result_column = registry.register(
        "session-001", ObjectType.COLUMN, "Smooth1", parent_id=sheet.object_id
    )
    result_plot = registry.register(
        "session-001", ObjectType.PLOT, "SmoothPlot1", parent_id=layer.object_id
    )
    registry.bind_plot(
        PlotBinding(
            plot_id=source_plot.object_id,
            sheet_id=sheet.object_id,
            x="X",
            y="Y",
        )
    )
    registry.bind_plot(
        PlotBinding(
            plot_id=result_plot.object_id,
            sheet_id=sheet.object_id,
            x="X",
            y="Smooth1",
        )
    )

    registry.unbind_plot(result_plot.object_id)
    registry.unregister(result_plot.object_id, ObjectType.PLOT)
    registry.unregister(result_column.object_id, ObjectType.COLUMN)

    with pytest.raises(OriginMCPError):
        registry.get(result_plot.object_id)
    with pytest.raises(OriginMCPError):
        registry.get(result_column.object_id)
    assert registry.plot_binding(source_plot.object_id).y == "Y"
    assert registry.get(sheet.object_id) == sheet
    assert registry.get(layer.object_id) == layer


def test_unregister_rejects_parent_with_registered_children() -> None:
    registry = ObjectRegistry()
    graph = registry.register("session-001", ObjectType.GRAPH, "Graph1")
    registry.register(
        "session-001", ObjectType.LAYER, "Layer1", parent_id=graph.object_id
    )

    with pytest.raises(OriginMCPError) as caught:
        registry.unregister(graph.object_id, ObjectType.GRAPH)

    assert caught.value.code is ErrorCode.ORIGIN_ERROR
    assert registry.get(graph.object_id) == graph


def test_unregister_rejects_objects_still_referenced_by_plot_bindings() -> None:
    registry = ObjectRegistry()
    sheet = registry.register("session-001", ObjectType.SHEET, "Sheet1")
    plot = registry.register("session-001", ObjectType.PLOT, "Plot1")
    other_sheet = registry.register("session-002", ObjectType.SHEET, "OtherSheet")
    other_plot = registry.register("session-002", ObjectType.PLOT, "OtherPlot")
    binding = PlotBinding(
        plot_id=plot.object_id,
        sheet_id=sheet.object_id,
        x="X",
        y="Y",
    )
    other_binding = PlotBinding(
        plot_id=other_plot.object_id,
        sheet_id=other_sheet.object_id,
        x="OtherX",
        y="OtherY",
    )
    registry.bind_plot(binding)
    registry.bind_plot(other_binding)

    with pytest.raises(OriginMCPError) as sheet_caught:
        registry.unregister(sheet.object_id, ObjectType.SHEET)
    with pytest.raises(OriginMCPError) as plot_caught:
        registry.unregister(plot.object_id, ObjectType.PLOT)

    assert sheet_caught.value.code is ErrorCode.ORIGIN_ERROR
    assert sheet_caught.value.message == (
        f"Cannot unregister Origin object referenced by plot binding: {sheet.object_id}"
    )
    assert plot_caught.value.code is ErrorCode.ORIGIN_ERROR
    assert plot_caught.value.message == (
        f"Cannot unregister Origin object referenced by plot binding: {plot.object_id}"
    )
    assert registry.plot_binding(plot.object_id) == binding
    assert registry.plot_binding(other_plot.object_id) == other_binding

    registry.unbind_plot(plot.object_id)
    registry.unregister(plot.object_id, ObjectType.PLOT)
    registry.unregister(sheet.object_id, ObjectType.SHEET)

    assert registry.plot_binding(other_plot.object_id) == other_binding
    assert registry.get(other_sheet.object_id) == other_sheet
