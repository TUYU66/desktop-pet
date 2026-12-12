# 桌面宠物机器人

小兰是一只可以用语音或网页文字交流的 AI 桌面宠物。它能陪用户聊天、专注和听歌，到点播报日程，并通过 LCD 表情和底盘动作给出反馈。

本仓库包含五个代码模块，不包含 Android App、独立 NewsNow 部署、私人配置、用户数据及构建产物。

一套服务器只服务一台机器人、一个账户。首次注册创建管理员，完成初始化后关闭注册入口。

## 主要功能

网页文字和设备语音共用模式与指令规则。设备语音从唤醒开始，进入专注或音乐模式后，小兰会按当前场景回应。

| 模式 | 可以做什么 |
| --- | --- |
| **标准** | 日常对话和问答。遇到需要核实的公开信息时按需搜索。 |
| **闲聊** | 可自动开场，也可用语音选择、更换或结束话题。切出后 60 秒内返回会接着原话题聊，主动结束后不再恢复。 |
| **专注** | 设备连接后可开始、暂停、继续和结束计时，也可播放轻音乐、设置休息提醒和日程。计时中或暂停时切换模式需要确认。 |
| **音乐** | 从本地曲库或网易云歌单播放音乐，也可搜索网易云歌曲、查询当前播放、切歌和切换播放顺序。网页播放器可暂停、拖动进度和查看歌词。 |

- **日程提醒**支持单次和周期安排。设备在线时同步语音播报与网页弹窗，用户可确认或延后。逾期未回应的提醒可在之后唤醒时补报。
- **长期记忆**从用户原话中保存稳定的偏好、习惯和有持续意义的信息。相关记忆可以用于后续对话，也可以在网页查看原话、编辑或删除。
- **陪伴经历**汇总对话轮数、专注段数与时长、一起听过的歌曲和日程提醒次数。成长面板展示每日任务、亲密度和最近的加分记录。

## 亲密度养成

完成陪伴任务会增加亲密度。每日任务按北京时间统计，各项奖励共享每日额度，每天最多获得 **25 点**，亲密度累计上限为 **1000 点**。用户说一句、小兰完成回复，计为一轮对话。

| 每日任务 | 加分条件 | 每日次数 |
| --- | --- | --- |
| 首次对话 | 完成当天第一轮对话，获得 5 点 | 1 次 |
| 来回对话 | 当天每累计 5 轮对话，获得 2 点 | 5 次 |
| 一起听歌 | 累计 3 次有效播放，获得 5 点。每首至少听满 60 秒，短曲完整播完也计入 | 1 次 |
| 专注陪伴 | 单段专注满 20 分钟并确认完成，获得 5 点 | 1 次 |
| 确认日程提醒 | 当天第一次日程响铃后，在首轮 45 秒内确认，获得 1 点。专注休息提醒不计入 | 1 次 |
| 蓝牙控制移动 | 每累计实际移动 60 秒，获得 1 点。连接后静止的时间不计入 | 5 次 |

亲密度达到 **0 / 100 / 250 / 450 / 650 点**时，分别进入**初识、浅识、熟悉、亲切、默契**。当前可在网页成长面板查看阶段与任务进度，LCD 表情也会随成长阶段变化。小兰的说话风格与预设音色由性格设置决定。 [计分规则源码](xiaozhi-python-server/core/conversation/growth.py)

## 实物展示

实物原型及 LCD 表情、音乐与歌词显示效果。

| LCD 表情 | 音乐与歌词显示 |
| --- | --- |
| ![机器人正面与 LCD 表情](assets/showcase/robot-face.jpg) | ![机器人播放音乐与歌词显示](assets/showcase/robot-music.jpg) |

- [查看新增项目演示视频](assets/showcase/demo-03.mp4)
- [查看实物演示视频 1](assets/showcase/demo-01.mp4)
- [查看实物演示视频 2](assets/showcase/demo-02.mp4)

## 网页展示

标准模式的概览包含对话入口和设备控制台，顶部可切换工作模式。

![标准模式概览与设备控制台](assets/showcase/web/overview.png)

<details>
<summary>闲聊模式</summary>

![闲聊模式概览与话题选择](assets/showcase/web/chat-mode.png)

</details>

<details>
<summary>专注模式</summary>

![专注计时、循环提醒与轻音乐](assets/showcase/web/focus-mode.png)

</details>

<details>
<summary>音乐模式</summary>

![音乐模式概览、播放控制与歌词](assets/showcase/web/music-mode.png)

</details>

<details>
<summary>陪伴经历</summary>

![对话、专注、听歌和提醒的累计记录](assets/showcase/web/companion-experience.png)

</details>

<details>
<summary>聊天室</summary>

![聊天记录与网页文字对话](assets/showcase/web/chat.png)

</details>

<details>
<summary>长期记忆</summary>

![长期记忆分类、检索与编辑](assets/showcase/web/memory.png)

</details>

<details>
<summary>日程提醒</summary>

![日程提醒与周期安排](assets/showcase/web/reminders.png)

</details>

<details>
<summary>音乐空间</summary>

![音乐空间播放器、专辑封面与歌词](assets/showcase/web/music.png)

</details>

<details>
<summary>桌面宠物设置</summary>

![宠物名称、性格、唤醒词与音量设置](assets/showcase/web/settings.png)

</details>

## 系统架构

```mermaid
flowchart LR
    Web["网页控制台"] -->|HTTP API| Java["Java 管理服务"]
    Java <-->|内部 HTTP API| Python["Python 对话与设备服务"]
    Java --> MySQL["MySQL"]
    Python <-->|Wi-Fi / WebSocket| ESP["ESP32-S3"]
    ESP <-->|UART| STM["STM32 底盘"]
```

例如，网页发送一条消息时，Java 会把会话请求交给 Python，Python 生成回复并回传对话与操作结果。语音消息从 ESP32-S3 进入同一套对话流程。涉及底盘的操作经 ESP32-S3 转发，STM32 返回设备状态和动作回执。

| 模块 | 功能与职责 |
| --- | --- |
| [Web 前端](xiaozhi-web/) | 使用 React 19、TypeScript 和 Vite。提供各模式概览、聊天记录与操作回执、日程与记忆管理、音乐空间和陪伴经历。设备页面可查看连接、姿态和电池状态，调节音量、屏幕亮度与表情颜色。固件管理页用于上传固件、发起升级和查看进度。 |
| [Java 管理后端](xiaozhi-java-server/) | 使用 Java 17、Spring Boot、MySQL 和 Liquibase。负责账号与设备配置、聊天记录和长期记忆持久化、日程调度与确认状态，以及 ESP32 和 STM32 的固件包管理。 |
| [Python 对话后端](xiaozhi-python-server/) | 负责语音活动检测、语音识别、对话生成、语音合成和音频下发，统一处理网页文字和设备语音指令。后台按用户原话提取和更新长期记忆。Tavily 用于查证公开资料，可选的 NewsNow 用于读取指定平台的热点榜单。 |
| [ESP32-S3 交互主控](xiaozhi-esp32-main/) | ESP-IDF 固件负责唤醒、麦克风采集、Opus 音频传输、语音与音乐播放。LCD 显示表情、字幕、歌词和升级状态。主控通过 UART 与 STM32 交换动作指令、遥测和升级数据。 |
| [STM32 平衡底盘](stm32/) | STM32F103RCT6 读取 MPU6050 姿态和车轮编码器，通过电机控制实现平衡、起立、坐下和转向，也支持蓝牙控制模式。FreeRTOS 组织动作、串口与状态任务，姿态采样和平衡控制由实时中断驱动。底盘回传姿态、电池、固件版本和动作结果，并带有串口 OTA Bootloader。 |

## 配置与启动

需要 Node.js 24、Java 17、Maven、MySQL、Python 3.10、FFmpeg 及 Opus 原生库。生产依赖与模型要求以各模块配置为准。当前还需安装 opuslib-next==1.1.5 与 onnxruntime==1.20.1（Windows 本机验证版本），并准备系统 Opus 库；这些生产运行依赖不应与离线核心测试依赖混淆。

### 本地配置

将 `scripts/runtime-config.example.properties` 复制到项目根目录 `.local/application.properties`。为五个内部服务 Key 分别生成随机私钥，配置仅限项目数据库的账号、密码及实际使用的和风/Tavily Key。此文件已被 Git 忽略，不上传真实值。

将 `xiaozhi-python-server/config.local.example.yaml` 复制到 `xiaozhi-python-server/data/.config.yaml`，填写自己的 DeepSeek 聊天和记忆模型密钥。此文件会覆盖基础 `config.yaml`，后者只保存默认配置。

Java 与 Python 从项目根目录 `.local/application.properties` 加载内部认证配置，进程环境变量优先。缺少 Python 内部私钥时受保护请求返回 503，错误凭据返回 401；Java 登录使用 Bearer 请求头。

Python 模型权重不随仓库分发：准备 SenseVoiceSmall 与 Silero VAD，路径见 `config.yaml`。`models/` 中保留的配置、词表和上游辅助源码不能替代完整权重。音乐和网易云登录数据需要自行准备。

### 启动

- Java：`mvn -f xiaozhi-java-server/pom.xml spring-boot:run`，默认 8000，正常完成 Liquibase 数据库迁移。
- Python：在环境中进入 `xiaozhi-python-server`，安装 `requirements.txt` 后运行 `python app.py`；WebSocket 默认 8001，内部 HTTP 默认仅监听本机 8004。
- 网页：`npm --prefix xiaozhi-web ci`，再运行 `npm --prefix xiaozhi-web run dev`，默认 5173。
- 网易云桥接：在 `xiaozhi-python-server/netease-api` 执行 `npm ci`，桥接由 Python 调用。
- ESP32：在 ESP-IDF 5.5.2 环境中进入固件目录运行 `idf.py build`。当前固定为 ESP32-S3 面包板 LCD 版本，必需的内置提示音已纳入源码；旧蓝牙固定播报已退役。
- STM32 使用 Keil ARMCC 5 和 STM32F1 设备支持包。主应用已集成 FreeRTOS 和 OTA，包含构建所需的源码依赖。 [主应用工程](stm32/Balance_Car_KEil_HAL/MDK-ARM/Balance_Car_KEil_HAL.uvprojx) · [Bootloader 工程](stm32/Balance_Car_KEil_HAL/Bootloader/MDK-ARM/PetBootloader.uvprojx)

NewsNow 为可选外部新闻服务，本次不分发其独立部署目录。需要时自行部署后修改插件地址。

### 自动检查

```powershell
mvn -B -f xiaozhi-java-server/pom.xml test
python xiaozhi-python-server/scripts/test_core.py
npm --prefix xiaozhi-web test
npm --prefix xiaozhi-web run build
npm --prefix xiaozhi-web run lint
```

离线 Python 核心依赖见 `requirements-ci.txt`。提交时 CI 自动执行 Java、Python 核心及网页检查，不覆盖真实硬件、付费模型请求和所有遗留测试。

发布版保留现行功能的离线回归测试、硬件主机测试和 GitHub Actions。退役记忆实现的测试和需要实际模型的旧验证脚本保留在开发仓库。硬件联调需要使用实物设备。

### 实机验证

验证正常上电、连续对话和打断、网页聊天不唤醒、明确与空闲待命、动作回执、蓝牙进入/退出、音乐切换、提醒回应/延后/重叠/三轮未回应、等待再提醒和逾期提示、页面隐藏与设备重连、Java/Python 断线恢复。

提醒每轮 45 秒，结束未回应后间隔 5 分钟，最多三轮。软件测试不能代替实机验收；当前不宣称以上硬件流程全部通过。

## 固件发布与更新

ESP32 在已激活的 ESP-IDF 终端运行 `python scripts/build_ota.py`（工作目录为 `xiaozhi-esp32-main`）。发布命令自动递增修订号、编译并导出 `firmware-releases/esp32/xiaozhi-版本.bin`。普通 `idf.py build` 保留版本。

STM32 在项目根目录运行 `python stm32/Balance_Car_KEil_HAL/OTA/tools/build_stage1.py`。脚本自动生成递增发布号并写入应用，产物位于 `firmware-releases/stm32/版本/`。首次安装或更新 Bootloader 时，用 ST-Link 通过 SWD 烧录包含 Bootloader 和应用的 `factory-stage2.hex` 整包。日常网页更新上传 `application-ota.zip`，其清单版本须与应用内部版本一致。普通 Keil 编译保留版本。

上传后可在固件列表选择“升级 ESP32”或“升级底盘”。上传本身不会立即升级；机器人下次启动也会检查已启用的新版本，优先完成 ESP32 更新，再在后续启动检查底盘。底盘没有报告真实发布版本时跳过自动升级，旧版底盘需先通过网页手动升级一次。电压、停稳和完整性校验继续生效；不会自动反复重试失败升级。

ESP32 手动升级页面在实际读到设备运行目标版本后才显示完成。升级期间保持供电；网页暂时读不到设备应答不等于升级失败，不要重复点击。

网页手动 OTA 支持进度显示：等待阶段不虚构百分比，ESP32 重新上线并确认目标版本后才显示 100%。固件列表会禁用已安装和更旧版本，升级中保持稳定供电。

## 来源与许可证

项目基于小智相关开源组件扩展。各模块保留第三方许可证与源码文件头。截图展示开发原型，界面可能随版本变化。

STM32 工程的 FreeRTOS Kernel V10.3.1 来自 STM32CubeF1 V1.8.7。CMSIS-RTOS V2 适配层保留源码中的授权声明。 [FreeRTOS 许可证](stm32/Balance_Car_KEil_HAL/Middlewares/Third_Party/FreeRTOS/License/license.txt) · [STM32 HAL 许可证](stm32/Balance_Car_KEil_HAL/STM32F1xx_HAL_Driver/LICENSE.txt)
