from __future__ import annotations

from types import MappingProxyType
from typing import Final


# Only properties supported by the Task 4 graph-style adapter are included.
THEMES: Final = MappingProxyType(
    {
        "publication": MappingProxyType(
            {
                "canvas_width_inches": 6.5,
                "canvas_height_inches": 4.5,
                "font_family": "Arial",
                "font_size": 10.0,
                "legend_visible": True,
                "x_grid_visible": False,
                "y_grid_visible": False,
                "line_color": "black",
                "line_style": "solid",
                "line_width": 1.5,
                "symbol_kind": "circle",
                "symbol_size": 6.0,
                "symbol_color": "black",
            }
        ),
        "presentation": MappingProxyType(
            {
                "canvas_width_inches": 12.0,
                "canvas_height_inches": 7.5,
                "font_family": "Arial",
                "font_size": 20.0,
                "legend_visible": True,
                "x_grid_visible": False,
                "y_grid_visible": False,
                "line_color": "blue",
                "line_style": "solid",
                "line_width": 3.0,
                "symbol_kind": "circle",
                "symbol_size": 10.0,
                "symbol_color": "blue",
            }
        ),
        "minimal": MappingProxyType(
            {
                "canvas_width_inches": 8.0,
                "canvas_height_inches": 5.0,
                "font_family": "Arial",
                "font_size": 10.0,
                "legend_visible": False,
                "x_grid_visible": False,
                "y_grid_visible": False,
                "line_color": "black",
                "line_style": "solid",
                "line_width": 1.0,
                "symbol_kind": "circle",
                "symbol_size": 0.0,
                "symbol_color": "black",
            }
        ),
        "origin_default": MappingProxyType(
            {
                "canvas_width_inches": 10.0,
                "canvas_height_inches": 7.5,
                "x_scale": "linear",
                "y_scale": "linear",
                "font_family": "Arial",
                "font_size": 12.0,
                "legend_visible": True,
                "x_grid_visible": False,
                "y_grid_visible": False,
                "line_color": "black",
                "line_style": "solid",
                "line_width": 1.0,
                "symbol_kind": "circle",
                "symbol_size": 8.0,
                "symbol_color": "black",
            }
        ),
    }
)
