# WBB MCP

**让 MCP 客户端调用本机 Photoshop 和 Illustrator，制作可继续修改的 PSD、AI/PDF、独立素材和分层搭建视频。**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

公开版 **0.12.6**，基于私人正式版0.12.4整理。使用标准stdio MCP，提供32个工具、4份工作流资源和5个提示词。支持WorkBuddy、Codex及其他兼容本地stdio的客户端。生产行为、公开版差异和依赖许可见[NOTICE](NOTICE.md)。

## 能做什么

| 工作流 | 输入与结果 |
|---|---|
| Photoshop分层海报 | 已准备好的PNG/JPEG、位置与文字清单 → 原生PSD、预览、独立对象PNG |
| 艺术字 | 调用者提供的完整透明字形与参考素材 → 每字分组、位图材质、部分原生效果 |
| Illustrator矢量 | 明确的语义对象、贝塞尔路径、渐变和文字 → 原生AI及无标注PDF，可选SVG |
| 局部返修 | 对象ID、受控改动 → 保留父版本的新任务，支持限定条件的曲线并集 |
| 验收与交付 | 保存重开、结构/PNG重合成检查、实际客户端看图记录 → 带哈希清单的交付包 |
| 分层视频 | 同一批已导出素材 → 无声搭建动画，不是Adobe历史操作录屏 |

**客户端负责看参考、设计决策、生成/准备素材和视觉复核。** 本服务不内置生图模型，不自动把任意图片拆成可编辑对象，不恢复原作者源文件。图层内的位图材质仍是位图。

## 实际案例

### 照片到插画：制作前后对比

<table>
<tr><th>果盘参考照片</th><th>果盘淡彩海报</th><th>花束参考照片</th><th>花束淡彩插画</th></tr>
<tr><td><img src="docs/cases/fruit-reference.jpg" alt="果盘参考照片" /></td><td><img src="docs/cases/fruit-poster.jpg" alt="果盘淡彩海报" /></td><td><img src="docs/cases/bouquet-reference.jpg" alt="花束参考照片" /></td><td><img src="docs/cases/bouquet-poster.jpg" alt="花束淡彩插画" /></td></tr>
</table>

### 更多海报案例

<table>
<tr><th>芭乐参考照片</th><th>芭乐淡彩海报</th><th>苹果果盘参考照片</th><th>餐桌淡彩海报</th></tr>
<tr><td><img src="docs/cases/guava-reference.jpg" alt="芭乐参考照片" /></td><td><img src="docs/cases/guava-poster.jpg" alt="芭乐有点甜淡彩海报" /></td><td><img src="docs/cases/apple-star-reference.jpg" alt="苹果果盘参考照片" /></td><td><img src="docs/cases/apple-star-poster.jpg" alt="把星星摆上餐桌淡彩海报" /></td></tr>
</table>

### 其他案例：文字与矢量

<table>
<tr><td width="33%"><img src="docs/cases/lettering-shipp.jpg" alt="逐字分组的荧光艺术字" /></td><td width="33%"><img src="docs/cases/city-vector.jpg" alt="蓝橙城市矢量重建" /></td><td width="33%"><img src="docs/cases/music-banner.jpg" alt="音乐现场超宽矢量横幅" /></td></tr>
<tr><td>荧光艺术字 · 逐字分组</td><td>蓝橙城市 · 原生矢量与渐变</td><td>音乐横幅 · 超宽矢量</td></tr>
<tr><td><img src="docs/cases/dream-halftone-poster.jpg" alt="梦想半调矢量海报" /></td><td><img src="docs/cases/forest-elf-vector.jpg" alt="红发森林精灵矢量插画" /></td><td><img src="docs/cases/lettering-bloom.jpg" alt="BLOOM 荧光艺术字" /></td></tr>
<tr><td>梦想半调海报 · 文字与纹理分层</td><td>森林精灵 · 渐变与矢量颗粒</td><td>BLOOM 艺术字 · 逐字分层</td></tr>
<tr><td><img src="docs/cases/lettering-wangdong.jpg" alt="WANGDONG 荧光艺术字" /></td><td><img src="docs/cases/lettering-cwj.jpg" alt="CWJ 荧光艺术字" /></td><td></td></tr>
<tr><td>WANGDONG · 长文案字效</td><td>CWJ · 短文案字效</td><td></td></tr>
</table>

[查看案例的制作方式、检查结果和限制](docs/cases/README.md)。以上是私人环境中的历史制作记录；城市矢量的渐变修复尚未合入公开版，不能将案例当作公开版完整原生验收。

## 环境

- Python 3.11以上，推荐3.12；推荐用[uv](https://docs.astral.sh/uv/)安装。
- 原生制作仅支持macOS：PS流程需Photoshop，AI流程需Illustrator，视频需FFmpeg/FFprobe。
- 无Adobe时仍可读取资源、检查输入和运行普通测试；Windows原生自动化未实现。

## 安装与启动

```sh
git clone https://github.com/wd18771881901-cpu/wbb-mcp.git
cd wbb-mcp
uv sync --frozen --python 3.12
sh scripts/run_mcp.sh
```

最后一条启动MCP并等待标准输入；终端没有聊天界面是正常现象。客户端应长期管理该子进程。首次原生制作可能触发macOS自动化控制授权。

## WorkBuddy / 通用MCP配置

将以下WBB项加入现有MCP配置，替换为真实绝对路径；保留已有其他服务。WorkBuddy用户级文件通常是`~/.workbuddy/mcp.json`。

```json
{
  "mcpServers": {
    "WBB": {
      "type": "stdio",
      "command": "/bin/sh",
      "args": ["/absolute/path/wbb-mcp/scripts/run_mcp.sh"],
      "env": {
        "CREATIVE_WORKSPACE": "/absolute/path/wbb-data",
        "CREATIVE_DELIVERY_ROOT": "/absolute/path/wbb-delivery"
      }
    }
  }
}
```

启动脚本补齐常用macOS PATH，不依赖交互式shell激活。**启动过程中不下载依赖，stdout只用于MCP协议。** 配好后重连WBB，要求客户端调用`get_runtime_identity`与`capabilities`，核对版本、工具数量和实际目录。

Codex可使用同一脚本：

```sh
codex mcp add WBB --env CREATIVE_WORKSPACE=/absolute/path/wbb-data -- /bin/sh /absolute/path/wbb-mcp/scripts/run_mcp.sh
```

下载 [WorkBuddy macOS 安装包](https://github.com/wd18771881901-cpu/wbb-mcp/releases/latest)，安装、配置合并和回退见[WorkBuddy接入](integrations/workbuddy/README.md)。

## 第一次制作

1. 调用`capabilities`检查本机软件，读取`creative://catalog`和对应工作流资源。
2. 导入自己有权使用的PNG/JPEG，保留返回的`asset_id`。按工具schema准备清单；示例字段见[快速入门](docs/quickstart.md)。
3. `prepare_poster` → `render_poster` → `verify_poster`，或`prepare_vector` → `render_vector` → `verify_vector`。
4. 获取`get_review_packet`，客户端**实际打开图片**并记录`record_visual_review`。未看过不能填通过，技术检查也不代表用户认可。
5. 使用`package_delivery`或`package_vector`打包。按ID返修会创建子版本，不覆盖父任务。

了解[矢量重建原理](docs/vector-reconstruction.md)，或查看[工具一览](docs/tools.md)、[架构与边界](docs/architecture.md)和[开发与验证](CONTRIBUTING.md)。

## 实现范围

- PS支持普通对象增删、固定组内排序、主体组内蒙版/剪贴和PNG重合成；80输入上限只在640×480简单夹具上有历史压力证据，不能推导任意大画布性能。
- 曲线并集限同对象、相邻堆叠、同色同role、不透明闭合区域，不等于Illustrator完整形状生成器。
- 0.11时期的部分光顺/重拟合功能仍属实验；不承诺任意参考还原度。
- 多尺度背景、原生渐变映射及半调背景是本地0.12.5候选方向，尚未完成全部验收，未合入本公开版。生产AI渐变位置/角度也有待修复的已知问题，见[路线图](docs/roadmap.md)。

## 数据和任务状态

服务新建自己的文档和任务目录，不提供任意JSX或shell执行入口。原生调用超时后先查`get_job`、`inspect_recovery`、`diagnose_illustrator_state`，不要重复提交渲染或删除不确定标记。

`WBB_CONTEXT_ROOT`可选，指向自己的`project-context.json`和`usage-feedback.json`；未配置则返回`not_configured`。这不是聊天后台同步。任务库、输出和上下文应放仓库外，不提交GitHub。

## 开源与许可

原创代码与公开文档采用[MIT](LICENSE)。第三方依赖和输入素材保留各自许可，尤其注意PyMuPDF的AGPL/商业许可，详见[NOTICE](NOTICE.md)。欢迎通过Issue反馈可复现问题或提交PR。
