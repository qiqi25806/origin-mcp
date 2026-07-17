# Origin 平滑与图形模板

本指南说明第一阶段的平滑和受管模板工作流。所有操作仅作用于一个独立、串行化 Origin 会话中的已注册对象。第一阶段不提供拟合功能。

## 平滑已注册曲线

调用 `origin_smooth_plot` 时，需要传入已注册的 `plot_id`，并且只能提供所选方法要求的参数：

| 方法 | 必需参数 | 验证规则 |
| --- | --- | --- |
| `moving_average` | `window` | 严格正整数；禁止提供 `polynomial_order` 和 `fraction`。 |
| `savitzky_golay` | `window`、`polynomial_order` | `window` 必须是严格正奇数；`polynomial_order` 必须是严格整数，且满足 `0 <= polynomial_order < window`；禁止提供 `fraction`。 |
| `lowess` | `fraction` | 严格有限整数或浮点数，且满足 `0 < fraction <= 1`；禁止提供 `window` 和 `polynomial_order`。 |

示例：

```json
{
  "plot_id": "plot-001",
  "method": "savitzky_golay",
  "window": 5,
  "polynomial_order": 2
}
```

平滑会保留源工作表列和原始曲线，在同一工作表中创建名称唯一的结果列，并在同一图层中增加结果曲线。返回值包含源曲线 ID、结果列 ID、结果曲线 ID、方法以及可选报告 ID。可使用 `origin_inspect_graph` 检查两条曲线、源绑定、样式和统计量。

## 保存受管图形模板

`origin_save_template` 将已注册图形保存为受管 `.otpu` 文件及 UTF-8 `.template.json` 元数据文件。调用者只提供安全的模板名称，不提供文件系统路径。

```json
{
  "graph_id": "graph-001",
  "name": "force-smoothed",
  "description": "Raw and smoothed force",
  "x_roles": ["time"],
  "y_roles": ["raw_force", "smoothed_force"],
  "default_theme": "publication",
  "overwrite": false
}
```

图形必须恰好包含一个已注册图层和至少一条已注册曲线，且所有曲线必须共享一个 X 绑定。因此 `x_roles` 只能有零个或一个角色，`y_roles` 的数量必须与曲线数量完全一致。角色必须是安全且唯一的标识符，X/Y 角色集合不能重叠。

元数据包含 `schema_version`、`name`、`description`、`x_roles`、`y_roles`、`default_theme`、带时区的 `created_at` 和精确的 `origin_version`。模板名称按不区分大小写的方式保持唯一。已有模板对会被拒绝，除非本次调用明确设置 `overwrite: true`；全局覆盖默认值不会静默替换受管模板。

配置的模板目录必须位于允许根目录内，且不能是符号链接或重解析点。模板名称会拒绝路径穿越、分隔符、不安全字符和 Windows 保留路径名。临时文件和备份文件始终位于受管目录内，保存操作以 OTPU/JSON 文件对为单位提交。

## 列出并复用模板

`origin_list_templates` 接受空对象：

```json
{}
```

它返回有效模板对和警告。不完整文件对、空文件、格式错误文件、元数据名称与文件名不一致、不安全条目以及不区分大小写的名称冲突都会被忽略并产生警告，不会被展示为可用模板。只有保存时的 Origin 版本与当前会话版本完全相同时，`compatible` 才为 true。

复用模板前先导入工作表，然后恰好绑定每个已声明角色：

```json
{
  "template_name": "force-smoothed",
  "sheet_id": "sheet-002",
  "bindings": {
    "time": "Time",
    "raw_force": "Force",
    "smoothed_force": "Aux"
  }
}
```

`origin_create_from_template` 会拒绝缺失或多余角色、重复目标列、工作表中不存在的列、加载期间发生变化的模板对、曲线数量不匹配以及 Origin 版本不兼容。成功时，它会创建并注册新的图形、图层、曲线和精确源绑定，不会修改模板或源数据。

## 成功与错误封装

四个工具均返回标准封装。成功格式为 `{"ok": true, "data": ..., "warnings": [...], "origin_messages": [...], "error": null}`。领域错误仍作为正常 MCP 结果返回，其中 `ok: false`、`data: null`，并包含稳定的 `error.code` 和消息。常见代码包括 `INVALID_PARAMETER`、`OBJECT_NOT_FOUND`、`FILE_EXISTS`、`PATH_NOT_ALLOWED`、`TEMPLATE_INCOMPATIBLE`、`SESSION_UNAVAILABLE` 和 `ORIGIN_ERROR`。

未知字段和错误 JSON 类型会被拒绝。工具不会接受任意 Python、LabTalk、模板路径或命令。

## 会话生命周期与第一阶段边界

服务器会启动并拥有一个新的 Origin 进程，不能连接到已经打开的 Origin 窗口。所有操作串行执行。完成后必须显式调用 `origin_close_session`，使用 `action: "discard"`，或者使用 `action: "save"` 并提供通过验证的 `.opju` 路径。`action: "cancel"` 只会保留干净会话；对于脏会话会返回错误。仅保存项目但不关闭，并不会结束会话。

第一阶段包含平滑和受管模板，但不包含线性、多项式、指数、高斯或其他拟合工具。
