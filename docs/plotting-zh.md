# Origin 数据与绘图工作流

本指南说明已支持的 CSV/XLSX 导入到导出工作流。整个流程使用一个独立且串行化的 Origin 会话，并且只使用已注册的 MCP 对象 ID。

## 启动与导入

使用 `origin_start_session` 启动可见或隐藏的独立会话。同一时间只能存在一个由服务器拥有的会话。

`origin_import_data` 接受以下字段：

| 字段 | CSV | XLSX |
| --- | --- | --- |
| `path` | 必填的 `.csv` 路径 | 必填的 `.xlsx` 路径 |
| `worksheet` | 可选的目标 Origin 工作表名称 | 要读取的工作表名称或从零开始的索引；默认读取第一个工作表 |
| `header_row` | 从零开始的表头行；默认值为 `0` | 从零开始的表头行；默认值为 `0` |
| `columns` | 可选的有序列名子集 | 可选的有序列名子集 |
| `x` | 可选的 X 角色列 | 可选的 X 角色列 |
| `y` | 零个或多个 Y 角色列 | 零个或多个 Y 角色列 |

选中的列与角色列必须存在。同一列不能同时作为 X 和 Y，Y 角色也不能重复。导入只读取源文件并新建 Origin 工作簿与工作表，绝不会修改 CSV 或 XLSX 字节。结果返回已注册的 `book_id`、`sheet_id` 以及导入后的数据结构。

示例：

```json
{
  "path": "origin_workspace/force-small.xlsx",
  "worksheet": "XlsxData",
  "header_row": 0,
  "columns": ["Time", "Force", "Aux"],
  "x": "Time",
  "y": ["Force", "Aux"]
}
```

## 创建八种图形之一

调用 `origin_create_plot` 时传入已注册的 `sheet_id`、图形类型、列名，以及可选的标题和主题。

| 图形类型 | X 要求 | Y 要求 |
| --- | --- | --- |
| `line` | 恰好一个 X | 恰好一个 Y |
| `scatter` | 恰好一个 X | 恰好一个 Y |
| `line_symbol` | 恰好一个 X | 恰好一个 Y |
| `column` | 恰好一个 X | 恰好一个 Y |
| `area` | 恰好一个 X | 恰好一个 Y |
| `histogram` | 不接受 X | 恰好一个 Y |
| `box` | 不接受 X | 恰好一个 Y |
| `multi_curve` | 恰好一个 X | 一个或多个 Y 列 |

结果会注册并返回图页 ID、图层 ID、曲线 ID 与数据源绑定。后续应继续使用这些 ID，不要用 Origin 名称替代。

```json
{
  "sheet_id": "sheet-001",
  "plot_type": "multi_curve",
  "x": "Time",
  "y": ["Force", "Aux"],
  "title": "Force workflow",
  "theme": "origin_default"
}
```

## 检查数据源绑定与统计量

`origin_inspect_graph(graph_id)` 会解析已注册图页，并读取实时图层、曲线、坐标轴和曲线样式。每条曲线包含已注册的数据源 `sheet_id`、X/Y 列绑定，以及根据源 Y 值计算的描述性统计量：总点数、缺失数、最小值、最大值、均值和样本标准差。只有有限数值参与数值统计；缺失值、非数值、NaN 和无穷值均计为缺失。检查不会从导出像素推断数据。

## 主题与部分样式补丁

`origin_edit_graph` 支持内置主题 `publication`、`presentation`、`minimal` 和 `origin_default`。同时提供 `theme` 与 `patch` 时，先应用完整主题，再由显式补丁字段覆盖。补丁是部分更新：所有省略字段保持不变。

以下示例只修改标题、字体、曲线颜色和线宽：

```json
{
  "graph_id": "graph-001",
  "patch": {
    "title": "Styled force workflow",
    "font_family": "Times New Roman",
    "line_color": "#3366CC",
    "line_width": 2.5
  }
}
```

## 安全保存与导出

所有输入与输出路径解析后都必须位于已配置的允许根目录内。输出的父目录必须已经存在。保存和导出在适用时使用已注册的图形身份，绝不会仅因某图处于激活状态就选中它。

`origin_save_project` 写入非空 `.opju`，但不关闭会话。`origin_export_graph` 将指定的已注册图页导出为 PNG（`.png`）、TIFF（`.tif` 或 `.tiff`）、PDF（`.pdf`）或 SVG（`.svg`）。格式必须与扩展名一致。

若输出已存在，则本次调用必须显式提供 `"overwrite": true`，否则会被拒绝；即使配置默认允许覆盖也是如此：

```json
{"path": "origin_workspace/results/force.opju", "overwrite": true}
```

```json
{
  "graph_id": "graph-001",
  "path": "origin_workspace/results/force.png",
  "format": "png",
  "width": 1200,
  "overwrite": true
}
```

栅格格式 PNG/TIFF 可选用 `width` 指定像素宽度。已安装的 `originpro 1.1.15` 路径会拒绝 `dpi`、`height` 和 `transparent=true`，不会静默忽略。PDF/SVG 还会拒绝 `width`，因为矢量输出没有受支持的像素宽度映射。

## 显式关闭独立会话

完成后使用 `origin_close_session`：

- `{"action": "discard"}` 关闭服务器拥有的 Origin 进程并丢弃未保存更改。
- `{"action": "save", "save_path": "origin_workspace/results/final.opju"}` 保存到验证通过的路径后关闭。
- `{"action": "cancel"}` 保持会话打开，并且只在会话无未保存更改时成功。

单独调用 `origin_save_project` 只保存而不关闭。关闭操作只能终止本服务器会话所拥有的独立 Origin 进程。
