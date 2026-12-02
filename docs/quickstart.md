# 结构化输入示例

先调用`import_asset({"source_path":"/absolute/input.png"})`，将返回的asset_id替换进清单。素材ID不是路径。

```json
{
  "spec": {
    "title": "My poster",
    "width": 1200,
    "height": 1600,
    "background": "#F6ECD5",
    "assets": [{"id":"subject","name":"Complete subject","asset_id":"REPLACE_WITH_IMPORTED_ASSET_ID","x":200,"y":350,"width":800}],
    "texts": [{"id":"title","text":"HELLO","x":100,"y":180,"size":100,"font":"ArialMT","color":"#24342A"}]
  }
}
```

这是prepare_poster的参数示意，字体必须实际安装。现有原生蒙版是受限多边形；照片抠图由客户端准备透明PNG。高级字段以客户端发现的工具schema为准。

艺术字使用`prepare_styled_lettering`，需提供`text`、`glyphs`和非空`reference_asset_ids`；公开版不附默认私人参考图。每个字形PNG需有完整非空透明轮廓。矢量几何例子见`examples/vector-study.json`，它不是自动描摹器。

开始渲染前看capabilities中的软件状态；失败先查询任务，不重试不确定原生执行。包生成前必须完成实际看图记录。
