# test_unity

Unity 游戏自动化测试框架，通过 WebSocket RPC 与 Unity 客户端通信，支持多平台设备的 UI 自动化测试与操作录制回放。

## 架构

```
Python 测试端 (WebSocket Client)  <──RPC──>  Unity 客户端 (WebSocket Server)
```

- **Python 端**：发起 RPC 调用，执行测试脚本，管理设备驱动
- **Unity 端**：接收 RPC 请求，定位 UI 元素，执行点击/滑动等操作并返回结果

## 目录结构

```
├── common/               # 核心库
│   ├── base_page.py      # 页面对象基类，封装所有 UI 操作
│   ├── ws_server.py      # WebSocket RPC 服务端（等待 Unity 连接）
│   ├── rpc_method_request.py  # RPC 方法封装
│   ├── script_runner.py  # 脚本执行引擎
│   ├── recorder/         # 操作录制服务
│   └── driver/           # 设备驱动（Android/iOS/PC/Harmony）
├── Unity/                # Unity 客户端脚本（C#）
│   ├── WSClientForTest.cs    # WebSocket 客户端（支持 WebGL/Editor）
│   ├── Locate.cs             # UI 元素定位器
│   ├── LocatorPath.cs        # 路径解析
│   ├── CameraRegistry.cs     # 相机注册表
│   └── TouchRecorder.cs      # 触摸事件录制
├── configs/              # 配置
│   ├── port_config.py    # 端口配置（命令行 > 环境变量 > 默认值）
│   ├── panel_data.py     # 面板/UI 元素数据定义
│   └── path_config.py    # 路径配置
├── gui/                  # GUI 工具
│   └── recorder_gui.py   # 录制回放可视化工具
├── panelObjs/            # 页面对象层（面板操作封装）
├── scripts/              # 测试脚本
├── test/                 # 测试用例
└── tools/                # 工具函数
```

## 支持平台

| 平台 | 驱动 | 说明 |
|------|------|------|
| PC (Windows) | `PCDriver` | 通过 Unity Editor 或 Standalone 连接 |
| Android | `AndroidDriver` | 通过 ADB + WebSocket |
| iOS | `IOSDriver` | 通过 facebook-wda |
| HarmonyOS | `HarmonyDriver` | 鸿蒙设备 |
| WebGL | - | Unity 端使用 jslib 桥接 WebSocket |

## 安装

```bash
pip install -r requirements.txt
```

主要依赖：
- `websockets` - WebSocket 通信
- `opencv-contrib-python` / `numpy` / `Pillow` - 图像处理与截图
- `colorama` - 终端彩色输出
- `pywin32` - Windows 平台支持
- `pure_python_adb` - Android ADB 通信
- `facebook_wda` - iOS 自动化

## 快速开始

### 1. Unity 端集成

将 `Unity/` 目录下的脚本添加到 Unity 项目中，挂载 `WSClientForTest` 到场景中的 GameObject，配置连接地址。

### 2. 运行测试脚本

```bash
# 使用默认端口 5101
python -m common.script_runner --script-path scripts/your_test.py

# 指定端口和设备类型
python -m common.script_runner --script-path scripts/your_test.py --ws-port 5102 --device-type android
```

### 3. 使用录制回放 GUI

```bash
python -m gui.recorder_gui
```

## 相机配置

框架通过 **CameraRegistry** 管理相机映射关系，不同项目需要根据自身的 UI/3D 场景结构配置相机。

### 配置方式

编辑 `configs/path_config.py`：

```python
# path_node:   节点路径（该节点 + 子树共享此相机）
# path_camera: 相机节点路径（GameObject.Find 可定位）
# camera_type: "2d" 或 "3d"
DEFAULT_CAMERA_CONFIG = [
    {"path_node": "UICanvas", "path_camera": "UICamera_Front", "camera_type": "2d"},
    {"path_node": "HomeCanvas", "path_camera": "Camera3D", "camera_type": "3d"},
]
```

### 配置说明

| 字段 | 含义 |
|------|------|
| `path_node` | 节点路径前缀，该节点及其子树下的元素定位都会使用对应相机 |
| `path_camera` | 相机 GameObject 路径，通过 `GameObject.Find` 定位 |
| `camera_type` | `"2d"` 表示 UI 相机（屏幕坐标），`"3d"` 表示场景相机（世界坐标转屏幕坐标） |

### 工作原理

1. `BasePage.initialize()` 时，Python 端通过 RPC 调用 `SetCamera` 将配置同步到 Unity 端的 `CameraRegistry`
2. 元素定位时，根据元素路径做最长前缀匹配，自动选择对应相机进行坐标计算
3. 也可在 `element_data` 中通过 `locator_camera` 字段手动指定相机：
   ```python
   btn_chest = {"locator": "HomeCanvas/Home3DPanel/panel/chest/btn_chest", "locator_camera": "Camera3D"}
   ```

### 适配新项目

根据项目的 Canvas/Camera 结构修改 `DEFAULT_CAMERA_CONFIG`。例如一个单相机项目：

```python
DEFAULT_CAMERA_CONFIG = [
    {"path_node": "Canvas", "path_camera": "Main Camera", "camera_type": "2d"},
]
```

## 编写测试脚本

### 方式一：使用 `async def run(bp)` （适用于录制回放/ScriptRunner）

```python
async def run(bp):
    await bp.click(element_data={"locator": "UICanvas/Default/MainPanel/Button"})
    await bp.sleep(1)
    text = await bp.get_text(element_data={"locator": "UICanvas/Default/MainPanel/Label"})
    print(text)
```

通过 ScriptRunner 执行：

```bash
python -m common.script_runner --script-path scripts/my_script.py --ws-port 5101
```

### 方式二：独立脚本（直接启动 RPC Server）

适合调试和独立测试用例，脚本自身管理 WebSocket 连接生命周期：

```python
from common.base_page import BasePage
from common.ws_server import rpc_server
from configs.element_data import ElementData


async def click_login(bp: BasePage):
    await bp.click(element_data=ElementData.LoginPanel.btn_login)


async def get_position_test(bp: BasePage):
    result = await bp.get_position(element_data=ElementData.LoginPanel.btn_login)
    print(result)


@rpc_server(port=5101)
async def main(server):
    bp = BasePage(server=server)
    await bp.initialize()

    await get_position_test(bp=bp)
    await click_login(bp=bp)


if __name__ == "__main__":
    main()
```

运行：

```bash
python scripts/test_1.py
```

`@rpc_server` 装饰器会启动 WebSocket 服务端，等待 Unity 客户端连接后执行测试逻辑。

## 端口配置

优先级：命令行参数 > 环境变量 > 默认值（5101）

```bash
# 命令行
python your_script.py --ws-port 5102

# 环境变量
set TEST_PORT=5102
python your_script.py
```

## License

私有项目，仅供内部使用。
